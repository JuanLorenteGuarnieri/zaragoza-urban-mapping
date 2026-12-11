#pragma once

#include <filesystem>
#include <string>
#include <vector>

namespace urban::io {

struct UcpValidationIssue {
    std::string code;
    std::string message;
    std::filesystem::path path;
};

struct UcpValidationReport {
    bool valid{false};
    std::vector<UcpValidationIssue> issues;
    std::size_t files_checked{0};
};

// TODO: implement schema validation, safe path resolution, stream consistency
// checks and SHA-256 verification. Import must not modify the source package.
class UcpReader {
public:
    UcpValidationReport validate(const std::filesystem::path& session_root) const;
};

} // namespace urban::io
