#include "mc/core.hpp"
#include "mc/portfolio.hpp"
#include "mc/data.hpp"
#include "mc/output.hpp"
#include "mc/version.hpp"
#ifdef MC_HAS_OPENMP
#include "mc/openmp.hpp"
#endif
#ifdef MC_HAS_CUDA
#include "mc/cuda.hpp"
#endif
#include <iomanip>
#include <cmath>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>

namespace {
std::uint64_t positive_integer(const std::string& text) {
    if (text.empty() || text.find_first_not_of("0123456789") != std::string::npos)
        throw std::invalid_argument("Expected an unsigned integer");
    std::size_t used = 0;
    const auto value = std::stoull(text, &used);
    if (used != text.size()) throw std::invalid_argument("Invalid integer");
    return value;
}
}
int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "--version") {
            std::cout << "mc_var " MC_APPLICATION_VERSION " (CSV support enabled)\n";
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--app-capabilities") {
            std::cout << "{\"openmp_built\":"
#ifdef MC_HAS_OPENMP
                      << "true"
#else
                      << "false"
#endif
                      << ",\"cuda_built\":"
#ifdef MC_HAS_CUDA
                      << "true"
#else
                      << "false"
#endif
                      << "}\n";
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--list-cuda-devices") {
#ifdef MC_HAS_CUDA
            const auto devices = mc::cuda_devices();
            mc::write_cuda_devices_json(std::cout, devices);
            return 0;
#else
            throw std::invalid_argument("CUDA support was not built");
#endif
        }
        const bool json_mode = argc > 1 && std::string(argv[argc - 1]) == "--json";
        if (json_mode) --argc;
        std::string backend = "serial";
        int threads = 0, sort_threads = 0;
        std::string cuda_mode = "full-device";
        std::size_t batch_size = 0;
        bool cuda_mode_seen = false, batch_seen = false;
        int cuda_device = 0;
        bool cuda_device_seen = false;
        std::string expected_device;
        bool diagnostics = false, cpu_diagnostics = false;
        bool backend_seen = false, threads_seen = false;
        bool quantity_seen = false;
        double quantity = 1.0;
        std::vector<char*> positional{argv[0]};
        for (int i = 1; i < argc; ++i) {
            const std::string option = argv[i];
            if (option == "--quantity") {
                if (quantity_seen || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --quantity");
                quantity_seen = true;
                const std::string text = argv[++i];
                std::size_t used = 0;
                quantity = std::stod(text, &used);
                if (used != text.size() || !std::isfinite(quantity) || quantity <= 0)
                    throw std::invalid_argument("Quantity must be finite and positive");
            } else if (option == "--backend") {
                if (backend_seen || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --backend");
                backend_seen = true;
                backend = argv[++i];
                if (backend != "serial" && backend != "openmp" && backend != "cuda")
                    throw std::invalid_argument("Backend must be serial, openmp or cuda");
            } else if (option == "--cpu-diagnostics") {
                if (cpu_diagnostics) throw std::invalid_argument("Duplicate --cpu-diagnostics");
                cpu_diagnostics = true;
            } else if (option == "--cuda-diagnostics") {
                if (diagnostics) throw std::invalid_argument("Duplicate --cuda-diagnostics");
                diagnostics = true;
            } else if (option == "--sort-threads") {
                if (sort_threads || i + 1 >= argc) throw std::invalid_argument("Missing or duplicate --sort-threads");
                const auto value = positive_integer(argv[++i]);
                if (!value || value > 10) throw std::invalid_argument("Sort threads must be 1 through 10");
                sort_threads = static_cast<int>(value);
            } else if (option == "--threads") {
                if (threads_seen || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --threads");
                threads_seen = true;
                const auto value = positive_integer(argv[++i]);
                if (value == 0 || value > static_cast<std::uint64_t>((std::numeric_limits<int>::max)()))
                    throw std::invalid_argument("Threads must be a positive int");
                threads = static_cast<int>(value);
            } else if (option == "--cuda-device") {
                if (cuda_device_seen || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --cuda-device");
                const auto value = positive_integer(argv[++i]);
                if (value > static_cast<std::uint64_t>((std::numeric_limits<int>::max)()))
                    throw std::invalid_argument("CUDA device ordinal is out of range");
                cuda_device = static_cast<int>(value);
                cuda_device_seen = true;
            } else if (option == "--cuda-device-id") {
                if (!expected_device.empty() || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --cuda-device-id");
                expected_device = argv[++i];
                if (expected_device.size() != 32 || expected_device.find_first_not_of("0123456789abcdef") != std::string::npos)
                    throw std::invalid_argument("Expected a lowercase CUDA device ID of 32 hexadecimal digits");
            } else if (option == "--cuda-mode") {
                if (cuda_mode_seen || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --cuda-mode");
                cuda_mode_seen = true;
                cuda_mode = argv[++i];
                if (cuda_mode != "full-device" && cuda_mode != "hybrid")
                    throw std::invalid_argument("CUDA mode must be full-device or hybrid");
            } else if (option == "--batch-size") {
                if (batch_seen || i + 1 >= argc)
                    throw std::invalid_argument("Missing or duplicate --batch-size");
                batch_seen = true;
                const auto value = positive_integer(argv[++i]);
                if (value == 0 || value > 10000000 || value > (std::numeric_limits<std::size_t>::max)())
                    throw std::invalid_argument("Hybrid CUDA batch size must be 1 through 10000000");
                batch_size = static_cast<std::size_t>(value);
            } else {
                if (option.rfind("--", 0) == 0 &&
                    !((option == "--csv" || option == "--portfolio") && positional.size() == 1))
                    throw std::invalid_argument("Unknown, misplaced or duplicate option");
                positional.push_back(argv[i]);
            }
        }
        if (cpu_diagnostics && (backend == "cuda" || !json_mode))
            throw std::invalid_argument("--cpu-diagnostics requires a CPU backend and --json");
        if ((threads_seen || sort_threads) && backend != "openmp")
            throw std::invalid_argument("--threads requires the openmp backend");
        if ((cuda_mode_seen || batch_seen || diagnostics || cuda_device_seen || !expected_device.empty()) && backend != "cuda")
            throw std::invalid_argument("CUDA options require the cuda backend");
        if (!expected_device.empty() && !cuda_device_seen)
            throw std::invalid_argument("--cuda-device-id requires --cuda-device");
        if ((cuda_mode == "hybrid") != batch_seen)
            throw std::invalid_argument("--batch-size is required only with --cuda-mode hybrid");
#ifndef MC_HAS_OPENMP
        if (backend == "openmp")
            throw std::invalid_argument("OpenMP backend unavailable; configure MC_ENABLE_OPENMP=ON");
#endif
#ifndef MC_HAS_CUDA
        if (backend == "cuda")
            throw std::invalid_argument("CUDA backend unavailable; configure MC_ENABLE_CUDA=ON");
#endif
        argc = static_cast<int>(positional.size());
        argv = positional.data();
        const bool csv_mode = argc > 1 && std::string(argv[1]) == "--csv";
        const bool portfolio_mode = argc > 1 && std::string(argv[1]) == "--portfolio";
        if (quantity_seen && !csv_mode)
            throw std::invalid_argument("--quantity requires --csv");
        const std::string usage = "Usage: mc_var [scenarios] [seed] OR mc_var --portfolio file [scenarios] [seed] OR mc_var --csv file [scenarios] [seed] [horizon_trading_days] [trading_days_per_year]; options: --quantity positive_number (CSV only) --backend serial|openmp|cuda --threads positive_integer --sort-threads 1..10 (OpenMP only) --cuda-mode full-device|hybrid --batch-size positive_integer --cuda-diagnostics (CUDA only; append --json for structured output) --cpu-diagnostics (CPU only; requires --json)";
        if ((!csv_mode && !portfolio_mode && argc > 3) || (csv_mode && (argc < 3 || argc > 7)) ||
            (portfolio_mode && (argc < 3 || argc > 5)))
            throw std::invalid_argument(usage);
        mc::Request request;
        request.cpu_diagnostics = cpu_diagnostics;
        request.parallel_sort_threads = sort_threads;
        const int first = (csv_mode || portfolio_mode) ? 3 : 1;
        if (argc > first) {
            const auto n = positive_integer(argv[first]);
            if (n > std::numeric_limits<std::size_t>::max())
                throw std::invalid_argument("Scenario count too large");
            request.scenarios = static_cast<std::size_t>(n);
        }
        if (argc > first + 1) request.seed = positive_integer(argv[first + 1]);
        if (request.scenarios == 0)
            throw std::invalid_argument("Scenario count must be positive");
        mc::CsvMetadata metadata;
        mc::Portfolio portfolio;
        if (portfolio_mode) {
            portfolio = mc::load_portfolio(argv[2]);
            request.portfolio = &portfolio;
        }
        std::cout << std::setprecision(10);
        if (csv_mode) {
            const auto horizon_days = argc > 5 ? positive_integer(argv[5]) : 10;
            const auto days_per_year = argc > 6 ? positive_integer(argv[6]) : 252;
            const auto prices = mc::load_prices_csv(argv[2]);
            const auto fitted = mc::calibrate(prices, static_cast<double>(days_per_year),
                                             static_cast<double>(horizon_days));
            request.model = fitted.model;
            request.model.initial_value *= quantity;
            metadata = {prices.size(), fitted.returns_count, prices.front().date,
                        prices.back().date, fitted.mean_log_return,
                        fitted.sample_log_variance, horizon_days, days_per_year};
            if (!json_mode) std::cout << "CSV calibration under GBM; no claim of market predictive validity.\n"
                      << "file=" << argv[2] << " observations=" << prices.size()
                      << " returns=" << fitted.returns_count
                      << " date_start=" << prices.front().date
                      << " date_end=" << prices.back().date << '\n'
                      << "mean_log_return=" << fitted.mean_log_return
                      << " sample_log_variance=" << fitted.sample_log_variance << '\n'
                      << "V0=" << request.model.initial_value
                      << " mu_annual=" << request.model.drift
                      << " sigma_annual=" << request.model.volatility
                      << " T_years=" << request.model.horizon
                      << " horizon_trading_days=" << horizon_days
                      << " trading_days_per_year=" << days_per_year << '\n';
        } else if (!json_mode && !portfolio_mode) {
            std::cout << "Synthetic fixed-parameter demo; not market validation or a benchmark campaign.\n";
        }
        std::unique_ptr<mc::Engine> engine;
#ifdef MC_HAS_CUDA
        if (backend == "cuda") engine = std::make_unique<mc::CudaEngine>(
            cuda_mode == "hybrid" ? mc::CudaMode::Hybrid : mc::CudaMode::FullDevice,
            batch_size, diagnostics, cuda_device, expected_device);
        else
#endif
#ifdef MC_HAS_OPENMP
        if (backend == "openmp") engine = std::make_unique<mc::OpenMPEngine>(threads);
        else
#endif
            engine = std::make_unique<mc::SerialEngine>();
        const auto result = engine->run(request);
        if (json_mode) {
            mc::write_run_json(std::cout, request, result, csv_mode ? &metadata : nullptr);
            return 0;
        }
        std::cout << "backend=" << result.backend << " N=" << request.scenarios
                  << " seed=" << request.seed
                  << " requested_threads=" << result.requested_threads
                  << " threads_used=" << result.threads_used << '\n'
                  << std::setprecision(10);
        if (result.cuda) std::cout << "cuda_mode=" << result.cuda->mode
            << " requested_batch_size=" << result.cuda->requested_batch_size
            << " effective_batch_size=" << result.cuda->effective_batch_size
            << " batch_count=" << result.cuda->batch_count << '\n';
        for (const auto& e : result.estimates) {
            if (portfolio_mode) {
                std::cout << "confidence=" << e.confidence << " mc_var=" << e.var
                          << " analytical_var=unavailable\n";
                continue;
            }
            const auto reference = mc::analytical_var(request.model, e.confidence);
            std::cout << "confidence=" << e.confidence << " mc_var=" << e.var
                      << " analytical_var=" << reference
                      << " difference=" << e.var - reference << '\n';
        }
        std::cout << "end_to_end_ms=" << result.end_to_end_ms << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << '\n';
        return 1;
    }
}
