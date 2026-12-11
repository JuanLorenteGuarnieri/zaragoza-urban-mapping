#include "urban/geo/transform.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <utility>
#include <vector>

#ifndef URBAN_WITH_PROJ
#define URBAN_WITH_PROJ 0
#endif

#if URBAN_WITH_PROJ
#include <proj.h>
#include <filesystem>
#include <sstream>
#endif

namespace urban::geo {

struct CoordinateTransformer::Impl {
#if URBAN_WITH_PROJ
    PJ_CONTEXT* context{nullptr};
    PJ* operation{nullptr};

    ~Impl() {
        if (operation != nullptr) proj_destroy(operation);
        if (context != nullptr) proj_context_destroy(context);
    }
#endif
};

CoordinateTransformer::CoordinateTransformer(TransformDescription description)
    : impl_(std::make_unique<Impl>()) {
    if (description.vertical_datum_source.empty() || description.vertical_datum_target.empty()) {
        throw std::invalid_argument("Vertical datum labels must be explicit; use 'unknown' when not known");
    }
    if (description.vertical_datum_source != description.vertical_datum_target &&
        description.pipeline.empty()) {
        throw std::invalid_argument(
            "Source and target vertical datums differ; an explicit 3D PROJ pipeline is required");
    }

#if URBAN_WITH_PROJ
    if (description.pipeline.empty() &&
        (description.source_crs.empty() || description.target_crs.empty())) {
        throw std::invalid_argument("source_crs and target_crs are required when no pipeline is supplied");
    }

    impl_->context = proj_context_create();
    if (impl_->context == nullptr) {
        throw std::runtime_error("Could not create PROJ context");
    }
    proj_context_set_enable_network(impl_->context, 0);

    if (!description.grid_resources.empty()) {
        // proj_context_set_search_paths replaces the context's search path
        // list, so preserve PROJ's configured defaults (including proj.db)
        // before adding user-supplied local grid directories.
        std::vector<std::string> paths;
        const PJ_INFO info = proj_info();
        if (info.searchpath != nullptr) {
#if defined(_WIN32)
            constexpr char default_path_separator = ';';
#else
            constexpr char default_path_separator = ':';
#endif
            std::stringstream default_paths(info.searchpath);
            std::string default_path;
            while (std::getline(default_paths, default_path, default_path_separator)) {
                if (!default_path.empty()) paths.push_back(default_path);
            }
        }

        std::stringstream stream(description.grid_resources);
        std::string path;
        while (std::getline(stream, path, ';')) {
            if (path.empty()) continue;
            const std::filesystem::path directory(path);
            if (!std::filesystem::is_directory(directory)) {
                throw std::invalid_argument("PROJ grid resource directory does not exist: " + path);
            }
            const auto absolute_directory = std::filesystem::absolute(directory).lexically_normal().string();
            if (std::find(paths.begin(), paths.end(), absolute_directory) == paths.end()) {
                paths.push_back(absolute_directory);
            }
        }
        if (!paths.empty()) {
            if (paths.size() > static_cast<std::size_t>(std::numeric_limits<int>::max())) {
                throw std::invalid_argument("Too many PROJ resource search paths");
            }
            std::vector<const char*> raw_paths;
            raw_paths.reserve(paths.size());
            for (const auto& item : paths) raw_paths.push_back(item.c_str());
            proj_context_set_search_paths(impl_->context,
                                          static_cast<int>(raw_paths.size()), raw_paths.data());
        }
    }

    if (!description.pipeline.empty()) {
        impl_->operation = proj_create(impl_->context, description.pipeline.c_str());
    } else {
        PJ* raw_operation = proj_create_crs_to_crs(
            impl_->context, description.source_crs.c_str(), description.target_crs.c_str(), nullptr);
        if (raw_operation != nullptr) {
            // Avoid authority-specific axis ordering surprises: the API accepts
            // longitude/latitude and emits easting/northing in GIS order.
            impl_->operation = proj_normalize_for_visualization(impl_->context, raw_operation);
            proj_destroy(raw_operation);
        }
    }

    if (impl_->operation == nullptr) {
        const int error_code = proj_context_errno(impl_->context);
        const char* message = proj_context_errno_string(impl_->context, error_code);
        throw std::invalid_argument(std::string("Could not construct PROJ operation: ") +
                                    (message != nullptr ? message : "unknown PROJ error"));
    }
#else
    (void)description;
    throw std::runtime_error(
        "CoordinateTransformer was built without PROJ support; install PROJ and reconfigure CMake");
#endif
}

CoordinateTransformer::~CoordinateTransformer() = default;
CoordinateTransformer::CoordinateTransformer(CoordinateTransformer&&) noexcept = default;
CoordinateTransformer& CoordinateTransformer::operator=(CoordinateTransformer&&) noexcept = default;

bool CoordinateTransformer::available() noexcept {
#if URBAN_WITH_PROJ
    return true;
#else
    return false;
#endif
}

Vec3d CoordinateTransformer::transform(const Vec3d& source_coordinate) const {
    if (!std::isfinite(source_coordinate.x) || !std::isfinite(source_coordinate.y) ||
        !std::isfinite(source_coordinate.z)) {
        throw std::invalid_argument("Input coordinate must contain finite x, y and z values");
    }
#if URBAN_WITH_PROJ
    if (!impl_ || impl_->context == nullptr || impl_->operation == nullptr) {
        throw std::runtime_error("CoordinateTransformer has no valid PROJ operation");
    }
    proj_errno_reset(impl_->operation);
    const PJ_COORD input = proj_coord(source_coordinate.x, source_coordinate.y,
                                      source_coordinate.z, 0.0);
    const PJ_COORD output = proj_trans(impl_->operation, PJ_FWD, input);
    const int error_code = proj_errno(impl_->operation);
    if (error_code != 0 || !std::isfinite(output.xyz.x) ||
        !std::isfinite(output.xyz.y) || !std::isfinite(output.xyz.z)) {
        const char* message = proj_context_errno_string(impl_->context, error_code);
        throw std::runtime_error(std::string("PROJ coordinate transformation failed: ") +
                                 (message != nullptr ? message : "non-finite output"));
    }
    return {output.xyz.x, output.xyz.y, output.xyz.z};
#else
    (void)source_coordinate;
    throw std::runtime_error("CoordinateTransformer is unavailable because PROJ was not compiled in");
#endif
}

} // namespace urban::geo
