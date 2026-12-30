# Monte Carlo Lab

[![CPU build and tests](https://github.com/rahmancelik74-cmd/vaR-hpc/actions/workflows/build.yml/badge.svg)](https://github.com/rahmancelik74-cmd/vaR-hpc/actions/workflows/build.yml)

GPU Accelerated Monte Carlo Simulation for Financial Risk Analysis. Individual
capstone project by Abdurrahman Celik, Uskudar University. Version 0.3.0.

This C++17 program estimates Value-at-Risk: the loss a position should stay
under with 95% or 99% probability. It simulates up to 10 million price scenarios
on one of three engines: serial C++, OpenMP or CUDA. The project asks when a GPU
saves time over a parallel CPU version of the same calculation.

## Results

| Scenarios | Serial | OpenMP, fastest setting | CUDA | Fastest engine |
| ---: | ---: | ---: | ---: | :--- |
| 100,000 | 9.7 ms | 3.9 ms | 95.2 ms | CPU, by 24.5x |
| 1,000,000 | 106.2 ms | 32.9 ms | 98.3 ms | CPU, by 3.0x |
| 10,000,000 | 1,173.2 ms | 411.7 ms | 116.6 ms | GPU, by 3.5x |

This is a summary: it shows only the fastest OpenMP setting for each size. Each
time is the mean of 10 runs after 3 warm-ups. Every run is a new process, so the
CUDA times include GPU start-up. Measured on 3 November 2026 on an Intel Core
i7-12650H with an NVIDIA RTX 4060 Laptop GPU under Windows.
[Method and limits](evidence/parallel-full-sort-20261103/README.md),
[all rows](evidence/parallel-full-sort-20261103/aggregate.csv).

### What the measurements show

- **Sorting was the bottleneck.** With single-threaded `std::sort`, sorting took
  more than 90% of the 10-million-scenario OpenMP run on 4, 8 and 10 threads
  ([stage timings](docs/cpu-stage-diagnostics.md)). A
  [parallel merge sort](docs/parallel-full-sort.md) cut that run from 1,088.9 ms
  to 411.7 ms on 8 threads.
- **The GPU has a fixed cost.** A CUDA run takes about 95 ms even for 100,000
  scenarios, so the CPU wins on small inputs. In a separate
  [stage measurement](evidence/parallel-full-sort-20261103/gpu-stages.csv) at
  10 million scenarios, the GPU pipeline itself took 23 ms of a 105 ms run.
- **Two quantiles do not need a full sort.** Picking them with `std::nth_element`
  was 11 times faster than sorting: 76 ms against 839 ms at 10 million scenarios.
  This is a [stand-alone experiment](docs/quantile-selection-experiment.md);
  the engines still sort.

An [earlier campaign](docs/cpu-gpu-benchmark.md#formal-primary-result-2026-10-19)
on 19 October reported CUDA at 8.3x the best OpenMP run and 9.7x serial, short of
the project's 10x serial target. That OpenMP version still sorted on one thread,
which favored the GPU. In the 3 November campaign above, the GPU leads the parallel
sort by 3.5x and serial by 10.06x, which meets the target.

## How the results are checked

The single-asset model has a closed-form answer. At 10 million scenarios and
averaged over five random seeds, every engine landed within 0.03% of it, at both
95% and 99%; the project accepts up to 1%
([all eight checks](evidence/v030-convergence-windows-20261020/acceptance-10m.csv)).
Separate tests feed identical random inputs to the CPU and GPU engines and compare
the results.

GitHub Actions builds and tests the CPU version on Linux and Windows. The hosted
runners do not execute CUDA, so those tests run on the development laptop.

The contribution is computational. Nothing here claims to predict real markets.

## Try it

- **Windows, no build tools:** download the
  [portable CPU preview](https://github.com/rahmancelik74-cmd/vaR-hpc/releases/tag/portable-cpu-v1-preview).
  It is unsigned.
- **Local browser app from source:** run `python -B scripts/start_local.py`, then
  open `http://127.0.0.1:8765`. See [prerequisites and limits](docs/local-browser.md).
- **Command line:** see [Build](#build).

## Documentation

- **Use:** [local browser app](docs/local-browser.md),
  [Windows portable package](docs/windows-portable.md),
  [demo launchers](docs/live-demos.md), [synthetic demo](docs/synthetic-demo.md),
  [experiment runner](docs/experiments.md)
- **Engines:** [OpenMP](docs/openmp.md), [parallel sort](docs/parallel-full-sort.md),
  [CUDA](docs/cuda-skeleton.md), [CUDA in bounded batches](docs/cuda-hybrid.md),
  [portfolios of 1 to 5 assets](docs/portfolio.md),
  [portfolio batches](docs/portfolio-hybrid.md)
- **Measurements:** [CPU scaling](docs/cpu-benchmark.md),
  [CPU and GPU campaigns](docs/cpu-gpu-benchmark.md),
  [CPU stages](docs/cpu-stage-diagnostics.md),
  [GPU stages](docs/cuda-stage-diagnostics.md),
  [quantile selection](docs/quantile-selection-experiment.md),
  [portfolio campaign](docs/portfolio-campaign.md),
  [memory bandwidth baseline](evidence/v030-dram-baseline-20261020/README.md) and
  [its reference limits](docs/acceptance-source.md#documented-peak-interpretation-audit-2026-10-21)
- **Evidence:** [evidence guide](docs/evidence-guide.md),
  [reproducibility](docs/reproducibility.md),
  [requirements audit](docs/requirements-audit.md),
  [portfolio delivery status](docs/portfolio.md#published-implementation-and-hosted-ci)
- **Data:** [historical import](docs/historical-data.md),
  [data rights and calendar](docs/data-rights-and-calendar.md)
- **License and signing:** project code and synthetic fixtures use the
  [MIT License](LICENSE). Third-party components keep their own licenses, and
  provider data is not licensed here. Portable downloads are unsigned; see the
  [code signing policy](docs/code-signing.md).

## Implementation

- C++17, CMake and CTest with serial, OpenMP and optional CUDA backends.
- Shared Engine interface with backend-owned RNG, storage, valuation and quantiles.
- CSV validation, log-return calibration and an analytical single-asset GBM reference.
- Single-asset validation and separately scoped 1..5-asset portfolio extensions.
- Reproducible experiment recorders, stage diagnostics and convergence figures.
- A local browser application and a Windows portable CPU preview.

## Build

CMake and a C++17 compiler are required. An NVIDIA GPU is not required to start.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --parallel
ctest --test-dir build -C Release --output-on-failure
```

Linux or a single-configuration Ninja/MinGW build:

```sh
./build/mc_var 10000 42
```

Windows Visual Studio multi-configuration build, using PowerShell:

```powershell
.\build\Release\mc_var.exe 10000 42
```

The example uses `V0=100`, annual `mu=0.05`, `sigma=0.20` and `T=1` year.
These are demo values, not the final data or horizon. Output includes 95%/99%
Monte Carlo VaR, analytical VaR, their difference and one run's elapsed time.
A single run is neither a benchmark campaign nor a 1% convergence guarantee.

## CSV mode

Version check: `mc_var.exe --version` must report
`mc_var 0.3.0 (CSV support enabled)`. Registered tests depend on the platform
and selected CMake options; inspect them with `ctest --show-only=json-v1`.
Configure a separate build directory, compile and run the registered tests:

```powershell
cmake -S . -B build-x64 -G "Visual Studio 17 2022" -A x64
cmake --build build-x64 --config Release --parallel
ctest --test-dir build-x64 -C Release --output-on-failure
.\build-x64\Release\mc_var.exe --csv .\data\synthetic_prices.csv 10000 42 10
```

Linux: `./build/mc_var --csv data/synthetic_prices.csv 10000 42 10`.

The final argument specifies a 10-trading-day horizon. CSV mode defaults to
252 trading days/year and one asset unit; V0 is the last row's closing price.
The study convention is a 10-trading-day horizon with 252 trading days/year.
To specify the annual scale explicitly, use `--csv file.csv 10000 42 10 252`.

CSV contract: the exact header `date,close`; two columns; YYYY-MM-DD dates;
decimal dot; unique, increasing dates; finite, positive prices.
UTF-8 BOM and CRLF are supported. Quoted fields, extra columns, semicolons,
decimal commas and blank records are unsupported. Invalid rows are not skipped;
an error identifies the line number. At least three prices are required.

Each record represents the next trading observation. The C++ CSV reader checks
dates and ordering but does not infer exchange sessions. The separate importer
and browser workflow validate completeness against the supplied Nasdaq
2023-2025 calendar; see [calendar scope](docs/data-rights-and-calendar.md).
Provider conversion must document the price-adjustment policy; Close and
adjusted Close are not interchangeable.

`data/synthetic_prices.csv` is hand-written software test data, not evidence of
a real stock, price provider or market performance. It contains only 12 prices;
no claim is made that this is sufficient for statistical model calibration.
CSV loading/calibration is outside the engine's `end_to_end_ms` measurement.

Calibration uses sample variance with denominator n-1 for n log returns.
Annual price drift equals annual mean log return plus half the annual variance.
See `docs/requirements-design.md` for details.

## Computational workflow

1. Validate input observations, provenance and model parameters.
2. Calibrate annual GBM parameters from log returns outside engine timing.
3. Evaluate the analytical reference and validate the serial implementation.
4. Compare backends using common inputs and independent-seed analytical checks.
5. Execute serial, OpenMP or CUDA through the shared Engine interface.
6. Report engine wall time, separately scoped stage diagnostics, convergence
   and reproducibility metadata.

The single-asset implementation is the validation and performance baseline.
Profiling-driven optimization and multi-asset valuation are separate extensions
with their own validation requirements; they do not replace the baseline.

## Sources

- https://docs.nvidia.com/cuda/curand/device-api-overview.html
- https://cmake.org/cmake/help/latest/guide/tutorial/index.html

## RNG note

`std::normal_distribution` need not produce identical output across standard
library implementations. The same seed does not imply identical CPU/GPU samples.
Cross-engine numerical tests use pre-generated common inputs. The validated
CUDA path uses device cuRAND and CUB; versions and hardware are
recorded in [the environment inventory](docs/environment.md).

## Structured experiment output (v0.2.2)

Append `--json` to a normal CLI call for schema-versioned output. See
[docs/experiments.md](docs/experiments.md) for the PowerShell experiment runner,
metadata, timing boundary and verification limits. Start with `-Mode smoke`.
