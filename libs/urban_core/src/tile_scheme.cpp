#include "urban/map/tile_scheme.hpp"

#include <cmath>
#include <limits>
#include <stdexcept>
#include <utility>

namespace urban::map {

TileSchemeIndex::TileSchemeIndex(TileScheme scheme) : scheme_(std::move(scheme)) {
    if (scheme_.scheme_id.empty()) {
        throw std::invalid_argument("Tile scheme ID must not be empty");
    }
    if (!std::isfinite(scheme_.tile_size_m) || scheme_.tile_size_m <= 0.0) {
        throw std::invalid_argument("Tile size must be a positive finite value");
    }
    if (!std::isfinite(scheme_.origin_easting_m) || !std::isfinite(scheme_.origin_northing_m)) {
        throw std::invalid_argument("Tile grid origin must be finite");
    }
    if (scheme_.horizontal_epsg <= 0) {
        throw std::invalid_argument("A valid projected horizontal EPSG code is required");
    }
}

double TileSchemeIndex::tile_size_m(const std::uint32_t level) const {
    if (level > 30U) {
        throw std::out_of_range("Tile level must be in [0, 30]");
    }
    return std::ldexp(scheme_.tile_size_m, -static_cast<int>(level));
}

TileId TileSchemeIndex::tile_for(const double easting_m, const double northing_m,
                                 const std::uint32_t level) const {
    if (!std::isfinite(easting_m) || !std::isfinite(northing_m)) {
        throw std::invalid_argument("Tile coordinates must be finite");
    }
    const double size = tile_size_m(level);
    const long double tile_x = std::floor((static_cast<long double>(easting_m) - scheme_.origin_easting_m) / size);
    const long double tile_y = std::floor((static_cast<long double>(northing_m) - scheme_.origin_northing_m) / size);
    const long double min_index = static_cast<long double>(std::numeric_limits<std::int64_t>::min());
    const long double max_index = static_cast<long double>(std::numeric_limits<std::int64_t>::max());
    if (tile_x < min_index || tile_x > max_index || tile_y < min_index || tile_y > max_index) {
        throw std::overflow_error("Computed tile index exceeds int64 range");
    }
    return TileId{scheme_.scheme_id, static_cast<std::int64_t>(tile_x),
                  static_cast<std::int64_t>(tile_y), level};
}

} // namespace urban::map
