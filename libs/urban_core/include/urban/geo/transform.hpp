#pragma once

#include "urban/core/types.hpp"

#include <memory>
#include <string>

namespace urban::geo {

struct TransformDescription {
    // PROJ CRS definitions such as EPSG:4326 and EPSG:25830. Coordinates use
    // traditional GIS order (longitude/latitude or easting/northing) when a
    // CRS-to-CRS operation is constructed.
    std::string source_crs;
    std::string target_crs;

    // Optional explicit PROJ pipeline. A supplied pipeline is used verbatim;
    // its axis order and units are the caller's responsibility.
    std::string pipeline;

    // Optional semicolon-separated local directories containing PROJ grids.
    std::string grid_resources;

    // Vertical labels are provenance declarations, not CRS definitions. If
    // they differ, an explicit 3D operation/pipeline is required. If equal,
    // PROJ's operation is not claimed to alter the vertical datum.
    std::string vertical_datum_source;
    std::string vertical_datum_target;
};

/**
 * Strict coordinate transformer backed by PROJ when available at build time.
 * No silent identity fallback is permitted. If PROJ is unavailable the
 * constructor throws and `available()` returns false.
 */
class CoordinateTransformer {
public:
    explicit CoordinateTransformer(TransformDescription description);
    ~CoordinateTransformer();

    CoordinateTransformer(CoordinateTransformer&&) noexcept;
    CoordinateTransformer& operator=(CoordinateTransformer&&) noexcept;
    CoordinateTransformer(const CoordinateTransformer&) = delete;
    CoordinateTransformer& operator=(const CoordinateTransformer&) = delete;

    Vec3d transform(const Vec3d& source_coordinate) const;
    static bool available() noexcept;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

} // namespace urban::geo
