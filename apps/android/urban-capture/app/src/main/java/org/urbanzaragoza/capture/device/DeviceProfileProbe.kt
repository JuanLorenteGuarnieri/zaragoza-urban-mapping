package org.urbanzaragoza.capture.device

import android.content.Context
import android.graphics.ImageFormat
import android.hardware.Sensor
import android.hardware.SensorManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.util.Range
import android.util.Size
import android.util.SizeF
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

/** Collects advertised Camera2 and Android sensor capabilities without opening a camera stream. */
class DeviceProfileProbe(private val context: Context) {
    fun collect(): JSONObject {
        val profile = JSONObject()
            .put("profile_schema_version", "0.1.0")
            .put("generated_utc", Instant.now().toString())
            .put("device", JSONObject()
                .put("manufacturer", Build.MANUFACTURER)
                .put("brand", Build.BRAND)
                .put("model", Build.MODEL)
                .put("device", Build.DEVICE)
                .put("product", Build.PRODUCT)
                .put("android_release", Build.VERSION.RELEASE)
                .put("android_api", Build.VERSION.SDK_INT)
                .put("build_fingerprint", Build.FINGERPRINT))

        profile.put("cameras", collectCameras())
        profile.put("sensors", collectSensors())
        profile.put("measurement_notes", JSONArray()
            .put("This report lists advertised capabilities; it does not prove sustained frame or sensor rates.")
            .put("Actual Camera2 SENSOR_TIMESTAMP monotonicity and timestamp source must be measured during capture.")
            .put("Rolling-shutter readout behaviour and calibration quality require separate experiments."))
        return profile
    }

    private fun collectCameras(): JSONArray {
        val result = JSONArray()
        val manager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
        for (cameraId in manager.cameraIdList) {
            try {
                val characteristics = manager.getCameraCharacteristics(cameraId)
                val configuration = characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                val camera = JSONObject()
                    .put("camera_id", cameraId)
                    .put("lens_facing", lensFacingName(characteristics.get(CameraCharacteristics.LENS_FACING)))
                    .put("hardware_level", hardwareLevelName(characteristics.get(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL)))
                    .put("sensor_timestamp_source", timestampSourceName(characteristics.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE)))
                    .put("sensor_orientation_deg", characteristics.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: JSONObject.NULL)
                    .put("flash_available", characteristics.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) ?: JSONObject.NULL)
                    .put("focal_lengths_mm", floatArrayJson(characteristics.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)))
                    .put("apertures", floatArrayJson(characteristics.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES)))
                    .put("physical_sensor_size_mm", sizeFJson(characteristics.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE)))
                    .put("active_array", rectJson(characteristics.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)))
                    .put("exposure_time_range_ns", rangeJson(characteristics.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE)))
                    .put("sensitivity_iso_range", rangeJson(characteristics.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)))
                    .put("available_capabilities", intArrayJson(characteristics.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES)))
                    .put("available_fps_ranges", rangesJson(characteristics.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)))
                    .put("outputs", JSONObject())

                if (configuration != null) {
                    val outputs = camera.getJSONObject("outputs")
                    outputs.put("jpeg", sizesJson(configuration.getOutputSizes(ImageFormat.JPEG)))
                    outputs.put("yuv_420_888", sizesJson(configuration.getOutputSizes(android.graphics.ImageFormat.YUV_420_888)))
                    val rawSizes = try {
                        configuration.getOutputSizes(ImageFormat.RAW_SENSOR)
                    } catch (_: Exception) {
                        null
                    }
                    outputs.put("raw_sensor", sizesJson(rawSizes))
                    outputs.put("jpeg_high_resolution", sizesJson(configuration.getHighResolutionOutputSizes(ImageFormat.JPEG)))
                }
                result.put(camera)
            } catch (exception: Exception) {
                result.put(JSONObject()
                    .put("camera_id", cameraId)
                    .put("error", "${exception.javaClass.simpleName}: ${exception.message}"))
            }
        }
        return result
    }

    private fun collectSensors(): JSONArray {
        val result = JSONArray()
        val manager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
        manager.getSensorList(Sensor.TYPE_ALL).forEach { sensor ->
            result.put(JSONObject()
                .put("type", sensorTypeName(sensor.type))
                .put("type_id", sensor.type)
                .put("name", sensor.name)
                .put("vendor", sensor.vendor)
                .put("version", sensor.version)
                .put("min_delay_us", sensor.minDelay)
                .put("max_delay_us", sensor.maxDelay)
                .put("maximum_range", sensor.maximumRange.toDouble())
                .put("resolution", sensor.resolution.toDouble())
                .put("power_ma", sensor.power.toDouble())
                .put("reporting_mode", sensor.reportingModeName()))
        }
        return result
    }

    private fun sensorTypeName(type: Int): String = when (type) {
        Sensor.TYPE_ACCELEROMETER -> "accelerometer"
        Sensor.TYPE_ACCELEROMETER_UNCALIBRATED -> "accelerometer_uncalibrated"
        Sensor.TYPE_GYROSCOPE -> "gyroscope"
        Sensor.TYPE_GYROSCOPE_UNCALIBRATED -> "gyroscope_uncalibrated"
        Sensor.TYPE_MAGNETIC_FIELD -> "magnetometer"
        Sensor.TYPE_MAGNETIC_FIELD_UNCALIBRATED -> "magnetometer_uncalibrated"
        Sensor.TYPE_PRESSURE -> "barometer"
        Sensor.TYPE_ROTATION_VECTOR -> "rotation_vector"
        Sensor.TYPE_GAME_ROTATION_VECTOR -> "game_rotation_vector"
        Sensor.TYPE_GEOMAGNETIC_ROTATION_VECTOR -> "geomagnetic_rotation_vector"
        else -> "sensor_$type"
    }

    private fun Sensor.reportingModeName(): String = when (reportingMode) {
        Sensor.REPORTING_MODE_CONTINUOUS -> "continuous"
        Sensor.REPORTING_MODE_ON_CHANGE -> "on_change"
        Sensor.REPORTING_MODE_ONE_SHOT -> "one_shot"
        Sensor.REPORTING_MODE_SPECIAL_TRIGGER -> "special_trigger"
        else -> "unknown"
    }

    private fun lensFacingName(value: Int?): String = when (value) {
        CameraCharacteristics.LENS_FACING_FRONT -> "front"
        CameraCharacteristics.LENS_FACING_BACK -> "back"
        CameraCharacteristics.LENS_FACING_EXTERNAL -> "external"
        else -> "unknown"
    }

    private fun hardwareLevelName(value: Int?): String = when (value) {
        CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_LEGACY -> "legacy"
        CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_LIMITED -> "limited"
        CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_FULL -> "full"
        CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_3 -> "level_3"
        CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_EXTERNAL -> "external"
        else -> "unknown"
    }

    private fun timestampSourceName(value: Int?): String = when (value) {
        // Keep values aligned with the UCP frame-index enum.
        CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME -> "realtime"
        CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_UNKNOWN -> "unknown"
        else -> "unreported"
    }

    private fun sizesJson(sizes: Array<Size>?): JSONArray {
        val result = JSONArray()
        sizes?.sortedWith(compareBy<Size> { it.width.toLong() * it.height.toLong() })?.forEach { size ->
            result.put(JSONObject().put("width", size.width).put("height", size.height))
        }
        return result
    }

    private fun rangesJson(ranges: Array<Range<Int>>?): JSONArray {
        val result = JSONArray()
        ranges?.forEach { range -> result.put(JSONArray().put(range.lower).put(range.upper)) }
        return result
    }

    private fun rangeJson(range: Range<*>?): JSONArray {
        val result = JSONArray()
        if (range != null) result.put(range.lower.toString()).put(range.upper.toString())
        return result
    }

    private fun floatArrayJson(values: FloatArray?): JSONArray {
        val result = JSONArray()
        values?.forEach { result.put(it.toDouble()) }
        return result
    }

    private fun intArrayJson(values: IntArray?): JSONArray {
        val result = JSONArray()
        values?.forEach { result.put(it) }
        return result
    }

    private fun sizeFJson(size: SizeF?): Any = if (size == null) JSONObject.NULL else
        JSONObject().put("width_mm", size.width.toDouble()).put("height_mm", size.height.toDouble())

    private fun rectJson(rect: android.graphics.Rect?): Any = if (rect == null) JSONObject.NULL else
        JSONObject().put("left", rect.left).put("top", rect.top).put("right", rect.right).put("bottom", rect.bottom)
}
