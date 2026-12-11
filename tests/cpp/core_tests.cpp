#include "urban/capture/keyframe_policy.hpp"
#include "urban/core/types.hpp"
#include "urban/geo/transform.hpp"
#include "urban/map/tile_scheme.hpp"

#include <cassert>
#include <cmath>
#include <filesystem>
#include <stdexcept>
#include <limits>
#include <type_traits>

int main() {
    static_assert(std::is_default_constructible<urban::Pose3d>::value,
                  "Pose3d must be default constructible");

    urban::Timestamp timestamp{};
    timestamp.monotonic_ns = 42;
    timestamp.clock_domain = "test-clock";
    assert(timestamp.monotonic_ns == 42);

    // Tile tests: lower-left origin, negative coordinates, exact boundaries,
    // and one finer level (half the level-0 tile width).
    urban::map::TileSchemeIndex grid({"test-grid", 100.0, 500000.0, 4600000.0, 25830});
    const auto inside = grid.tile_for(500099.9, 4599999.9);
    assert(inside.x == 0 && inside.y == -1 && inside.level == 0);
    const auto boundary = grid.tile_for(500100.0, 4600100.0);
    assert(boundary.x == 1 && boundary.y == 1);
    const auto fine = grid.tile_for(500050.0, 4600050.0, 1);
    assert(fine.x == 1 && fine.y == 1);
    assert(std::abs(grid.tile_size_m(1) - 50.0) < 1e-12);

    bool invalid_grid_rejected = false;
    try {
        urban::map::TileSchemeIndex invalid({"bad", 0.0, 0.0, 0.0, 25830});
        (void)invalid;
    } catch (const std::invalid_argument&) {
        invalid_grid_rejected = true;
    }
    assert(invalid_grid_rejected);

    // Keyframe policy tests are sanity checks for the implementation, not a
    // validation of thresholds on real imagery.
    urban::capture::KeyframePolicy policy;
    urban::capture::KeyframeCandidateMetrics good;
    good.baseline_m = 0.8;
    good.median_parallax_px = 14.0;
    good.overlap_ratio = 0.75;
    good.sharpness_score = 0.9;
    good.exposure_score = 0.9;
    good.tracking_confidence = 0.95;
    good.novelty_score = 0.8;
    const auto accepted = policy.evaluate(good);
    assert(accepted.accept);
    assert(accepted.normalized_score > 0.8);

    auto blurry = good;
    blurry.sharpness_score = 0.01;
    const auto rejected_blur = policy.evaluate(blurry);
    assert(!rejected_blur.accept);
    assert(rejected_blur.normalized_score == 0.0);

    auto invalid = good;
    invalid.overlap_ratio = 1.2;
    assert(!policy.evaluate(invalid).accept);

    auto no_viewpoint_change = good;
    no_viewpoint_change.baseline_m = 0.0;
    no_viewpoint_change.median_parallax_px = 0.0;
    assert(!policy.evaluate(no_viewpoint_change).accept);

    bool invalid_policy_rejected = false;
    try {
        urban::capture::KeyframePolicyConfig invalid_config;
        invalid_config.minimum_sharpness_score = 1.5;
        urban::capture::KeyframePolicy invalid_policy(invalid_config);
        (void)invalid_policy;
    } catch (const std::invalid_argument&) {
        invalid_policy_rejected = true;
    }
    assert(invalid_policy_rejected);

    // PROJ integration: traditional GIS axis order, explicit vertical datum
    // policy and no silent identity fallback. The numeric result is a known
    // Zaragoza test coordinate, not a local survey checkpoint.
    if (urban::geo::CoordinateTransformer::available()) {
        urban::geo::TransformDescription description;
        description.source_crs = "EPSG:4326";
        description.target_crs = "EPSG:25830";
        description.vertical_datum_source = "unknown";
        description.vertical_datum_target = "unknown";
        urban::geo::CoordinateTransformer transformer(description);
        const auto projected = transformer.transform({-0.8891, 41.6488, 250.0});
        assert(std::abs(projected.x - 675782.3987) < 0.1);
        assert(std::abs(projected.y - 4612936.5284) < 0.1);
        assert(std::abs(projected.z - 250.0) < 1e-8);

        const auto grid_directory = std::filesystem::temp_directory_path() / "urban_proj_grid_test";
        std::filesystem::create_directories(grid_directory);
        description.grid_resources = grid_directory.string();
        urban::geo::CoordinateTransformer with_local_grid_path(description);
        const auto projected_with_grid_path = with_local_grid_path.transform({-0.8891, 41.6488, 250.0});
        assert(std::abs(projected_with_grid_path.x - projected.x) < 1e-8);
        std::filesystem::remove_all(grid_directory);

        bool missing_grid_path_rejected = false;
        try {
            description.grid_resources = (grid_directory / "missing").string();
            urban::geo::CoordinateTransformer invalid_grid_path(description);
            (void)invalid_grid_path;
        } catch (const std::invalid_argument&) {
            missing_grid_path_rejected = true;
        }
        assert(missing_grid_path_rejected);

        bool non_finite_rejected = false;
        try {
            (void)transformer.transform({0.0, std::numeric_limits<double>::quiet_NaN(), 0.0});
        } catch (const std::invalid_argument&) {
            non_finite_rejected = true;
        }
        assert(non_finite_rejected);
    }

    bool different_vertical_datums_rejected = false;
    try {
        urban::geo::TransformDescription description;
        description.source_crs = "EPSG:4326";
        description.target_crs = "EPSG:25830";
        description.vertical_datum_source = "ellipsoidal";
        description.vertical_datum_target = "orthometric";
        urban::geo::CoordinateTransformer transformer(description);
        (void)transformer;
    } catch (const std::invalid_argument&) {
        different_vertical_datums_rejected = true;
    }
    assert(different_vertical_datums_rejected);

    return 0;
}
