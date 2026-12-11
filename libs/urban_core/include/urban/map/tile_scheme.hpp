#pragma once

#include "urban/core/types.hpp"

namespace urban::map {

struct TileScheme {
    std::string scheme_id;
    double tile_size_m{};          // Tile width/height at level 0.
    double origin_easting_m{};     // Lower-left grid origin in the declared CRS.
    double origin_northing_m{};
    int horizontal_epsg{};
};

// Level 0 is the coarsest grid. Every increment halves the tile size.
// Coordinates on a boundary belong to the tile on the positive side; floor()
// gives deterministic behaviour for negative coordinates as well.
class TileSchemeIndex {
public:
    explicit TileSchemeIndex(TileScheme scheme);
    TileId tile_for(double easting_m, double northing_m, std::uint32_t level = 0) const;
    double tile_size_m(std::uint32_t level = 0) const;
    const TileScheme& scheme() const noexcept { return scheme_; }

private:
    TileScheme scheme_;
};

} // namespace urban::map
