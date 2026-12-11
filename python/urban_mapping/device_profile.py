"""Audit Android UrbanCapture device-profile JSON without inventing performance figures."""
from __future__ import annotations

from typing import Any


def _valid_sizes(value: Any) -> list[tuple[int, int]]:
    sizes: list[tuple[int, int]] = []
    if not isinstance(value, list):
        return sizes
    for item in value:
        if not isinstance(item, dict):
            continue
        width, height = item.get("width"), item.get("height")
        if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
            sizes.append((width, height))
    return sizes


def audit_device_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Return reproducible capability facts and capture recommendations.

    Advertised camera sizes and sensor minDelay values are never presented as
    measured throughput. Device-specific synchronization is based only on the
    Camera2 SENSOR_INFO_TIMESTAMP_SOURCE report.
    """
    if not isinstance(profile, dict):
        raise ValueError("device profile root must be a JSON object")
    cameras = profile.get("cameras")
    sensors = profile.get("sensors")
    if not isinstance(cameras, list) or not isinstance(sensors, list):
        raise ValueError("device profile must contain cameras and sensors arrays")

    back_cameras = [camera for camera in cameras if isinstance(camera, dict) and camera.get("lens_facing") == "back"]
    if not back_cameras:
        raise ValueError("device profile contains no back-facing Camera2 camera")
    camera = back_cameras[0]
    outputs = camera.get("outputs") if isinstance(camera.get("outputs"), dict) else {}
    regular_jpeg_sizes = _valid_sizes(outputs.get("jpeg"))
    high_resolution_jpeg_sizes = _valid_sizes(outputs.get("jpeg_high_resolution"))
    jpeg_sizes = regular_jpeg_sizes + high_resolution_jpeg_sizes
    yuv_sizes = _valid_sizes(outputs.get("yuv_420_888"))
    if not jpeg_sizes:
        raise ValueError("back camera has no valid advertised JPEG sizes")

    max_jpeg = max(jpeg_sizes, key=lambda size: size[0] * size[1])
    max_jpeg_source = "high_resolution" if max_jpeg in high_resolution_jpeg_sizes else "regular"
    preview_candidates = [size for size in yuv_sizes if size[0] <= 1280 and size[1] <= 960]
    preview_size = max(preview_candidates, key=lambda size: size[0] * size[1]) if preview_candidates else None
    timestamp_source = str(camera.get("sensor_timestamp_source", "unreported")).lower()
    if timestamp_source in {"realtime", "realtime_elapsed_realtime_domain"}:
        camera_clock = {
            "source": "realtime",
            "clock_domain": "android_elapsed_realtime_ns",
            "comparable_to_imu_and_gnss": True,
        }
        timestamp_note = "Camera2 reports REALTIME; verify monotonicity and actual device behaviour during capture."
    else:
        camera_clock = {
            "source": "unknown",
            "clock_domain": f"camera2_unknown:{camera.get('camera_id', 'unknown')}",
            "comparable_to_imu_and_gnss": False,
        }
        timestamp_note = (
            "Camera2 reports UNKNOWN (or unreported). Do not directly compare SENSOR_TIMESTAMP with IMU/GNSS "
            "elapsed-realtime timestamps. The image callback timestamp is only an arrival-time observation, "
            "not the exposure timestamp."
        )

    sensor_by_type: dict[str, list[dict[str, Any]]] = {}
    for sensor in sensors:
        if isinstance(sensor, dict):
            type_name = str(sensor.get("type", "unknown")).lower()
            sensor_name = str(sensor.get("name", "")).lower()
            # Older profile versions represented vendor-specific Android
            # uncalibrated sensor type IDs as sensor_16/sensor_35. Recognize
            # their advertised names without rewriting the original report.
            if type_name.startswith("sensor_"):
                if "uncali_acc" in sensor_name:
                    type_name = "accelerometer_uncalibrated"
                elif "uncali_gyro" in sensor_name:
                    type_name = "gyroscope_uncalibrated"
            sensor_by_type.setdefault(type_name, []).append(sensor)

    def select_sensor(kind: str) -> dict[str, Any] | None:
        candidates = sensor_by_type.get(kind, [])
        return candidates[0] if candidates else None

    def sensor_summary(kind: str) -> dict[str, Any]:
        sensor = select_sensor(kind)
        if sensor is None:
            return {"available": False}
        min_delay = sensor.get("min_delay_us")
        theoretical_rate = (1_000_000.0 / min_delay) if isinstance(min_delay, int) and min_delay > 0 else None
        return {
            "available": True,
            "name": sensor.get("name"),
            "vendor": sensor.get("vendor"),
            "min_delay_us": min_delay,
            "theoretical_rate_hz_from_min_delay": theoretical_rate,
            "rate_is_measured": False,
        }

    accel = sensor_summary("accelerometer")
    gyro = sensor_summary("gyroscope")
    accel_uncal = sensor_summary("accelerometer_uncalibrated")
    gyro_uncal = sensor_summary("gyroscope_uncalibrated")

    issues: list[str] = []
    if camera.get("hardware_level") not in {"full", "level_3"}:
        issues.append("Camera2 hardware level is not FULL/LEVEL_3; validate the stream combination on-device.")
    if camera_clock["source"] == "unknown":
        issues.append(timestamp_note)
    if not accel["available"] and not accel_uncal["available"]:
        issues.append("No accelerometer stream is advertised.")
    if not gyro["available"] and not gyro_uncal["available"]:
        issues.append("No gyroscope stream is advertised.")
    if not outputs.get("raw_sensor"):
        issues.append("RAW_SENSOR output is not advertised; use JPEG/YUV and calibrate the actual imaging pipeline.")
    else:
        issues.append("RAW_SENSOR is advertised, but the current UrbanCapture implementation records JPEG only.")

    device = profile.get("device") if isinstance(profile.get("device"), dict) else {}
    return {
        "audit_schema_version": "1.0.0",
        "device": {
            "manufacturer": device.get("manufacturer"),
            "model": device.get("model"),
            "android_release": device.get("android_release"),
            "android_api": device.get("android_api"),
        },
        "selected_back_camera": {
            "camera_id": camera.get("camera_id"),
            "hardware_level": camera.get("hardware_level"),
            "sensor_orientation_deg": camera.get("sensor_orientation_deg"),
            "active_array": camera.get("active_array"),
            "maximum_advertised_jpeg": {"width": max_jpeg[0], "height": max_jpeg[1]},
            "maximum_advertised_jpeg_source": max_jpeg_source,
            "regular_jpeg_output_count": len(regular_jpeg_sizes),
            "high_resolution_jpeg_output_count": len(high_resolution_jpeg_sizes),
            "preview_recommendation": (
                {"width": preview_size[0], "height": preview_size[1]} if preview_size else None
            ),
            "camera_clock": camera_clock,
        },
        "imu": {
            "accelerometer": accel,
            "gyroscope": gyro,
            "accelerometer_uncalibrated": accel_uncal,
            "gyroscope_uncalibrated": gyro_uncal,
            "preferred_capture_policy": "Register calibrated and uncalibrated accel/gyro when available; preserve native values and timestamps.",
        },
        "recommendations": {
            "capture_format": "JPEG still keyframes; retain raw sensor event streams",
            "initial_jpeg_size": {"width": max_jpeg[0], "height": max_jpeg[1]},
            "jpeg_fallback_required": True,
            "high_resolution_jpeg_supported": bool(high_resolution_jpeg_sizes),
            "preview_size": {"width": preview_size[0], "height": preview_size[1]} if preview_size else None,
            "camera_imu_temporal_fusion_ready": camera_clock["comparable_to_imu_and_gnss"],
            "sustained_rates_verified": False,
            "intrinsics_calibrated": False,
            "camera_imu_extrinsics_calibrated": False,
        },
        "warnings": issues,
        "measurement_note": "This audit reads advertised capabilities only. It does not measure sustained FPS, IMU rate, GPS accuracy, image quality, calibration or thermal throttling.",
    }
