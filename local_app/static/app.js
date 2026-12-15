'use strict';
const $ = id => document.getElementById(id);
const names = {serial: 'Serial CPU', 'openmp-classic': 'OpenMP Classic',
  'openmp-parallel-sort': 'OpenMP Parallel Sort', cuda: 'CUDA Full Device'};
let dataset = null, active = null, completed = null, info = null, locked = [];
const format = n => n == null ? 'Unavailable' : Number(n).toLocaleString('en-US', {maximumFractionDigits: 8});
const milliseconds = n => n == null ? 'Unavailable' : Number(n).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const ratio = n => n == null ? 'Unavailable' : format(n) + 'x';

function notice(message, success = false) {
  $('notice').setAttribute('role', success ? 'status' : 'alert');
  $('notice').setAttribute('aria-atomic', 'true');
  $('notice').hidden = !message;
  $('notice').textContent = message;
  $('notice').className = success ? 'success' : '';
}
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Service request failed');
  return result;
}
function busy(value) {
  if (value && !locked.length) {
    locked = Array.from(document.querySelectorAll('#start button, #start select, #data button, #data input, #data select, #analysis input, #analysis select'));
    locked = locked.filter(node => !node.disabled);
    locked.forEach(node => { node.disabled = true; });
  }
  if (!value) {
    locked.forEach(node => { node.disabled = false; });
    locked = [];
  }
  $('run').disabled = value || !dataset || !info;
  $('cancel').hidden = !active;
}
function resetData(message = 'Validate data to begin.') {
  dataset = null;
  clearResults();
  $('preview').replaceChildren();
  $('preview').hidden = true;
  $('empty').hidden = false;
  $('reset').hidden = true;
  $('data-state').textContent = 'AWAITING VALIDATION';
  $('status').textContent = message;
  $('run').disabled = true;
}
function clearResults(message = 'Your completed analysis will appear here.') {
  completed = null;
  $('downloads').hidden = true;
  $('result-body').textContent = message;
}
function text(tag, value, parent, cls) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (cls) node.className = cls;
  if (parent) parent.append(node);
  return node;
}
function table(parent, headers, rows, label) {
  const wrap = document.createElement('div');
  wrap.className = 'table-wrap';
  wrap.tabIndex = 0;
  wrap.setAttribute('role', 'region');
  wrap.setAttribute('aria-label', label);
  parent.append(wrap);
  const t = document.createElement('table');
  wrap.append(t);
  const head = t.createTHead().insertRow();
  headers.forEach(h => text('th', h, head).setAttribute('scope', 'col'));
  const body = t.createTBody();
  rows.forEach(row => {
    const tr = body.insertRow();
    row.forEach(v => text('td', v, tr));
  });
}

function datasetSummary(parent, data) {
  const type = {synthetic: 'Synthetic', real: 'Real (declared historical)', unknown: 'Unknown'}[data.data_type];
  const holdings = data.assets.map(a => a.symbol + ' x ' + format(a.quantity)).join(', ');
  text('h3', type + ' ' + (data.assets.length === 1 ? 'single asset' : 'portfolio') + ' | ' + holdings, parent);
  text('p', data.start + ' to ' + data.end + ' | ' + data.unit + ' | ' +
    (data.origin === 'example' ? 'Built-in example' : 'User upload'), parent);
  text('p', 'Source: ' + (data.source || 'Unavailable') + ' | Close adjustment: ' + data.adjustment_policy.replaceAll('_', ' '), parent, 'caption');
  text('p', data.provenance_status, parent, 'caption');
  if (data.assets.length > 1) text('p', 'Aligned Nasdaq coverage: ' + data.aligned_observations +
    ' observations and ' + data.aligned_returns + ' usable returns per asset.', parent);
  table(parent, ['Asset', 'Quantity', 'First date', 'Last date', 'Observations', 'Usable returns', 'Excluded outside interval'],
    data.assets.map(a => [a.name ? a.symbol + ' / ' + a.name : a.symbol, format(a.quantity), a.first_date, a.last_date,
      format(a.observations), format(a.returns_count), format(a.excluded_outside_interval)]), 'Validated holdings and coverage');
  const details = document.createElement('details');
  details.open = true;
  text('summary', 'Calibration | ' + data.days_per_year + ' trading days per year', details);
  table(details, ['Asset', 'Mean log return / day', 'Sample log-return variance / day', 'Price drift / year', 'Volatility / sqrt(year)'],
    data.assets.map(a => [a.symbol, format(a.mean_log_return), format(a.sample_log_variance),
      format(a.drift_annual), format(a.volatility_annual)]), 'Calibration statistics in decimal units');
  if (data.correlation) {
    const symbols = data.assets.map(a => a.symbol);
    table(details, ['Log-return correlation', ...symbols], data.correlation.map((row, i) =>
      [symbols[i], ...row.map(format)]), 'Aligned log-return correlation matrix');
  }
  parent.append(details);
}
function preview(data) {
  dataset = data;
  $('empty').hidden = true;
  $('preview').hidden = false;
  $('preview').replaceChildren();
  $('data-state').textContent = 'VALIDATED LOCALLY';
  $('reset').hidden = false;
  datasetSummary($('preview'), data);
  for (const asset of data.price_preview) {
    const details = document.createElement('details');
    text('summary', asset.symbol + ' validated Close preview (' + data.unit + ')', details);
    const rows = [...asset.first.map(r => ['First rows', r[0], format(r[1])])];
    if (asset.omitted) rows.push([format(asset.omitted) + ' middle rows omitted', '', '']);
    rows.push(...asset.last.map(r => ['Last rows', r[0], format(r[1])]));
    table(details, ['Coverage', 'Date', 'Close'], rows, asset.symbol + ' local price preview');
    $('preview').append(details);
  }
  $('status').textContent = 'Data validated. Ready to run.';
}
function configuration(r) {
  if (r.cuda) return r.cuda.device + ' (device ' + r.cuda.device_ordinal + ')';
  if (r.variant === 'serial') return 'Generation: 1 worker; serial full sort';
  const generation = 'Generation: ' + r.threads_used + ' used / ' + r.requested_threads + ' requested';
  return generation + (r.parallel_sort_threads > 1 ? '; sort team bound: ' + r.parallel_sort_threads :
    r.parallel_sort_threads === 1 ? '; sort team bound: 1 (single worker)' : '; serial full sort');
}
function runtimeChart(parent, results) {
  const max = Math.max(...results.map(r => r.end_to_end_ms));
  const chart = document.createElement('div');
  chart.className = 'runtime-chart';
  text('h3', 'Measured engine runtime', chart);
  text('p', 'Zero origin | scale: 0 to ' + milliseconds(max) + ' ms', chart, 'caption');
  for (const r of results) {
    const row = document.createElement('div');
    row.className = 'runtime-row' + (r.cuda ? ' gpu' : '');
    text('span', r.name, row);
    const bar = document.createElement('meter');
    bar.min = 0;
    bar.max = max || 1;
    bar.value = r.end_to_end_ms;
    bar.setAttribute('aria-label', r.name + ': ' + milliseconds(r.end_to_end_ms) + ' ms');
    row.append(bar);
    text('strong', milliseconds(r.end_to_end_ms) + ' ms', row);
    chart.append(row);
  }
  parent.append(chart);
}
function renderResults(job) {
  const parent = $('result-body');
  parent.className = '';
  parent.replaceChildren();
  datasetSummary(parent, job.provenance);
  const first = job.results[0], unit = job.provenance.unit, hardware = job.hardware;
  text('p', 'Scenarios: ' + format(job.settings.scenarios) + ' | Seed: ' + job.settings.seed +
    ' | Horizon: ' + job.settings.horizon_days + ' trading days | Basis: ' + job.settings.days_per_year +
    ' trading days/year | Application elapsed: ' + milliseconds(job.elapsed_ms) + ' ms', parent);
  text('p', 'CPU: ' + (hardware.cpu_model || 'Unavailable') + ' | Logical processors: ' + format(hardware.logical_processors) +
    (first ? ' | Initial value: ' + format((first.portfolio || first.model).initial_value) + ' ' + unit : ''), parent);
  if (job.state === 'partial' || job.state === 'cancelled')
    text('p', 'Partial comparison | ' + (job.state === 'cancelled' ? 'Analysis cancelled.' : 'One or more selected engines failed.'), parent, 'caption');
  const gpu = job.results.find(r => r.variant === 'cuda');
  const gpuState = job.engine_status.find(r => r.variant === 'cuda');
  const spotlight = document.createElement('div');
  spotlight.className = 'gpu-result';
  text('h3', 'CUDA Full Device | ' + (gpu ? 'Completed' : ({
    'not-selected': 'Not selected', unavailable: 'Unavailable', failed: 'Failed', cancelled: 'Cancelled'
  })[gpuState.state] || gpuState.state), spotlight);
  if (gpu) {
    text('p', configuration(gpu), spotlight);
    text('p', 'Engine runtime: ' + milliseconds(gpu.end_to_end_ms) + ' ms | 95% VaR: ' +
      format(gpu.estimates[0].mc_var) + ' ' + unit + ' | 99% VaR: ' + format(gpu.estimates[1].mc_var) + ' ' + unit, spotlight);
    const baselines = [['OpenMP Parallel Sort', gpu.speedup_vs_parallel_sort], ['Serial CPU', gpu.speedup_vs_serial]];
    for (const [baseline, speedup] of baselines) {
      const ref = job.results.find(r => r.name === baseline);
      text('p', 'Speedup vs ' + baseline + ': ' + ratio(speedup) +
        (ref ? ' | ' + configuration(ref) : ' | No successful baseline in this run') +
        (speedup != null && speedup < 1 ? ' | GPU was slower.' : ''), spotlight);
    }
  } else if (gpuState.error) {
    text('p', gpuState.error, spotlight);
  }
  parent.append(spotlight);
  for (const status of job.engine_status.filter(r => r.variant !== 'cuda' && ['failed', 'cancelled'].includes(r.state)))
    text('p', status.name + ': ' + status.state + (status.error ? ' | ' + status.error : ''), parent);
  if (job.results.length) {
    runtimeChart(parent, job.results);
    const varValue = value => value == null ? 'Unavailable' : format(value) + ' ' + unit;
    table(parent, ['Engine', 'Executed configuration', 'Engine ms', '95% VaR', '99% VaR',
      'Speedup vs OpenMP Parallel Sort', 'Speedup vs Serial CPU', '95% analytical', '99% analytical'],
    job.results.map(r => [r.name, configuration(r), milliseconds(r.end_to_end_ms), ...r.estimates.map(e => varValue(e.mc_var)),
      ratio(r.speedup_vs_parallel_sort), ratio(r.speedup_vs_serial), ...r.estimates.map(e => varValue(e.analytical_var))]), 'CPU and GPU comparison results');
  }
  text('p', 'Speedup is baseline runtime divided by engine runtime. Negative VaR is retained. General portfolio analytical VaR is unavailable.', parent, 'caption');
  text('p', job.timing_notice, parent, 'caption');
  completed = ['completed', 'partial'].includes(job.state) && job.results.length ? job.id : null;
  $('downloads').hidden = !completed;
}

async function follow(job) {
  active = job.id;
  busy(true);
  notice('');
  for (;;) {
    let state;
    try { state = await api('/api/jobs/' + active); }
    catch (error) {
      notice('Connection interrupted. Retrying the current operation.');
      await new Promise(resolve => setTimeout(resolve, 1000));
      continue;
    }
    $('status').textContent = (state.kind === 'validate' ? 'Validating files' : 'Analysis') +
      ' / ' + state.state + ' / ' + (state.elapsed_ms/1000).toFixed(1) + ' s';
    if (state.state !== 'running') {
      active = null;
      busy(false);
      if (state.kind === 'run' && state.provenance) {
        renderResults(state);
        $('results').scrollIntoView({behavior: 'smooth'});
      }
      if (state.state === 'failed') {
        notice(state.error || 'Operation failed.');
      } else if (state.state === 'cancelled') {
        notice('Operation cancelled.');
      } else if (state.state === 'partial') {
        notice('Partial comparison. Review engine status in Results.');
      } else if (state.kind === 'validate') {
        preview(state.dataset);
        busy(false);
        notice('Input validation completed.', true);
      } else {
        notice('Analysis completed.', true);
      }
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 250));
  }
}
function action(fn) {
  return async () => {
    try { await fn(); }
    catch (error) {
      notice(error.message);
      if (!active) {
        $('status').textContent = 'Operation failed. Review the error above.';
        busy(false);
      }
    }
  };
}
function addAsset() {
  if ($('assets').children.length >= 5) return notice('At most five assets are supported.');
  resetData();
  const row = document.createElement('div');
  row.className = 'asset-row';
  row.innerHTML = '<div class="fields"><label>Price CSV<input type="file" class="price" accept=".csv"></label><label>Source metadata JSON<input type="file" class="metadata" accept=".json"></label><label>Quantity<input type="number" class="quantity" value="1" min="0" step="any"></label><label>Format<select class="dialect"><option value="existing_csv">Close CSV</option><option value="kibot_daily">Kibot daily</option></select></label></div>';
  const remove = text('button', 'Remove asset', row);
  remove.addEventListener('click', () => { row.remove(); resetData(); });
  $('assets').append(row);
}
async function encode(file) {
  if (!file) throw new Error('Select both a price CSV and its source metadata JSON for every asset.');
  if (!file.size || file.size > 1048576) throw new Error('Each file must be 1 byte..1 MiB.');
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i+8192));
  return btoa(binary);
}
function integerField(id, min, max, label) {
  const input = $(id), value = Number(input.value);
  if (!input.value || !Number.isInteger(value) || value < min || value > max)
    throw new Error(label + ' must be an integer from ' + min + ' to ' + max + '.');
  return value;
}
function gpuDetails() {
  const device = info.hardware.devices.find(d => String(d.ordinal) === $('gpu').value);
  $('gpu-info').textContent = device ? format(device.memory_bytes / 2**30) + ' GiB | compute capability ' +
    device.compute_major + '.' + device.compute_minor : info.hardware.cuda_reason;
}
$('try').onclick = action(async () => {
  resetData();
  $('upload').hidden = true;
  busy(true);
  await follow(await api('/api/data', {example: $('example').value}));
});
$('use').onclick = () => {
  resetData();
  $('upload').hidden = false;
  if (!$('assets').children.length) addAsset();
  $('data').scrollIntoView({behavior: 'smooth'});
};
$('reset').onclick = () => {
  $('assets').replaceChildren();
  $('upload').hidden = true;
  resetData();
  notice('');
};
$('example').onchange = () => resetData();
$('upload').onchange = () => resetData();
$('add').onclick = addAsset;
$('validate').onclick = action(async () => {
  resetData();
  busy(true);
  const assets = [];
  for (const row of $('assets').children) assets.push({csv: await encode(row.querySelector('.price').files[0]),
    metadata: await encode(row.querySelector('.metadata').files[0]),
    quantity: Number(row.querySelector('.quantity').value), format: row.querySelector('.dialect').value});
  await follow(await api('/api/data', {calendar: $('calendar').value, start: $('start-date').value, end: $('end-date').value, assets}));
});
$('analysis').onchange = event => {
  if (event.target === $('gpu')) gpuDetails();
  clearResults('Settings changed. Run analysis to compare the current configuration.');
};
$('run').onclick = action(async () => {
  clearResults('Analysis requested. Results will appear when the operation ends.');
  if (!dataset || !info) throw new Error('Validate a dataset and wait for hardware detection.');
  const engines = Array.from(document.querySelectorAll('.engine input:checked'), input => {
    const variant = input.value;
    if (variant === 'serial') return {backend: 'serial'};
    if (variant === 'cuda') return {backend: 'cuda', mode: 'full-device', device: integerField('gpu', 0, 2**31-1, 'CUDA device')};
    const classic = variant === 'openmp-classic';
    const threads = integerField(classic ? 'threads' : 'parallel-threads', 1, info.max_threads, 'Generation threads');
    return classic ? {backend: 'openmp', threads} :
      {backend: 'openmp', threads, sort_threads: integerField('sort-threads', 1, info.max_sort_threads, 'Sort team bound')};
  });
  busy(true);
  await follow(await api('/api/run', {dataset: dataset.id, scenarios: integerField('scenarios', 1, 10000000, 'Scenarios'),
    seed: $('seed').value, horizon_days: integerField('horizon', 1, 2520, 'Horizon'), engines}));
});
$('cancel').onclick = action(async () => {
  if (active) {
    await api('/api/jobs/' + active + '/cancel', {});
    $('status').textContent = 'Cancellation requested. Waiting for child-process cleanup.';
  }
});
for (const extension of ['json', 'csv']) $(extension).onclick = () => {
  if (completed) {
    const a = document.createElement('a');
    a.href = '/api/jobs/' + completed + '/' + extension;
    a.download = 'analysis.' + extension;
    a.click();
  }
};
(async () => {
  try {
    info = await api('/api/info');
    for (const id of ['threads', 'parallel-threads']) {
      $(id).max = info.max_threads;
      $(id).value = Math.min(4, info.max_threads);
      $(id).disabled = !info.engines.openmp.available;
    }
    $('sort-threads').disabled = !info.engines.openmp.available;
    const descriptions = {serial: 'Single worker for generation and full sort',
      'openmp-classic': 'Configurable generation threads; serial full sort',
      'openmp-parallel-sort': 'Independent generation threads and full-sort team bound',
      cuda: 'Simulation and full sort on the selected GPU'};
    for (const [variant, name] of Object.entries(names)) {
      const capability = info.engines[variant.startsWith('openmp') ? 'openmp' : variant];
      const label = document.createElement('label');
      label.className = 'engine' + (capability.available ? '' : ' unavailable');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = variant;
      input.disabled = !capability.available;
      input.checked = variant === 'serial';
      label.append(input);
      text('b', name, label);
      text('small', capability.available ? descriptions[variant] : 'Unavailable: ' + capability.reason, label);
      $('engines').append(label);
    }
    const hw = info.hardware;
    $('hardware').textContent = 'CPU: ' + (hw.cpu_model || 'Unavailable') + ' | Logical processors: ' +
      format(hw.logical_processors) + ' | Build: Serial' + (hw.openmp_built ? ' + OpenMP' : '') +
      (hw.cuda_built ? ' + CUDA Full Device' : ' (CPU only)') + ' | CUDA: ' + hw.cuda_reason;
    $('gpu').replaceChildren();
    text('option', hw.devices.length ? 'Select a CUDA device' : 'Unavailable', $('gpu')).value = '';
    for (const device of hw.devices) {
      const option = text('option', 'Device ' + device.ordinal + ' | ' + device.name, $('gpu'));
      option.value = String(device.ordinal);
    }
    $('gpu').disabled = !hw.devices.length;
    gpuDetails();
    if (!locked.length) busy(false);
  } catch (error) { notice('Service unavailable: ' + error.message); }
})();
