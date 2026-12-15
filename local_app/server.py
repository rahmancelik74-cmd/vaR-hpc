"""Loopback-only browser adapter for the existing import, calibration and engine tools."""
import base64
import binascii
import csv
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import calibrate_portfolio as cal

def source_hash():
    # Development-only check; packaged startup never imports the build launcher.
    from start_local import source_hash as development_hash
    return development_hash()

MAX_FILE = 1024 * 1024
MAX_BODY = 8 * 1024 * 1024
DISK_LIMIT = 512 * 1024 * 1024
TIMEOUT = 120
DAYS_PER_YEAR = 252
MAX_SORT_THREADS = 10
ENGINE_NAMES = {
    'serial': 'Serial CPU',
    'openmp-classic': 'OpenMP Classic',
    'openmp-parallel-sort': 'OpenMP Parallel Sort',
    'cuda': 'CUDA Full Device',
}
CALENDAR = ROOT/'data/calendars/nasdaq-us-equities-2023-2025.json'
STATIC = Path(__file__).parent/'static'


def require(test, message):
    if not test:
        raise UserError(message)


class UserError(ValueError):
    """A message authored by this adapter, safe for the public error field."""
    def __init__(self, message, code='invalid_input'):
        super().__init__(message)
        self.code = code


IMPORT_ERRORS = {
    'too_few_observations': 'The price file must contain at least three observations.',
    'invalid_number': 'The price file contains an invalid number. Check that prices are finite and positive and volume is a nonnegative integer.',
    'invalid_csv': 'The price file is invalid. Check the supported CSV header, dates, row order and field values, then validate again.',
    'invalid_metadata': 'Required source metadata is missing or invalid. Check the metadata JSON and its source, currency, adjustment and local-use declarations.',
}


class ProcessFailure(UserError):
    def __init__(self, message, code='process_failed'):
        super().__init__(message, code)


def integer(value, low, high, name):
    require(type(value) is int and low <= value <= high, f'{name} must be an integer from {low} to {high}')
    return value


def positive(value):
    require(type(value) in (float, int) and math.isfinite(value) and value > 0, 'Quantity must be finite and positive')
    return value


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False), encoding='ascii')


def cpu_model():
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                return winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip() or None
        except OSError:
            return None
    try:
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            name, _, value = line.partition(':')
            if name.strip() == 'model name':
                return value.strip() or None
    except OSError:
        pass
    return None


def display_metadata(value):
    # Display declared names, omitting path-like strings and account identifiers.
    if isinstance(value, str) and not re.search(r'[/\\@\x00-\x1f]|https?:', value, re.I):
        return value.strip()[:160] or None
    return None


def single_statistics(rows):
    mean = m2 = 0.0
    for n, (previous, current) in enumerate(zip(rows, rows[1:]), 1):
        value = math.log(current[1]) - math.log(previous[1])
        delta = value - mean
        mean += delta/n
        m2 += delta*(value-mean)
    variance = m2/(len(rows)-2)
    return mean, variance, mean*DAYS_PER_YEAR + .5*variance*DAYS_PER_YEAR, math.sqrt(variance*DAYS_PER_YEAR)


class Cancelled(Exception):
    pass


class Application:
    def __init__(self, executable, workspace=None, package=None):
        self.executable = Path(executable).resolve()
        self.workspace = Path(workspace).resolve() if workspace else ROOT
        self.package = package
        require(self.executable.is_file(), 'Configured executable does not exist')
        if package:
            manifest = package
            require(package['edition'] in ('cpu', 'cuda-local') and package['configuration'] == 'Release', 'Invalid Release package')
        else:
            manifest = cal.read_json(self.executable.parent/'local-app-build.json')
            require(manifest['configuration'] == 'Release' and manifest['source_sha256'] == source_hash()
                    and manifest['executable_sha256'] == cal.digest(self.executable),
                    'Executable/source build fingerprint mismatch; run the default startup command to rebuild')
        self.build = manifest
        self.cuda_executable = (self.executable.with_name('mc_var_cuda.exe')
                                if package and package['edition'] == 'cuda-local' else self.executable)
        self.cuda_environment = None
        if self.cuda_executable != self.executable:
            toolkit = os.environ.get('CUDA_PATH')
            if toolkit:
                root = Path(toolkit)
                if root.is_absolute():
                    for folder in (root/'bin/x64', root/'bin'):
                        if all((folder/name).is_file() for name in manifest['cuda_external_dlls']):
                            self.cuda_environment = os.environ | {'PATH': str(folder)+os.pathsep+os.environ.get('PATH', '')}
                            break
        self.identity = {'sha256': cal.digest(self.executable), 'source_sha256': manifest.get('source_sha256'), 'configuration': 'Release',
                         'adapter_sha256': cal.digest(__file__), 'calibrator_sha256': cal.digest(cal.__file__),
                         'calendar_sha256': cal.digest(CALENDAR)}
        if package:
            self.identity.update(source_revision=package['source_revision'], provenance='unsigned package manifest; no runtime Git claim')
        self.lock = threading.RLock()
        self.active = None
        self.jobs = {}
        self.datasets = {}
        self.home = self.workspace/'data/local/browser-app'
        self.home.mkdir(parents=True, exist_ok=True)
        self.session = self.home/secrets.token_hex(12)
        self.session.mkdir()
        self.capabilities = {}
        self.hardware = {'cpu_model': cpu_model(), 'logical_processors': os.cpu_count()}
        build_flags = json.loads(self.process([str(self.executable), '--app-capabilities'], None))
        self.hardware.update(build_flags)
        self.hardware['cuda_built'] |= bool(package and package['edition'] == 'cuda-local')
        self.devices = {}
        self.cuda_reason = 'This build includes CPU engines only.'
        if self.hardware['cuda_built']:
            self.cuda_reason = 'No visible CUDA device was reported.'
            try:
                self.devices = {d['ordinal']: d for d in self.enumerate_devices(None)}
            except (ProcessFailure, ValueError):
                self.cuda_reason = 'CUDA discovery failed. Check the installed CUDA runtime and NVIDIA driver.'
        self.capabilities['cuda'] = {'available': bool(self.devices),
                                     'reason': 'Visible CUDA devices detected.' if self.devices else self.cuda_reason}
        for backend in ('serial', 'openmp'):
            try:
                argv = [str(self.executable), '8', '42', '--backend', backend]
                if backend == 'openmp':
                    argv += ['--threads', '1']
                value = self.process(argv+['--json'], None)
                json.loads(value)
                self.capabilities[backend] = {'available': True, 'reason': 'Startup execution probe passed'}
            except Exception:
                (self.session/('startup-'+backend+'-exception.txt')).write_text(traceback.format_exc(), encoding='utf-8')
                self.capabilities[backend] = {'available': False, 'reason': 'Startup execution probe failed. Review private local diagnostics.'}
        require(self.capabilities['serial']['available'], 'Serial executable probe failed')

    def enumerate_devices(self, job):
        return json.loads(self.process([str(self.cuda_executable), '--list-cuda-devices'], job,
                                       operation='CUDA device discovery'))

    def public_hardware(self):
        return self.hardware | {'devices': [{k: v for k, v in device.items() if k != 'id'}
                                             for device in self.devices.values()],
                                'cuda_available': self.capabilities['cuda']['available'],
                                'cuda_reason': self.capabilities['cuda']['reason']}

    def process(self, argv, job, raw=False, operation='Engine execution', error_report=None):
        if job and job['cancel'].is_set():
            raise Cancelled()
        try:
            process = subprocess.Popen(argv, cwd=self.workspace, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       env=self.cuda_environment if argv[0] == str(self.cuda_executable) else None,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                                       start_new_session=os.name != 'nt')
        except OSError as exc:
            raise ProcessFailure(f'{operation} could not start. Check the local installation and try again; private diagnostics contain details.') from exc
        with self.lock:
            if job:
                job['process'] = process
        deadline = time.monotonic()+TIMEOUT
        try:
            while True:
                if job and job['cancel'].is_set():
                    raise Cancelled()
                if time.monotonic() > deadline or (job and time.monotonic()-job['started'] > 180):
                    raise ProcessFailure(f'{operation} exceeded the time limit. Reduce the request size and try again.')
                try:
                    stdout, stderr = process.communicate(timeout=.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode != 0:
                code = None
                if error_report and Path(error_report).is_file():
                    try:
                        report = cal.read_json(error_report)
                        if report.get('schema_version') == 1:
                            code = report.get('code')
                    except (ValueError, OSError):
                        pass
                if isinstance(code, str) and code in IMPORT_ERRORS:
                    raise ProcessFailure(IMPORT_ERRORS[code], code=code)
                raise ProcessFailure(f'{operation} failed. Try again; if the problem persists, review the private local job diagnostics. The cause could not be determined.')
            if job and job['cancel'].is_set():
                raise Cancelled()
            return stdout if raw else stdout.decode('utf-8-sig')
        finally:
            try:
                if process.poll() is None:
                    try:
                        if os.name == 'nt':
                            subprocess.run(['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                        else:
                            import signal
                            os.killpg(process.pid, signal.SIGKILL)
                    finally:
                        if process.poll() is None:
                            process.kill()
                stdout, stderr = process.communicate(timeout=10)
                # Exact redirected bytes, including on timeout/cancellation. No HTTP route.
                record = self.session/(job['id'] if job else 'startup')
                record.mkdir(exist_ok=True)
                prefix = record/secrets.token_hex(8)
                prefix.with_suffix('.stdout.bin').write_bytes(stdout)
                prefix.with_suffix('.stderr.bin').write_bytes(stderr)
                write_json(prefix.with_suffix('.process.json'), {
                    'operation': operation, 'argv': argv, 'exit_code': process.returncode,
                    'diagnostic_encoding': 'utf-8' if error_report else 'not_assumed; raw bytes authoritative'})
            finally:
                with self.lock:
                    if job:
                        job['process'] = None

    def submit(self, kind, payload):
        with self.lock:
            require(self.active is None, 'Another operation is running; wait or cancel it')
            require(len(self.jobs) < 60, 'Session job limit reached; restart the application')
            require(sum(p.stat().st_size for p in self.home.rglob('*') if p.is_file()) + MAX_BODY < DISK_LIMIT,
                    'Local storage limit reached (512 MiB); archive or remove app-owned session folders')
            job = {'id': secrets.token_hex(12), 'state': 'running', 'kind': kind, 'cancel': threading.Event(),
                   'process': None, 'results': [], 'started': time.monotonic(), 'error': None}
            self.active = job
            self.jobs[job['id']] = job
            threading.Thread(target=self.work, args=(job, payload), daemon=True).start()
            return self.snapshot(job)

    def work(self, job, payload):
        try:
            if job['kind'] == 'validate':
                result = self.validate_data(payload, job)
                with self.lock:
                    if job['cancel'].is_set():
                        raise Cancelled()
                    self.datasets[job['id']] = result
                    job['dataset'] = result['public'] | {'id': job['id'], 'price_preview': result['price_preview']}
            else:
                self.analyze(payload, job)
            with self.lock:
                if job['cancel'].is_set():
                    raise Cancelled()
                final_state = ('partial' if job['results'] else 'failed') if job.get('engine_failed') else 'completed'
        except Cancelled:
            with self.lock:
                final_state = 'cancelled'
                if 'engine_status' in job:
                    for item in job['engine_status']:
                        if item['state'] in ('pending', 'running'):
                            item['state'] = 'cancelled'
        except Exception as exc:
            with self.lock:
                final_state = 'failed'
                try:
                    (self.session/(job['id']+'-exception.txt')).write_text(traceback.format_exc(), encoding='utf-8')
                except OSError:
                    pass
                job['error_code'] = exc.code if isinstance(exc, UserError) else 'operation_failed'
                job['error'] = str(exc) if isinstance(exc, UserError) else (
                    'Data validation failed. Check the selected files and metadata, then try again. Private local job diagnostics contain details.'
                    if job['kind'] == 'validate' else
                    'Analysis failed. Check the settings and try again. Private local job diagnostics contain details.')
        finally:
            with self.lock:
                job['state'] = final_state
                if job['results']:
                    self.add_speedups(job)
                job['elapsed_ms'] = (time.monotonic()-job['started'])*1000
                try:
                    record = self.snapshot(job)
                    if 'dataset' in record:
                        record['dataset'] = {k: v for k, v in record['dataset'].items() if k != 'price_preview'}
                    write_json(self.session/(job['id']+'-job.json'), record)
                except OSError as exc:
                    job['state'] = 'failed'
                    job['error'] = 'Cannot save the local job record. Check available disk space and try again.'
                finally:
                    self.active = None

    def snapshot(self, job):
        with self.lock:
            record = {k: v for k, v in job.items() if k not in ('cancel', 'process', 'started', 'engine_failed')}
            record['results'] = list(job['results'])
            if 'engine_status' in job:
                record['engine_status'] = [item.copy() for item in job['engine_status']]
            return record | {
                'elapsed_ms': job.get('elapsed_ms', (time.monotonic()-job['started'])*1000)}

    def cancel(self, ident):
        with self.lock:
            job = self.jobs[ident]
            if job['state'] == 'running':
                job['cancel'].set()
            return self.snapshot(job)

    def validate_data(self, payload, job):
        require(len(self.datasets) < 12, 'Dataset limit reached; restart the application')
        origin = 'example' if 'example' in payload else 'upload'
        if origin == 'example':
            require(payload['example'] in ('single', 'portfolio'), 'Unknown example')
            payload = cal.read_json(ROOT/'local_app/examples'/('request-'+payload['example']+'.json'))
            for item in payload['assets']:
                for key in ('csv', 'metadata'):
                    item[key] = base64.b64encode((ROOT/'local_app/examples'/item[key]).read_bytes()).decode('ascii')
        require(payload.get('calendar') == 'nasdaq-2023-2025', 'Select the supported Nasdaq 2023..2025 calendar')
        start, end = payload.get('start'), payload.get('end')
        try:
            expected = cal.sessions(cal.read_json(CALENDAR), cal.date(start), cal.date(end))
        except ValueError as exc:
            raise UserError('Invalid date interval or calendar coverage. Use valid dates within Nasdaq 2023..2025 with at least three sessions.') from exc
        assets = payload.get('assets')
        require(isinstance(assets, list) and 1 <= len(assets) <= 5, 'Supply 1..5 assets')
        folder = self.session/job['id']
        folder.mkdir()
        imports, previews, declarations, manifests, columns, summaries = [], [], [], [], [], []
        for i, item in enumerate(assets):
            require(item.get('format') in ('existing_csv', 'kibot_daily'), 'Unsupported file format')
            quantity = positive(item.get('quantity'))
            source = folder/str(i)
            source.mkdir()
            for key, filename in (('csv', 'upload.csv'), ('metadata', 'metadata.json')):
                try:
                    data = base64.b64decode(item[key], validate=True)
                except (ValueError, KeyError, binascii.Error) as exc:
                    raise UserError('CSV and metadata files are both required') from exc
                require(0 < len(data) <= MAX_FILE, 'Each upload must be 1 byte..1 MiB')
                (source/filename).write_bytes(data)
            try:
                metadata = cal.read_json(source/'metadata.json')
            except ValueError as exc:
                raise UserError('The metadata file must contain valid JSON with all required source declarations.', 'invalid_metadata') from exc
            for key in ('currency_basis_url', 'close_definition'):
                require(isinstance(metadata.get(key), str) and metadata[key].strip(), 'Missing metadata: '+key)
            imported = source/'import'
            error_report = source/'import-error.json'
            import_args = ['powershell.exe', '-NoProfile', '-File', str(ROOT/'scripts/import-equity-data.ps1'),
                          '-InputFile', str(source/'upload.csv'), '-MetadataFile', str(source/'metadata.json'),
                          '-OutputDirectory', str(imported), '-RequestedStart', start, '-RequestedEnd', end,
                          '-SourceFormat', item['format'], '-ErrorReportFile', str(error_report)]
            if self.package:
                # Fixed, integrity-checked command; file data is passed in a JSON request,
                # never interpolated into executable code or a command line.
                import_request = dict(InputFile=str(source/'upload.csv'), MetadataFile=str(source/'metadata.json'),
                                      OutputDirectory=str(imported), RequestedStart=start, RequestedEnd=end,
                                      SourceFormat=item['format'], ErrorReportFile=str(error_report),
                                      PortableRoot=str(self.workspace), PackageRevision=self.package['source_revision'])
                write_json(source/'import-request.json', import_request)
                command = (ROOT/'scripts/portable-import.txt').read_text(encoding='ascii')
                # The only argument embedded here is an app-owned path, encoded as UTF-16.
                request_b64 = base64.b64encode(str(source/'import-request.json').encode('utf-16le')).decode('ascii')
                command = "$requestPath=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"+request_b64+"'))\n"+command
                import_args = [str(Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),
                               '-NoProfile', '-NonInteractive', '-Command', command]
            self.process(import_args, job,
                         operation='Price file import', error_report=error_report)
            rows = cal.prices(imported/'prices.csv')
            require([d for d, p in rows] == expected,
                    'Missing/unexpected Nasdaq sessions. Supply every expected trading session in the selected interval; no filling or reordering is allowed.')
            declarations.append(metadata)
            imports.append({'import': str(imported), 'quantity': quantity})
            manifest = cal.read_json(imported/'manifest.json')
            manifests.append(manifest)
            columns.append([price for _, price in rows])
            mean, variance, drift, volatility = single_statistics(rows)
            summaries.append(dict(symbol=metadata['symbol'], name=display_metadata(metadata.get('asset_name')),
                                  quantity=quantity, observations=len(rows), returns_count=len(rows)-1,
                                  first_date=rows[0][0], last_date=rows[-1][0], mean_log_return=mean,
                                  sample_log_variance=variance, drift_annual=drift, volatility_annual=volatility,
                                  excluded_outside_interval=manifest['excluded_outside_requested_range']))
            edge = min(3, len(rows)//2)
            previews.append(dict(symbol=metadata['symbol'], first=rows[:edge], last=rows[-edge:],
                                 omitted=len(rows)-2*edge))
        require(len({m['symbol'] for m in declarations}) == len(declarations), 'Duplicate asset identity')
        for key in ('currency', 'source_name', 'price_adjustment_policy', 'close_definition', 'data_kind'):
            require(len({m[key] for m in declarations}) == 1, 'Incompatible '+key)
        correlation = None
        if len(columns) > 1:
            ordered = sorted(zip(summaries, columns), key=lambda pair: pair[0]['symbol'])
            summaries, columns = map(list, zip(*ordered))
            try:
                stats = cal.statistics(columns, DAYS_PER_YEAR, 1)
            except ValueError as exc:
                raise UserError('Portfolio calibration failed. Check positive variance and nonsingular correlation.',
                                'calibration_failed') from exc
            correlation = stats['correlation']
            for i, asset in enumerate(summaries):
                asset.update(mean_log_return=stats['mean_log_returns'][i],
                             sample_log_variance=stats['sample_covariance'][i][i],
                             drift_annual=stats['drift_annual'][i], volatility_annual=stats['volatility_annual'][i])
        declaration = declarations[0]
        public = {'unit': declaration['currency'], 'assets': summaries, 'origin': origin,
                  'data_type': {'artificial_fixture': 'synthetic', 'historical_provider': 'real'}.get(declaration['data_kind'], 'unknown'),
                  'source': display_metadata(declaration['source_name']),
                  'adjustment_policy': declaration['price_adjustment_policy'],
                  'start': summaries[0]['first_date'], 'end': summaries[0]['last_date'],
                  'calendar': 'nasdaq-2023-2025', 'days_per_year': DAYS_PER_YEAR,
                  'aligned_observations': len(expected), 'aligned_returns': len(expected)-1,
                  'correlation': correlation,
                  'calendar_sha256': cal.digest(CALENDAR),
                  'provenance_status': 'Metadata declarations are validated locally. Provider authenticity is unverified.'}
        return {'public': public, 'imports': imports, 'manifests': manifests, 'price_preview': previews,
                'requested_start': start, 'requested_end': end}

    def engine_options(self, configs):
        require(isinstance(configs, list) and 1 <= len(configs) <= 4, 'Select 1..4 engine configurations')
        options = {}
        for config in configs:
            require(isinstance(config, dict), 'Invalid engine configuration')
            backend = config.get('backend')
            require(isinstance(backend, str) and backend in self.capabilities, 'Unknown engine configuration')
            args = ['--backend', backend]
            allowed, variant = {'backend'}, backend
            if backend == 'openmp':
                allowed.add('threads')
                threads = integer(config.get('threads'), 1, min(32, os.cpu_count() or 1), 'Generation threads')
                args += ['--threads', str(threads)]
                variant = 'openmp-classic'
                if 'sort_threads' in config:
                    allowed.add('sort_threads')
                    variant = 'openmp-parallel-sort'
                    args += ['--sort-threads', str(integer(config['sort_threads'], 1, MAX_SORT_THREADS, 'Sort team bound'))]
            if backend == 'cuda':
                allowed.update(('mode', 'device'))
                require(set(config) <= allowed and config.get('mode', 'full-device') == 'full-device',
                        'CUDA Full Device is the only GPU configuration. Unsupported CUDA options were supplied.')
            require(set(config) <= allowed, 'Incompatible engine options')
            capability = self.capabilities[backend]
            require(capability['available'], f'{ENGINE_NAMES[variant]} is unavailable. '+capability.get('reason', ''))
            require(variant not in options, 'Select each engine configuration at most once')
            device = None
            if backend == 'cuda':
                ordinal = integer(config.get('device'), 0, 2**31-1, 'CUDA device ordinal')
                require(ordinal in self.devices, 'Selected CUDA device is unavailable. Restart the application to refresh devices.')
                device = self.devices[ordinal]
                args += ['--cuda-mode', 'full-device', '--cuda-device', str(ordinal), '--cuda-device-id', device['id']]
                config = config | {'mode': 'full-device'}
            options[variant] = (config, args, device)
        return options

    def analyze(self, payload, job):
        require(set(payload) <= {'dataset', 'scenarios', 'seed', 'horizon_days', 'engines'},
                'Unsupported analysis fields. CUDA Full Device is the only GPU configuration.')
        dataset = self.datasets.get(payload.get('dataset'))
        require(dataset is not None, 'Validate a dataset first')
        n = integer(payload.get('scenarios'), 1, 10000000, 'Scenarios')
        seed = payload.get('seed')
        require(isinstance(seed, str) and re.fullmatch('[0-9]{1,20}', seed) and int(seed) <= 2**64-1,
                'Seed must be an unsigned 64-bit integer')
        horizon = integer(payload.get('horizon_days'), 1, 2520, 'Horizon trading days')
        options = self.engine_options(payload.get('engines'))
        require(cal.digest(CALENDAR) == dataset['public']['calendar_sha256'], 'Calendar changed; validate data again')
        for item, manifest in zip(dataset['imports'], dataset['manifests']):
            for name, key in (('raw.csv', 'raw_sha256'), ('source-metadata.json', 'source_metadata_sha256'),
                              ('prices.csv', 'converted_sha256')):
                require(cal.digest(Path(item['import'])/name) == manifest[key],
                        'Stored import hash mismatch; validate original files again')
        folder = self.session/job['id']
        folder.mkdir()
        request = {'start': dataset['requested_start'], 'end': dataset['requested_end'], 'calendar': str(CALENDAR),
                   'frequency': 'daily', 'days_per_year': DAYS_PER_YEAR, 'horizon_days': horizon, 'assets': dataset['imports']}
        write_json(folder/'calibration-request.json', request)
        if len(request['assets']) == 1:
            item = request['assets'][0]
            prefix = ['--csv', str(Path(item['import'])/'prices.csv'), str(n), seed, str(horizon), str(DAYS_PER_YEAR),
                      '--quantity', str(item['quantity'])]
        else:
            try:
                calibration, portfolio_text = cal.calibrate(folder/'calibration-request.json')
            except ValueError as exc:
                raise UserError('Portfolio calibration failed. Check aligned observations, positive variance and nonsingular correlation; private diagnostics contain details.', 'calibration_failed') from exc
            (folder/'portfolio.txt').write_text(portfolio_text, encoding='ascii')
            write_json(folder/'calibration.json', calibration)
            prefix = ['--portfolio', str(folder/'portfolio.txt'), str(n), seed]
        settings = {'scenarios': n, 'seed': str(int(seed)), 'horizon_days': horizon, 'days_per_year': DAYS_PER_YEAR,
                    'engines': [option[0] for option in options.values()]}
        write_json(folder/'settings.json', settings)
        hardware = self.public_hardware()
        statuses = {v: {'variant': v, 'name': name, 'state': 'pending' if v in options else 'not-selected'}
                    for v, name in ENGINE_NAMES.items()}
        if not hardware['cuda_available']:
            statuses['cuda'].update(state='unavailable', error=hardware['cuda_reason'])
        if 'cuda' in options:
            statuses['cuda']['requested_device'] = options['cuda'][0]['device']
        with self.lock:
            job.update(settings=settings, provenance=dataset['public'], build=self.identity, hardware=hardware,
                       engine_status=list(statuses.values()),
                       timing_notice='Each engine runs in a fresh process. Engine runtime covers allocation, generation, simulation, sorting and cleanup. Application elapsed includes calibration, process startup and all selected runs. Comparisons are illustrative. Equal seeds across engines do not imply equal samples.')
        for index, (variant, (_, args, device)) in enumerate(options.items()):
            status = statuses[variant]
            executable = self.cuda_executable if device else self.executable
            with self.lock:
                if job['cancel'].is_set():
                    raise Cancelled()
                status['state'] = 'running'
            try:
                if device:
                    current = {d['ordinal']: d for d in self.enumerate_devices(job)}
                    if current.get(device['ordinal']) != device:
                        raise UserError('Selected CUDA device changed or is unavailable. Restart the application to refresh devices.')
                output = self.process([str(executable)]+prefix+args+['--json'], job,
                                      operation=ENGINE_NAMES[variant]+' execution')
                result = json.loads(output)
                if device:
                    cuda = result['cuda']
                    require(cuda['mode'] == 'full-device' and cuda['device_ordinal'] == device['ordinal']
                            and cuda['device_id'] == device['id'] and cuda['device'] == device['name'],
                            'CUDA execution returned an unexpected device or configuration.')
                    result['cuda'] = {k: cuda[k] for k in ('mode', 'device', 'device_ordinal', 'compute_major',
                                                          'compute_minor', 'total_vram_bytes', 'cub_version')}
                if result.get('portfolio'):
                    for asset in result['portfolio']['assets']:
                        asset.pop('initial_price', None)
                result.update(variant=variant, name=ENGINE_NAMES[variant], executable_sha256=cal.digest(executable))
                write_json(folder/('engine-'+str(index)+'.json'), result)
                with self.lock:
                    job['results'].append(result)
                    status['state'] = 'completed'
            except (UserError, ValueError) as exc:
                message = str(exc) if isinstance(exc, UserError) else 'Engine output is invalid. Review private local diagnostics.'
                with self.lock:
                    status.update(state='failed', error=message)
                    job['error'] = message
                    job['engine_failed'] = True

    def add_speedups(self, job):
        times = {r['variant']: r['end_to_end_ms'] for r in job['results']}
        rows = []
        for result in job['results']:
            ratios = {}
            elapsed = result['end_to_end_ms']
            for field, baseline in (('speedup_vs_serial', 'serial'),
                                    ('speedup_vs_parallel_sort', 'openmp-parallel-sort')):
                reference = times.get(baseline, 0)
                ratio = reference/elapsed if elapsed > 0 and reference > 0 else None
                ratios[field] = ratio if ratio is not None and math.isfinite(ratio) else None
            rows.append(result | ratios)
        job['results'] = rows


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Bound even slow HTTP clients; one active analysis/validation worker.
    def __init__(self, address, app):
        self.app = app
        self.slots = threading.BoundedSemaphore(12)
        super().__init__(address, Handler)
    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        super().process_request(request, address)
    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)
    def log_message(self, *args):
        pass
    def reply(self, status, value, mime='application/json', download=None):
        data = json.dumps(value, allow_nan=False).encode('ascii') if mime == 'application/json' else value
        self.send_response(status)
        for key, val in {'Content-Type': mime, 'Content-Length': str(len(data)), 'Cache-Control': 'no-store',
                         'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
                         'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"}.items():
            self.send_header(key, val)
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="'+download+'"')
        self.end_headers()
        self.wfile.write(data)
    def check(self, post=False):
        port = self.server.server_port
        allowed = (f'127.0.0.1:{port}', f'localhost:{port}')
        require(self.headers.get('Host') in allowed, 'Invalid Host')
        origin = self.headers.get('Origin')
        require(origin is None and not post or origin in ['http://'+h for h in allowed], 'Invalid Origin')
        require(self.headers.get('Sec-Fetch-Site') not in ('cross-site',), 'Cross-site access denied')
    def do_GET(self):
        try:
            self.check()
            app = self.server.app
            if self.path == '/api/info':
                self.reply(200, {'engines': app.capabilities, 'max_threads': min(32, os.cpu_count() or 1),
                                 'max_sort_threads': MAX_SORT_THREADS, 'hardware': app.public_hardware(),
                                 'max_file_bytes': MAX_FILE, 'build': app.identity})
            elif self.path.startswith('/api/jobs/'):
                parts = self.path.split('/')
                job = app.jobs[parts[3]]
                result = app.snapshot(job)
                if len(parts) == 5:
                    require(result['state'] in ('completed', 'partial') and result['kind'] == 'run', 'Completed result required')
                    require(parts[4] in ('json', 'csv'), 'Unknown download format')
                    if parts[4] == 'json':
                        self.reply(200, result, download='analysis.json')
                    else:
                        out = io.StringIO(newline='')
                        writer = csv.writer(out)
                        writer.writerow(['backend', 'mode', 'confidence', 'mc_var', 'analytical_var', 'V0', 'unit', 'N', 'seed', 'engine_ms', 'application_ms', 'settings_json', 'provenance_json', 'build_json',
                                         'variant', 'engine_name', 'generation_threads_requested', 'generation_threads_used', 'sort_team_bound',
                                         'gpu_name', 'gpu_ordinal', 'speedup_vs_serial', 'speedup_vs_parallel_sort',
                                         'hardware_json', 'engine_status_json', 'comparison_state', 'engine_sha256'])
                        for r in result['results']:
                            cuda = r['cuda'] or {}
                            for e in r['estimates']:
                                writer.writerow([r['backend'], cuda.get('mode', ''), e['confidence'], e['mc_var'],
                                                 e['analytical_var'], (r.get('portfolio') or r['model'])['initial_value'],
                                                 result['provenance']['unit'], r['scenarios'], r['seed'], r['end_to_end_ms'],
                                                 result['elapsed_ms'], json.dumps(result['settings']), json.dumps(result['provenance']), json.dumps(result['build']),
                                                 r['variant'], r['name'], None if cuda else r['requested_threads'],
                                                 None if cuda else r['threads_used'], None if cuda else r['parallel_sort_threads'] or 1,
                                                 cuda.get('device'), cuda.get('device_ordinal'), r['speedup_vs_serial'], r['speedup_vs_parallel_sort'],
                                                 json.dumps(result['hardware']), json.dumps(result['engine_status']), result['state'], r['executable_sha256']])
                        self.reply(200, out.getvalue().encode('utf-8'), 'text/csv; charset=utf-8', 'analysis.csv')
                else:
                    require(len(parts) == 4, 'Unknown endpoint')
                    self.reply(200, result)
            else:
                files = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
                require(self.path in files, 'Unknown page')
                name, mime = files[self.path]
                self.reply(200, (STATIC/name).read_bytes(), mime)
        except (ValueError, KeyError) as exc:
            self.reply(400, {'error': str(exc)})
        except (ConnectionError, socket.timeout):
            pass
    def do_POST(self):
        try:
            self.check(post=True)
            require(self.headers.get('Content-Type') == 'application/json', 'Expected application/json')
            require(not self.headers.get('Transfer-Encoding'), 'Chunked uploads unsupported')
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BODY:
                self.reply(413, {'error': 'Request exceeds 8 MiB or is empty'})
                self.close_connection = True
                return
            body = self.rfile.read(size)
            require(len(body) == size, 'Incomplete request')
            payload = json.loads(body, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
            require(isinstance(payload, dict), 'Expected JSON object')
            app = self.server.app
            if self.path == '/api/data':
                self.reply(202, app.submit('validate', payload))
            elif self.path == '/api/run':
                self.reply(202, app.submit('run', payload))
            elif re.fullmatch('/api/jobs/[a-f0-9]{24}/cancel', self.path):
                self.reply(200, app.cancel(self.path.split('/')[3]))
            else:
                raise ValueError('Unknown endpoint')
        except (ValueError, KeyError, TypeError) as exc:
            self.reply(400, {'error': str(exc)})
        except (ConnectionError, socket.timeout):
            pass


def serve(executable, port=8765):
    integer(port, 1024, 65535, 'Port')
    app = Application(executable)
    server = Server(('127.0.0.1', port), app)
    print(f'Local Monte Carlo Lab: http://127.0.0.1:{port}', flush=True)
    print('Local files only. Ctrl+C stops the service and cancels its active child.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with app.lock:
            active = app.active
            if active:
                active['cancel'].set()
        deadline = time.monotonic()+15
        while app.active and time.monotonic() < deadline:
            time.sleep(.05)
        server.server_close()
