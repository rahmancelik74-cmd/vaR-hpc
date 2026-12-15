#pragma once
#include "mc/core.hpp"
#include <iosfwd>

namespace mc {
struct CudaDevice {
    int ordinal;
    std::string name, id;
    std::size_t memory_bytes;
    int compute_major, compute_minor;
};
std::vector<CudaDevice> cuda_devices();
void write_cuda_devices_json(std::ostream& out, const std::vector<CudaDevice>& devices);
enum class CudaMode { FullDevice, Hybrid };
// Full-device path, 1 through 10000000 scenarios, subject to memory preflight.
class CudaEngine final : public Engine {
public:
    explicit CudaEngine(CudaMode mode = CudaMode::FullDevice, std::size_t batch_size = 0,
                        bool diagnostics = false, int device = 0, std::string expected_id = {})
        : mode_(mode), batch_size_(batch_size), diagnostics_(diagnostics),
          device_(device), expected_id_(expected_id) {}
    Result run(const Request& request,
               const std::vector<double>* common_normals = nullptr) const override;
private:
    CudaMode mode_;
    std::size_t batch_size_;
    bool diagnostics_;
    int device_;
    std::string expected_id_;
};
} // namespace mc
