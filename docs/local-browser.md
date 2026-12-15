# Local browser application

A local Windows interface for the existing C++17 engines. It uses Python 3.11+
standard-library HTTP/process handling and buildless HTML/CSS/JavaScript. There
are no pip/npm runtime dependencies, accounts, network data requests or telemetry.
The application is separate from formal benchmark and acceptance workflows.

Recipients without development tools can use the [Windows CPU portable package](windows-portable.md).
The source-based startup below remains the development path, including optional CUDA.

## Start

From the repository root, in PowerShell:

```powershell
python -B scripts/start_local.py
```

Open **http://127.0.0.1:8765**. Use a real Python 3.11+ installation on PATH (not
an unconfigured Windows Store alias). On the development computer the equivalent
command is `C:/Users/rahma/anaconda3/python.exe -B scripts/start_local.py`.
Prerequisites: Windows PowerShell 5.1, Git, Visual Studio 2022 C++ build tools
(including its Windows SDK), CMake >=3.24 and Ninja available on PATH. The launcher
loads the installed Visual Studio x64 developer environment in its child only,
configures a dedicated ignored build directory, and builds current Release
sources. It never changes global settings. CPU startup uses CUDA OFF and does
not discover the Toolkit. Compiler/build failures stop startup without fallback.

Optional explicit configurations:

```powershell
python -B scripts/start_local.py --cuda
python -B scripts/start_local.py --serial-only --port 8766
```

CUDA requires an installed compatible Toolkit, driver and NVIDIA GPU. The build
targets native GPU architecture. Rebuild if the selected GPU architecture lacks
a compatible image. The application lists devices visible to the CUDA runtime
and requires a physical device choice. Native execution checks the chosen ordinal
and device identity. Discovery and execution failures have separate statuses.
The application exposes CUDA Full Device exclusively.

For native troubleshooting, `mc_var --app-capabilities` reports build flags
and `mc_var --list-cuda-devices` lists visible ordinals, models, memory and
compute capability. A native CUDA run accepts `--cuda-device <ordinal>` and
optionally `--cuda-device-id <id>` to verify the selected identity. Native runs
that omit device selection retain ordinal 0. Treat inventory device IDs as
local diagnostic identifiers.

`--executable <path>` is an operator-only startup option, never a browser input.
It requires the build's `local-app-build.json` Release/source/executable SHA-256
fingerprints to match. Prefer the default rebuilding command. This is local
staleness detection, not signed build provenance. Ctrl+C stops the service and
cancels an active child. Closing a browser tab does not cancel a job; use Cancel.

## Quick walkthrough

1. Run the startup command above and open http://127.0.0.1:8765.
2. Select Single asset or Two-asset portfolio, click **Try an example**, then
   **Run analysis**. Serial is a usable default; select other available engines
   for a sequential comparison.
3. Read V0, the valuation unit, 95%/99% VaR, horizon, N and seed alongside the
   actual backend/mode. Negative VaR is retained; general portfolio analytical
   VaR is unavailable. Engine and application times have different scopes and
   are illustrative. Download JSON/CSV explicitly when needed.
4. For local files, choose **Use my data**, select each supported CSV and its
   metadata JSON, set positive quantities and the supported calendar/date range,
   then **Validate files**. Review the preview before running. The contracts
   below describe required metadata and rejected inputs.
5. Use **Cancel operation** for an active job, or Ctrl+C in the service terminal
   to stop the service and clean up its active child. Closing the tab alone does
   not stop the service.

## Examples and local data

Click **Try an example**, then **Run analysis**. Choose a single asset or the
two-asset portfolio. `local_app/examples` contains original redistributable
artificial prices and metadata, deliberately aligned to five actual session
dates. They are not market observations. Their example.invalid URLs label
artificial provenance, not fetched or independently verified sources.

For user files choose **Use my data**, add 1..5 assets, and select both a price
file and the original source metadata JSON for each asset. Set each positive
quantity, the inclusive date interval and the explicit session calendar. Click
**Validate files** before running. The browser uploads only selected file bytes;
server filesystem paths and executable commands cannot be supplied through it.

Supported UTF-8 (optional BOM), unquoted comma-separated CSV dialects, LF/CRLF:

- `date,close`, with ISO YYYY-MM-DD dates.
- `Date,Open,High,Low,Close,Volume` or
  `Date,Open,High,Low,Close,Adj Close,Volume`, with ISO dates. Explicit Close is
  used; Adj Close is never substituted. All numeric fields are validated.
- Explicit **Kibot daily**: headerless MM/DD/YYYY,Open,High,Low,Close,Volume.

XLSX, arbitrary column mappings, other date formats, quoted records, intraday
prices, FX conversion and missing/duplicate/unsorted records are unsupported.
Every original row is validated, even outside the selected interval. The existing
`scripts/import-equity-data.ps1` performs conversion and explicit inclusive
filtering, recording excluded counts and transformations. Reordering is never
enabled. Original CSV and metadata bytes are retained unchanged with SHA-256.
The dataset panel lists declared names where provided, symbols, holdings,
currency, source, adjustment, date coverage, observation and usable-return
counts. The local Close preview marks the first and last rows and the number
omitted. Editing or resetting the dataset invalidates the preview and results.

Metadata follows `data/source-metadata.example.json`, with two additional required
fields, `currency_basis_url` and `close_definition`. Replace every placeholder
with the actual source details. Required declarations are source_name,
source_url, symbol, currency, retrieved_utc (original valid nonfuture UTC time),
download_method, price_adjustment_policy, price_policy_url,
local_reuse_conditions, reuse_policy_url, local_use_verified=true,
redistribution_permission, data_kind, currency_basis_url, close_definition.
Adjustment must explicitly be unadjusted, split_adjusted, or
split_and_dividend_adjusted; a Close header alone establishes none of these.
Source/price/reuse URLs must be HTTPS without credentials. Do not include API
keys or secrets. The importer validates declarations; it does not authenticate
provider identity, rights, prices or the operator's verification assertion.
The UI explicitly distinguishes declarations from locally checked hashes/session
sequences. See [data rights](data-rights-and-calendar.md) before using provider
files. Nothing in this application grants redistribution or publication rights.

Only the existing bounded **Nasdaq US cash equities 2023..2025** calendar is
supported. Requested dates outside that coverage fail. Every asset must exactly
match the same expected sessions, including interval edges, with at least three
observations. Early closes are sessions. No intersection, filling, interpolation
or multi-session daily return substitution occurs. No upload can replace or
extend the calendar. A calendar is not proof of individual-security coverage.

All assets must share currency (the explicit common valuation unit), source,
adjustment policy, Close definition and data kind, with unique symbols. There
is no currency conversion. Single-asset calibration invokes the existing C++
`--csv` tool; its new optional `--quantity` scales only initial holding value
before Engine::run (default 1, CSV only). Portfolio calibration calls the existing
`calibrate_portfolio.calibrate` function and serializes unchanged portfolio-v1;
asset order is ascending ASCII ticker. The pre-run panel uses the same
single-asset log-return and sample-variance formulas and the existing portfolio
calibrator's statistics. It shows decimal per-day log-return moments, per-year
price drift, volatility per square root of year, and aligned return correlations
for portfolios. The final results retain the validated dataset snapshot.
Portfolio correlation/Cholesky checks and unsupported near-singular cases remain
unchanged. No general analytical portfolio VaR is manufactured.

## Analysis, limits and timing

Select one or several available engines for sequential comparison. Scenarios:
1..10,000,000; seed: uint64, kept as text to preserve every bit; horizon:
1..2520 trading days, at 252 observations/year. Select Serial CPU, OpenMP Classic,
OpenMP Parallel Sort and CUDA Full Device independently. Each OpenMP variant
accepts a generation thread request in 1..min(32, logical CPU count).
Classic uses a serial full sort. Parallel Sort accepts a separate sort team
bound of 1..10, including single-worker sorting at 1. Choose a visible CUDA
ordinal even on a single-GPU machine. The application rejects unsupported GPU
options before executing the comparison. One operation at a time is allowed.

Results report the executed configuration, validated holdings, coverage, V0,
95%/99% VaR, horizon, scenario count, seed, currency, hardware and runtime.
Negative VaR is retained. General portfolio analytical VaR is unavailable.
The GPU summary uses the engine-reported model and ordinal. Engine time covers
allocation, RNG, simulation, quantile, required transfers, synchronization and
cleanup, excluding shared calibration and output. Application elapsed also
includes calibration, process startup and sequential execution. Each engine
runs in a fresh process. Timings are illustrative. Equal seeds across engines
do not imply equal samples. The zero-origin chart and accessible table show
measured engine runtimes. Speedup divides the successful same-run baseline
runtime by the row runtime, separately for Serial CPU and OpenMP Parallel Sort.

Jobs expose running, completed, partial, failed and cancelled states. Cancel
requests wait for owned child cleanup. Per-child timeout is 120 seconds, with
a 180-second job deadline checked during child execution. A failed variant
retains successful rows and labels the comparison partial. Cancelled jobs can
show retained rows with downloads disabled. Explicit JSON/CSV exports include
summary provenance, settings, hardware, status and build hashes. Close preview
rows, private local paths, source URLs and hardware UUIDs stay out of exports.

Network/request limits: bind IPv4 loopback only; explicit localhost/127.0.0.1
Host allowlist, same-origin JSON POSTs, cross-site rejection, no CORS, no-store,
CSP and fixed static routes. Each file <=1 MiB; JSON request <=8 MiB (base64
included), at most 12 simultaneous HTTP handlers with 10-second socket timeout.
At most 12 validated datasets and 60 jobs per server session. A 512 MiB aggregate
app-storage admission limit reserves one maximum request; derived bounded
artifacts may add a small overhead. There is no arbitrary filesystem API.

Uploads, imports, settings, calibration artifacts, exact engine JSON and job
records stay under ignored `data/local/browser-app/<random-session>/`. Original
user files are never modified. Restarting drops in-memory session/job IDs but
preserves these files. No automatic recursive deletion runs. To free space,
stop the service and archive/remove only the identified browser-app session
folders; do not remove other `data/local` evidence. Port conflicts fail startup.
This is a local research tool, not a hardened public multiuser server.

## Verification

`ctest --test-dir build-local-app --output-on-failure` runs the registered current
engine regressions and the browser-service adapter tests. The latter compare
HTTP results against direct CLI JSON for identical artificial requests, exercise
single/portfolio and available engine configurations, downloads, malformed input,
missing metadata/calendar/sessions, invalid parameters, unavailable backend,
process failure/timeout, cancellation and request/file size guards. Tests use
Windows PowerShell for imports; those integration cases skip explicitly on
non-Windows hosts. Python >=3.11 is required for registration. Hosted CPU builds
remain CUDA OFF. Synthetic GPU checks are connectivity/regression checks, not
new campaigns, profiling or sanitizer studies.

## First local version: delivery and verification status (2026-10-30)

The first local application version is delivered within its documented Windows,
loopback-only research scope: synthetic examples, 1..5 long holdings in one unit,
strict supported local-file imports/calibration, available serial/OpenMP/CUDA
modes, sequential comparisons, cancellation and explicit result downloads.
The implementation and follow-ups are published through
[9a9c35349ad2eb6649102751c99cb09a6c3b28e0](https://github.com/rahmancelik74-cmd/vaR-hpc/commit/9a9c35349ad2eb6649102751c99cb09a6c3b28e0),
with successful [exact-SHA CI](https://github.com/rahmancelik74-cmd/vaR-hpc/actions/runs/40982418499).
This is local software delivery, not public production readiness, academic submission or completion of the whole graduation project.

Evidence is separated by method. Automated service/controller/engine checks
cover direct CLI equivalence, input rejection, process failure/timeout, actual
child cancellation/cleanup, recovery, export contents and private diagnostic
bytes/encoding. Controller doubles verify presentation logic and stale-download
invalidation; they are not visual browser tests. Hosted CPU CI is separate from
local Windows/CUDA execution.

Later direct browser observations were supplied from a **separate session**.
The private observation notes and referenced corrected-error screenshots were
reviewed for this documentation closeout; they are not reproduced here. They
are externally supplied observations, not browser tests executed by the
initial implementation session or repeated in this documentation review. The records identify
the delivered revisions as reported context, rather than independently querying
Git or CI or proving the running service's source-to-binary identity. Repository
HEAD/remote and the implementation CI result were checked separately here.

| Separate-session observed coverage | Technical conclusion and boundary |
| --- | --- |
| Synthetic single-asset and two-asset analysis; serial/OpenMP/CUDA full-device comparison | Real results displayed, negative VaR retained and general portfolio analytical VaR unavailable; no statistical acceptance or benchmark claim. |
| Portfolio CUDA hybrid, N=10003, batch=257 | Successful display with 39 batches (final payload 237); equal seeds across modes do not imply equal samples. |
| Synthetic file selection, metadata/calendar validation, preview and analysis | Supported local-file flow observed; missing metadata/session and malformed-file rejection observed. The original malformed-file attempt reached the minimum-row guard, so it alone did not test nonnumeric-price rejection. |
| Cancellation followed by a successful small analysis; rejection with no engine selected | Cancelled/rejected operations removed prior results/download controls; browser observation did not independently inspect the OS process tree. |
| Browser JSON/CSV download buttons and parsed files | Settings and values matched across downloads and rounded displayed values; raw precision remained available. Visible times used two decimals after page reload. |
| Corrected minimum-observation error at desktop and 390x844 | Concise rejection without trace/path/source excerpts or corrupted path characters; failed state, disabled Run analysis and no completed result/download controls observed. Alert role and aria-atomic were checked in the DOM. The narrow error page had equal scrollWidth/clientWidth, with no horizontal overflow observed. |

These specific observations supersede blanket statements that those flows and
the reproduced corrected-error view still await manual inspection. Coverage does
not establish every responsive layout, full keyboard/focus behavior, a complete
accessibility or screen-reader audit, or independent browser-session OS cleanup
verification. Other error cases, UTF-8 child behavior and exact diagnostic-byte
preservation rely on the automated checks, not on the corrected-error screenshot.
The 2023..2025 Nasdaq calendar, supported file dialects, provenance declarations,
GBM/model limitations and resource limits above remain in force. No private
provider data or new research campaign was used for this closeout.

## Presentation follow-up and verification boundary (2026-10-30)

Visible application elapsed milliseconds and engine wall milliseconds now use
exactly two decimal places. The running-state seconds already use one decimal
place. These are display-only formats: raw engine values, timing definitions,
JSON/CSV precision and VaR formatting are unchanged.

Starting a replacement analysis invalidates the previous download identity before
the request is sent. Thus an immediately rejected request, failed/cancelled job,
or replacement dataset cannot keep exporting the previous result as current.
Controller tests cover this lifecycle and unchanged result data, using explicitly
labelled test doubles; they are not browser evidence.

Historically, the implementation session's browser inventory was empty and
Chrome was unavailable; Windows Computer Use stopped before navigation because
it could not determine the current URL confidently for policy checks. No bypass
was attempted. Those failed attempts remain accurate observations from that
session, while later separate-session browser coverage is summarized above.

Independent checks exercise real HTTP-to-C++ hybrid portfolio N=10003, batch=257
(39 batches, final payload 237), strict synthetic upload errors, cancellation and
recovery. JSON/CSV response parsing checks settings, estimates and raw engine
milliseconds. These checks do not establish browser download behavior or visual
presentation. No private provider data or formal campaign is involved.

## Public errors and private diagnostics

Expected importer validation guards now attach explicit error codes. The optional
`-ErrorReportFile` importer parameter writes a schema_version=1 sidecar containing
only that code; existing invocations keep their success JSON and nonzero failure
behavior. The browser adapter accepts only known codes and uses authored English
messages. It never parses PowerShell stack text to infer a cause. Unknown child
failures identify the operation and suggest retrying/reviewing private diagnostics
without claiming an unknown cause. The public job keeps its compatible `error`
string and adds `error_code`; exception traces, paths and commands are excluded.

Each child stdout/stderr stream is stored verbatim as `.stdout.bin`/`.stderr.bin`
under the private app session/job directory. Sibling `.process.json` records keep
argv, operation, return code and encoding policy; Python exception chains are
stored in private `*-exception.txt` files. None has an HTTP download route.
Importer children invoked with the sidecar option explicitly select UTF-8 for
redirected console output within that child only. Other stderr encodings are
not guessed: original bytes are authoritative. No console/Git setting is changed
globally, and diagnostic bytes are never normalized or substituted.

Error notices use alert semantics; successful notices use status semantics.
Status and notice containers allow wrapping within narrow widths. Controller
regressions cover failed/cancelled/replaced-result invalidation. Focused real
Windows HTTP/importer checks cover insufficient rows, nonnumeric price with
sufficient rows, missing sessions, missing metadata, unexpected process failure,
private exact-byte capture, UTF-8 non-ASCII output and valid-analysis recovery.
The registered local-browser CTest includes these focused checks.

During the error implementation follow-up, the implementation session could not open a browser
tab and did not perform direct visual verification. The separate session later
reproduced the corrected minimum-observation error at desktop and narrow widths;
the current-status summary above records that observation and its limits.
HTTP/controller tests remain distinct from browser verification.

## Portable delivery follow-up (2026-11-01)

The [portable preview guide](windows-portable.md#windows-vm-follow-up-2026-11-01)
records later Windows VM GUI checks and separately attributed manually reported cancellation/
recovery observations. The runnable release asset is available from that guide.
The reported cancellation interaction did not show a visible notice; the
presence of a page-level notice does not establish its visibility in that viewport.
The automated guest development-tool inventory and full clean-system acceptance
remain unverified. This documentation follow-up does not rebuild the ZIP or
change engine behavior, research evidence or academic-delivery status.
