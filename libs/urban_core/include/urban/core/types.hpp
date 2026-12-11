#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace urban {

using Nanoseconds = std::int64_t;
using Metres = double;
using Degrees = double;

struct Uuid {
    std::string value; // TODO: replace or validate with a UUID type.
};

struct Timestamp {
    Nanoseconds monotonic_ns{};
    std::optional<Nanoseconds> utc_unix_ns;
    std::string clock_domain;
    std::optional<Nanoseconds> uncertainty_ns;
};

struct Vec3d {
    double x{};
    double y{};
    double z{};
};

// Quaternion component order is xyzw. Coordinate-frame convention must be
// supplied by the containing pose/calibration metadata.
struct Quaterniond {
    double x{};
    double y{};
    double z{};
    double w{1.0};
};

// Convention: T_parent_from_child maps coordinates from child into parent.
struct Pose3d {
    std::string parent_frame;
    std::string child_frame;
    Vec3d translation_m;
    Quaterniond rotation_xyzw;
};

struct Covariance6d {
    std::array<double, 36> row_major{};
};

struct CoordinateReference {
    std::optional<int> horizontal_epsg;
    std::string vertical_datum{"unknown"};
    std::string units{"metre"};
};

struct CameraIntrinsics {
    std::string camera_id;
    int image_width{};
    int image_height{};
    double fx_px{};
    double fy_px{};
    double cx_px{};
    double cy_px{};
    std::string distortion_model{"unknown"};
    std::vector<double> distortion_coefficients;
    std::string calibration_id;
};

struct ImuSample {
    Timestamp timestamp;
    Vec3d value; // Units and sensor type are declared by stream metadata.
    std::string sensor_id;
    int accuracy_status{};
};

struct GnssFix {
    Timestamp timestamp;
    double latitude_deg{};
    double longitude_deg{};
    std::optional<double> altitude_m;
    std::optional<double> horizontal_accuracy_m;
    std::optional<double> vertical_accuracy_m;
    std::string altitude_reference{"unknown"};
    std::string provider;
};

struct FrameRecord {
    std::string frame_id;
    std::string relative_path;
    Timestamp timestamp;
    int width{};
    int height{};
    std::string kind;
    std::string sha256;
    std::optional<double> exposure_time_ms;
    std::optional<int> iso;
};

struct TileId {
    std::string scheme_id;
    std::int64_t x{};
    std::int64_t y{};
    std::uint32_t level{};
};

} // namespace urban
