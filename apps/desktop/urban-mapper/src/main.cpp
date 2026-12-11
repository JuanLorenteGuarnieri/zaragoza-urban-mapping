#include "urban/capture/keyframe_policy.hpp"
#include "urban/geo/transform.hpp"
#include "urban/map/tile_scheme.hpp"

#include <cmath>
#include <stdexcept>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <limits>
#include <string>

namespace {

void print_usage() {
    std::cerr
        << "UrbanMapper C++ core tools v0.3.0\n"
        << "Usage:\n"
        << "  urban_mapper_cpp version\n"
        << "  urban_mapper_cpp tile-id <epsg> <origin_e> <origin_n> <tile_size_m> <easting> <northing> [level]\n"
        << "  urban_mapper_cpp keyframe-score <baseline_m> <parallax_px> <overlap> <sharpness> <exposure> <tracking> <novelty>\n"
        << "  urban_mapper_cpp coord-transform <source_crs> <target_crs> <vertical_datum> <x> <y> <z>\n"
        << "\nFor UCP session creation/validation, use: python scripts/urban_mapper.py --help\n";
}

double parse_double(const char* text, const char* name) {
    char* end = nullptr;
    const double value = std::strtod(text, &end);
    if (end == text || *end != '\0' || !std::isfinite(value)) {
        throw std::invalid_argument(std::string("Invalid ") + name + ": " + text);
    }
    return value;
}

long parse_long(const char* text, const char* name) {
    char* end = nullptr;
    const long value = std::strtol(text, &end, 10);
    if (end == text || *end != '\0') {
        throw std::invalid_argument(std::string("Invalid ") + name + ": " + text);
    }
    return value;
}

} // namespace

int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "version") {
            std::cout << "0.3.0\n";
            return 0;
        }
        if (argc == 8 && std::string(argv[1]) == "coord-transform") {
            urban::geo::TransformDescription description;
            description.source_crs = argv[2];
            description.target_crs = argv[3];
            description.vertical_datum_source = argv[4];
            description.vertical_datum_target = argv[4];
            urban::geo::CoordinateTransformer transformer(description);
            const urban::Vec3d source{
                parse_double(argv[5], "source x"),
                parse_double(argv[6], "source y"),
                parse_double(argv[7], "source z")};
            const auto target = transformer.transform(source);
            std::cout << std::setprecision(12)
                      << "{\"x\":" << target.x
                      << ",\"y\":" << target.y
                      << ",\"z\":" << target.z << "}\n";
            return 0;
        }
        if ((argc == 8 || argc == 9) && std::string(argv[1]) == "tile-id") {
            const long epsg = parse_long(argv[2], "EPSG code");
            if (epsg <= 0 || epsg > std::numeric_limits<int>::max()) {
                throw std::invalid_argument("EPSG code must be a positive int");
            }
            const double origin_e = parse_double(argv[3], "origin easting");
            const double origin_n = parse_double(argv[4], "origin northing");
            const double tile_size = parse_double(argv[5], "tile size");
            const double easting = parse_double(argv[6], "easting");
            const double northing = parse_double(argv[7], "northing");
            const auto level = argc == 9 ? parse_long(argv[8], "level") : 0L;
            if (level < 0 || level > 30) throw std::invalid_argument("level must be in [0, 30]");
            urban::map::TileSchemeIndex grid({"cli-grid", tile_size, origin_e, origin_n, static_cast<int>(epsg)});
            const auto tile = grid.tile_for(easting, northing, static_cast<std::uint32_t>(level));
            std::cout << "{\"scheme_id\":\"" << tile.scheme_id << "\",\"epsg\":" << epsg
                      << ",\"level\":" << tile.level << ",\"x\":" << tile.x
                      << ",\"y\":" << tile.y << ",\"tile_size_m\":"
                      << std::setprecision(12) << grid.tile_size_m(tile.level) << "}\n";
            return 0;
        }
        if (argc == 9 && std::string(argv[1]) == "keyframe-score") {
            urban::capture::KeyframeCandidateMetrics metrics;
            metrics.baseline_m = parse_double(argv[2], "baseline");
            metrics.median_parallax_px = parse_double(argv[3], "parallax");
            metrics.overlap_ratio = parse_double(argv[4], "overlap");
            metrics.sharpness_score = parse_double(argv[5], "sharpness");
            metrics.exposure_score = parse_double(argv[6], "exposure");
            metrics.tracking_confidence = parse_double(argv[7], "tracking confidence");
            metrics.novelty_score = parse_double(argv[8], "novelty");
            const auto decision = urban::capture::KeyframePolicy{}.evaluate(metrics);
            std::cout << std::boolalpha << "{\"accept\":" << decision.accept
                      << ",\"score\":" << std::setprecision(6) << decision.normalized_score
                      << ",\"reasons\":[";
            for (std::size_t i = 0; i < decision.reasons.size(); ++i) {
                if (i) std::cout << ',';
                std::cout << '"' << decision.reasons[i] << '"';
            }
            std::cout << "]}\n";
            return 0;
        }
        print_usage();
        return 2;
    } catch (const std::exception& exception) {
        std::cerr << "error: " << exception.what() << '\n';
        return 2;
    }
}
