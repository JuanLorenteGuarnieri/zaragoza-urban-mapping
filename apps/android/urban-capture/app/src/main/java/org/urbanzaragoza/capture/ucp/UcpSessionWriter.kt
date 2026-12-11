package org.urbanzaragoza.capture.ucp

import android.os.Build
import android.os.SystemClock
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.time.Instant
import java.time.format.DateTimeFormatter
import java.util.UUID

/**
 * Append-oriented writer for UCP 0.2.0.
 *
 * Camera2 timestamps are stored as camera sensor timestamps, never blindly
 * relabelled as elapsed-realtime timestamps. IMU and Android Location samples
 * retain their native elapsed-realtime nanoseconds. Raw sensor axes/units are
 * preserved; uncalibrated sensor bias estimates are written in separate CSV
 * columns. All paths are relative to the session root.
 */
class UcpSessionWriter(private val sessionDirectory: File) {
    companion object {
        const val UCP_VERSION = "0.2.0"
        const val ELAPSED_REALTIME_DOMAIN = "android_elapsed_realtime_ns"
        const val IMU_CLOCK_DOMAIN = "android_sensor_event_elapsed_realtime_ns"
        private const val APP_VERSION = "0.8.0"
        private const val STREAM_FLUSH_EVERY = 64
    }

    private lateinit var manifest: JSONObject
    private val frames = JSONArray()
    private var started = false
    private var closed = false
    private var startElapsedRealtimeNs = 0L
    private val cameraTimestampsNs = mutableSetOf<Long>()
    private var lastGnssElapsedRealtimeNs = -1L
    private var imuCount = 0L
    private var gnssCount = 0L
    private var imuBufferedCount = 0
    private var gnssBufferedCount = 0
    private var imuOutput: FileOutputStream? = null
    private var gnssOutput: FileOutputStream? = null
    private var cameraClockDomain: String? = null

    @Synchronized
    fun begin(deviceProfile: JSONObject? = null) {
        check(!started) { "UCP writer has already been started" }
        require(!sessionDirectory.exists()) { "Session directory already exists: ${sessionDirectory.absolutePath}" }
        require(sessionDirectory.mkdirs()) { "Could not create session directory" }

        listOf(
            "calibration", "frames/tracking", "frames/keyframes", "sensors",
            "tracking", "metadata", "references"
        ).forEach { relative ->
            val directory = File(sessionDirectory, relative)
            require(directory.mkdirs() || directory.isDirectory) { "Could not create $relative" }
        }

        startElapsedRealtimeNs = SystemClock.elapsedRealtimeNanos()
        val sessionId = UUID.randomUUID().toString()
        val profileBytes = deviceProfile?.toString(2)?.plus("\n")?.toByteArray(Charsets.UTF_8)
        if (profileBytes != null) writeBytesAtomic(File(sessionDirectory, "calibration/device_info.json"), profileBytes)

        manifest = JSONObject()
            .put("schema_version", UCP_VERSION)
            .put("ucp_version", UCP_VERSION)
            .put("session", JSONObject()
                .put("session_id", sessionId)
                .put("status", "recording")
                .put("created_utc", utcNow())
                .put("closed_utc", JSONObject.NULL)
                .put("start_monotonic_ns", startElapsedRealtimeNs)
                .put("end_monotonic_ns", JSONObject.NULL)
                .put("notes", "UCP 0.2.0 Android capture. Camera2 and elapsed-realtime sensor clocks are explicitly separated."))
            .put("device", JSONObject()
                .put("manufacturer", Build.MANUFACTURER ?: "unknown")
                .put("model", Build.MODEL ?: "unknown")
                .put("android_api", Build.VERSION.SDK_INT)
                .put("app_version", APP_VERSION)
                .put("build_fingerprint", Build.FINGERPRINT ?: JSONObject.NULL)
                .put("device_profile_id", profileBytes?.let { sha256(it) } ?: JSONObject.NULL))
            .put("time_model", JSONObject()
                .put("primary_clock_domain", ELAPSED_REALTIME_DOMAIN)
                .put("utc_mapping_available", false)
                .put("mapping_method", JSONObject.NULL)
                .put("estimated_offset_ns", JSONObject.NULL)
                .put("estimated_drift_ppm", JSONObject.NULL)
                .put("uncertainty_ns", JSONObject.NULL)
                .put("camera_clock_policy", "Camera2 SENSOR_TIMESTAMP is comparable to elapsed realtime only when CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE is REALTIME.")
                .put("imu_clock_domain", IMU_CLOCK_DOMAIN)
                .put("gnss_clock_domain", ELAPSED_REALTIME_DOMAIN))
            .put("coordinate_reference", JSONObject()
                .put("gnss_source_crs", "EPSG:4326")
                .put("project_horizontal_epsg", 25830)
                .put("height_reference", "WGS84_ELLIPSOID when Android Location has altitude; otherwise unknown")
                .put("vertical_transform_applied", false)
                .put("vertical_transform_id", JSONObject.NULL))
            .put("streams", JSONObject()
                .put("frames", unavailableStream("No camera frames recorded"))
                .put("imu", unavailableStream("No IMU samples recorded"))
                .put("gnss", unavailableStream("No GNSS fixes recorded"))
                .put("provisional_tracking", unavailableStream("Tracking is not configured for this camera session")))
            .put("calibration", JSONObject()
                .put("device_info", if (profileBytes != null) "calibration/device_info.json" else JSONObject.NULL)
                .put("camera_intrinsics", JSONObject.NULL)
                .put("camera_imu_extrinsics", JSONObject.NULL)
                .put("imu_calibration", JSONObject.NULL))
            .put("reference_map", JSONObject.NULL)
            .put("integrity", JSONObject()
                .put("algorithm", "SHA-256")
                .put("checksum_file", "checksums.sha256")
                .put("verified", JSONObject.NULL))

        writeJsonAtomic(File(sessionDirectory, "metadata/frame_index.json"),
            JSONObject().put("schema_version", UCP_VERSION).put("frames", frames))
        val sensors = JSONObject()
            .put("accelerometer", sensorStatus(false, "not started"))
            .put("accelerometer_uncalibrated", sensorStatus(false, "not started"))
            .put("gyroscope", sensorStatus(false, "not started"))
            .put("gyroscope_uncalibrated", sensorStatus(false, "not started"))
            .put("gnss", sensorStatus(false, "not started"))
            .put("camera", sensorStatus(false, "not started"))
        writeJsonAtomic(File(sessionDirectory, "sensors/sensor_status.json"),
            JSONObject().put("schema_version", UCP_VERSION).put("sensors", sensors))
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
        writeTextAtomic(File(sessionDirectory, "checksums.sha256"),
            "# SHA-256 for all regular UCP files except this file.\n")
        started = true
    }

    /** Store a JPEG with the native Camera2 sensor timestamp and its clock semantics. */
    @Synchronized
    fun appendFrame(
        relativePath: String,
        cameraTimestampNs: Long,
        imageCallbackElapsedRealtimeNs: Long,
        bytes: ByteArray,
        width: Int,
        height: Int,
        kind: String,
        cameraId: String,
        cameraTimestampSource: String,
        sensorOrientationDegrees: Int,
        jpegOrientationDegrees: Int,
        captureResultAvailable: Boolean,
        exposureTimeNs: Long? = null,
        iso: Int? = null,
        focusDistanceDiopters: Float? = null,
        focalLengthMm: Float? = null,
        autofocusMode: Int? = null,
        autofocusState: Int? = null,
        autoExposureState: Int? = null,
        cropRegion: IntArray? = null
    ) {
        ensureWritable()
        require(cameraTimestampNs > 0L) { "Camera sensor timestamp must be positive" }
        require(cameraTimestampNs !in cameraTimestampsNs) {
            "Duplicate Camera2 SENSOR_TIMESTAMP across captured outputs: $cameraTimestampNs"
        }
        require(imageCallbackElapsedRealtimeNs >= 0L) { "Image callback elapsed-realtime timestamp must be non-negative" }
        require(width > 0 && height > 0) { "Frame dimensions must be positive" }
        require(kind in setOf("tracking", "keyframe", "tracking_and_keyframe")) { "Invalid frame kind" }
        require(cameraId.isNotBlank()) { "Camera ID must be provided" }
        require(cameraTimestampSource in setOf("unknown", "realtime")) { "Invalid Camera2 timestamp source" }
        require(bytes.isNotEmpty()) { "Image payload must not be empty" }
        if (cameraClockDomain != null) {
            val candidateDomain = cameraClockDomainFor(cameraId, cameraTimestampSource)
            require(cameraClockDomain == candidateDomain) { "Camera clock domain changed within the session" }
        }
        cameraClockDomain = cameraClockDomainFor(cameraId, cameraTimestampSource)

        val safePath = validateFramePath(relativePath, kind)
        val target = File(sessionDirectory, safePath)
        require(!target.exists()) { "Frame already exists: $relativePath" }
        writeBytesAtomic(target, bytes)

        val record = JSONObject()
            .put("frame_id", "frame_${frames.length().plus(1).toString().padStart(6, '0')}")
            .put("relative_path", safePath)
            .put("camera_timestamp_ns", cameraTimestampNs)
            .put("camera_timestamp_source", cameraTimestampSource)
            .put("clock_domain", cameraClockDomain)
            .put("elapsed_realtime_comparable", cameraTimestampSource == "realtime")
            .put("image_callback_elapsed_realtime_ns", imageCallbackElapsedRealtimeNs)
            .put("timestamp_utc", JSONObject.NULL)
            .put("width", width)
            .put("height", height)
            .put("kind", kind)
            .put("camera_id", cameraId)
            .put("sensor_orientation_degrees", sensorOrientationDegrees)
            .put("jpeg_orientation_degrees", jpegOrientationDegrees)
            .put("capture_result_available", captureResultAvailable)
            .put("exposure_time_ns", exposureTimeNs ?: JSONObject.NULL)
            .put("iso", iso ?: JSONObject.NULL)
            .put("focus_distance_diopters", focusDistanceDiopters?.toDouble() ?: JSONObject.NULL)
            .put("focal_length_mm", focalLengthMm?.toDouble() ?: JSONObject.NULL)
            .put("autofocus_mode", autofocusMode ?: JSONObject.NULL)
            .put("autofocus_state", autofocusState ?: JSONObject.NULL)
            .put("auto_exposure_state", autoExposureState ?: JSONObject.NULL)
            .put("crop_region", cropRegion?.let { values ->
                require(values.size == 4 && values[2] > values[0] && values[3] > values[1]) { "Invalid Camera2 crop region" }
                JSONObject().put("left", values[0]).put("top", values[1]).put("right", values[2]).put("bottom", values[3])
            } ?: JSONObject.NULL)
            .put("sha256", sha256(target))

        frames.put(record)
        cameraTimestampsNs.add(cameraTimestampNs)
        try {
            writeJsonAtomic(File(sessionDirectory, "metadata/frame_index.json"),
                JSONObject().put("schema_version", UCP_VERSION).put("frames", frames))
        } catch (failure: Exception) {
            frames.remove(frames.length() - 1)
            cameraTimestampsNs.remove(cameraTimestampNs)
            target.delete()
            throw failure
        }
        updateStream("frames", "metadata/frame_index.json", frames.length().toLong(), "json-frame-index-v0.2.0")
    }

    /** Append an unmodified Android SensorEvent; bias fields are used only for uncalibrated sensors. */
    @Synchronized
    fun appendImuSample(
        sensorType: String,
        sensorId: String,
        timestampNs: Long,
        accuracy: Int,
        x: Float,
        y: Float,
        z: Float,
        unit: String,
        biasX: Float? = null,
        biasY: Float? = null,
        biasZ: Float? = null
    ) {
        ensureWritable()
        require(timestampNs >= 0L) { "IMU timestamp must be non-negative" }
        require(sensorType in setOf("accelerometer", "gyroscope", "accelerometer_uncalibrated", "gyroscope_uncalibrated")) {
            "Unsupported IMU sensor type"
        }
        require(listOf(x, y, z, biasX, biasY, biasZ).filterNotNull().all { it.isFinite() }) {
            "IMU samples must be finite"
        }
        val file = File(sessionDirectory, "sensors/imu.csv")
        if (imuOutput == null) {
            imuOutput = FileOutputStream(file, true)
            if (file.length() == 0L) {
                imuOutput!!.write(("timestamp_ns,sensor_type,sensor_id,clock_domain,accuracy,x,y,z,bias_x,bias_y,bias_z,unit\n").toByteArray(Charsets.UTF_8))
            }
        }
        val fields = listOf(
            timestampNs.toString(), sensorType, sensorId, IMU_CLOCK_DOMAIN, accuracy.toString(),
            x.toString(), y.toString(), z.toString(), biasX?.toString().orEmpty(),
            biasY?.toString().orEmpty(), biasZ?.toString().orEmpty(), unit
        )
        imuOutput!!.write((fields.joinToString(",") { csvField(it) } + "\n").toByteArray(Charsets.UTF_8))
        imuCount += 1
        imuBufferedCount += 1
        if (imuCount == 1L || imuBufferedCount >= STREAM_FLUSH_EVERY) {
            flushImuStream()
            persistImuStreamMetadata()
        }
    }

    /** Append a GNSS fix without converting its coordinates or height datum. */
    @Synchronized
    fun appendGnssFix(
        elapsedRealtimeNs: Long,
        elapsedRealtimeUncertaintyNs: Double?,
        utcTimeMs: Long,
        provider: String,
        latitudeDegrees: Double,
        longitudeDegrees: Double,
        altitudeMeters: Double?,
        horizontalAccuracyMeters: Float?,
        verticalAccuracyMeters: Float?,
        speedMetersPerSecond: Float?,
        speedAccuracyMetersPerSecond: Float?,
        bearingDegrees: Float?,
        bearingAccuracyDegrees: Float?,
        isMock: Boolean
    ) {
        ensureWritable()
        require(elapsedRealtimeNs > lastGnssElapsedRealtimeNs) { "GNSS elapsed-realtime timestamps must strictly increase" }
        require(elapsedRealtimeUncertaintyNs == null || elapsedRealtimeUncertaintyNs.isFinite() && elapsedRealtimeUncertaintyNs >= 0.0) {
            "Invalid GNSS elapsed-realtime uncertainty"
        }
        require(utcTimeMs >= 0L && provider.isNotBlank()) { "GNSS UTC time and provider must be present" }
        require(latitudeDegrees.isFinite() && latitudeDegrees in -90.0..90.0) { "Invalid GNSS latitude" }
        require(longitudeDegrees.isFinite() && longitudeDegrees in -180.0..180.0) { "Invalid GNSS longitude" }
        require(altitudeMeters == null || altitudeMeters.isFinite()) { "Invalid GNSS altitude" }
        require(listOf(horizontalAccuracyMeters, verticalAccuracyMeters, speedMetersPerSecond,
            speedAccuracyMetersPerSecond, bearingDegrees, bearingAccuracyDegrees)
            .filterNotNull().all { it.isFinite() && it >= 0f }) {
            "GNSS accuracy/speed/bearing values must be finite and non-negative"
        }
        require(bearingDegrees == null || bearingDegrees <= 360f) { "GNSS bearing must be within [0, 360] degrees" }
        val file = File(sessionDirectory, "sensors/gnss.csv")
        if (gnssOutput == null) {
            gnssOutput = FileOutputStream(file, true)
            if (file.length() == 0L) {
                gnssOutput!!.write(("elapsed_realtime_ns,clock_domain,elapsed_realtime_uncertainty_ns,utc_time_ms,provider,latitude_deg,longitude_deg,altitude_m,altitude_reference,horizontal_accuracy_m,vertical_accuracy_m,speed_mps,speed_accuracy_mps,bearing_deg,bearing_accuracy_deg,is_mock\n").toByteArray(Charsets.UTF_8))
            }
        }
        val fields = listOf(
            elapsedRealtimeNs.toString(), ELAPSED_REALTIME_DOMAIN, elapsedRealtimeUncertaintyNs?.toString().orEmpty(),
            utcTimeMs.toString(), provider, latitudeDegrees.toString(), longitudeDegrees.toString(), altitudeMeters?.toString().orEmpty(),
            if (altitudeMeters != null) "WGS84_ELLIPSOID" else "unknown",
            horizontalAccuracyMeters?.toString().orEmpty(), verticalAccuracyMeters?.toString().orEmpty(),
            speedMetersPerSecond?.toString().orEmpty(), speedAccuracyMetersPerSecond?.toString().orEmpty(),
            bearingDegrees?.toString().orEmpty(), bearingAccuracyDegrees?.toString().orEmpty(), isMock.toString()
        )
        gnssOutput!!.write((fields.joinToString(",") { csvField(it) } + "\n").toByteArray(Charsets.UTF_8))
        lastGnssElapsedRealtimeNs = elapsedRealtimeNs
        gnssCount += 1
        gnssBufferedCount += 1
        if (gnssCount == 1L || gnssBufferedCount >= STREAM_FLUSH_EVERY) {
            flushGnssStream()
            persistGnssStreamMetadata()
        }
    }

    /** Persist provisional low-resolution tracking status separately from still keyframes. */
    @Synchronized
    fun updateProvisionalTrackingStatus(
        configured: Boolean,
        reason: String?,
        width: Int? = null,
        height: Int? = null,
        requestedFps: Int? = null,
        droppedFrames: Long? = null,
        throttledFrames: Long? = null
    ) {
        ensureWritable()
        val trackingCount = (0 until frames.length()).count { index ->
            frames.getJSONObject(index).optString("kind") in setOf("tracking", "tracking_and_keyframe")
        }.toLong()
        val statusFile = File(sessionDirectory, "tracking/tracking_status.json")
        val previous = if (statusFile.isFile) runCatching { JSONObject(statusFile.readText()) }.getOrNull()
            ?: JSONObject() else JSONObject()
        fun previousInt(key: String): Int? = previous.opt(key).let { it as? Number }?.toInt()
        fun previousLong(key: String): Long? = previous.opt(key).let { it as? Number }?.toLong()
        val previousReason = previous.opt("reason")?.takeIf { it !== JSONObject.NULL }?.toString()
        val effectiveReason = reason ?: previousReason?.takeIf { it.isNotBlank() }
        val effectiveWidth = width ?: previousInt("width")
        val effectiveHeight = height ?: previousInt("height")
        val effectiveFps = requestedFps ?: previousInt("requested_fps")
        val effectiveDropped = droppedFrames ?: previousLong("dropped_frame_count")
        val effectiveThrottled = throttledFrames ?: previousLong("throttled_frame_count")
        val effectiveConfigured = configured || previous.optBoolean("configured", false)
        val payload = JSONObject()
            .put("schema_version", UCP_VERSION)
            .put("configured", effectiveConfigured)
            .put("status", when {
                !effectiveConfigured -> "unavailable"
                trackingCount > 0 -> "available"
                else -> "configured_no_samples"
            })
            .put("reason", effectiveReason ?: JSONObject.NULL)
            .put("width", effectiveWidth ?: JSONObject.NULL)
            .put("height", effectiveHeight ?: JSONObject.NULL)
            .put("requested_fps", effectiveFps ?: JSONObject.NULL)
            .put("recorded_frame_count", trackingCount)
            .put("dropped_frame_count", effectiveDropped ?: JSONObject.NULL)
            .put("throttled_frame_count", effectiveThrottled ?: JSONObject.NULL)
        writeJsonAtomic(statusFile, payload)
        manifest.getJSONObject("streams").put("provisional_tracking", JSONObject()
            .put("available", trackingCount > 0)
            .put("path", if (trackingCount > 0) "metadata/frame_index.json" else JSONObject.NULL)
            .put("record_count", trackingCount)
            .put("unavailable_reason", if (trackingCount > 0) JSONObject.NULL else (effectiveReason ?: "Tracking stream has not committed samples"))
            .put("format", if (trackingCount > 0) "json-provisional-tracking-frame-index-v0.2.0" else JSONObject.NULL))
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
    }

    @Synchronized
    fun updateSensorStatus(
        sensorKey: String,
        available: Boolean,
        reason: String?,
        name: String? = null,
        vendor: String? = null,
        version: Int? = null,
        minDelayUs: Int? = null,
        requestedSamplingPeriodUs: Int? = null,
        measuredRateHz: Double? = null,
        sampleCount: Long? = null,
        firstTimestampNs: Long? = null,
        lastTimestampNs: Long? = null,
        meanIntervalNs: Double? = null,
        minIntervalNs: Long? = null,
        maxIntervalNs: Long? = null,
        largeGapCount: Long? = null,
        outOfOrderCount: Long? = null,
        timestampSource: String? = null
    ) {
        ensureWritable()
        require(sensorKey in setOf(
            "accelerometer", "accelerometer_uncalibrated", "gyroscope", "gyroscope_uncalibrated", "gnss", "camera"
        ))
        val statusFile = File(sessionDirectory, "sensors/sensor_status.json")
        val status = if (statusFile.exists()) JSONObject(statusFile.readText()) else JSONObject()
            .put("schema_version", UCP_VERSION).put("sensors", JSONObject())
        val sensor = sensorStatus(available, reason)
            .put("name", name ?: JSONObject.NULL)
            .put("vendor", vendor ?: JSONObject.NULL)
            .put("version", version ?: JSONObject.NULL)
            .put("min_delay_us", minDelayUs ?: JSONObject.NULL)
            .put("requested_sampling_period_us", requestedSamplingPeriodUs ?: JSONObject.NULL)
            .put("measured_rate_hz", measuredRateHz ?: JSONObject.NULL)
            .put("sample_count", sampleCount ?: JSONObject.NULL)
            .put("first_timestamp_ns", firstTimestampNs ?: JSONObject.NULL)
            .put("last_timestamp_ns", lastTimestampNs ?: JSONObject.NULL)
            .put("mean_interval_ns", meanIntervalNs ?: JSONObject.NULL)
            .put("min_interval_ns", minIntervalNs ?: JSONObject.NULL)
            .put("max_interval_ns", maxIntervalNs ?: JSONObject.NULL)
            .put("large_gap_count", largeGapCount ?: JSONObject.NULL)
            .put("out_of_order_count", outOfOrderCount ?: JSONObject.NULL)
            .put("timestamp_source", timestampSource ?: JSONObject.NULL)
        status.getJSONObject("sensors").put(sensorKey, sensor)
        writeJsonAtomic(statusFile, status)
    }

    @Synchronized
    fun flushImuStream() {
        imuOutput?.flush()
        imuOutput?.fd?.sync()
        imuBufferedCount = 0
    }

    @Synchronized
    fun flushGnssStream() {
        gnssOutput?.flush()
        gnssOutput?.fd?.sync()
        gnssBufferedCount = 0
    }

    private fun persistImuStreamMetadata() = updateStream(
        "imu", "sensors/imu.csv", imuCount, "csv-imu-raw-v0.2.0"
    )

    private fun persistGnssStreamMetadata() = updateStream(
        "gnss", "sensors/gnss.csv", gnssCount, "csv-gnss-raw-v0.2.0"
    )

    private fun updateStream(name: String, path: String, count: Long, format: String) {
        ensureWritable()
        manifest.getJSONObject("streams").put(name, JSONObject()
            .put("available", count > 0)
            .put("path", if (count > 0) path else JSONObject.NULL)
            .put("record_count", count)
            .put("unavailable_reason", if (count > 0) JSONObject.NULL else "No records recorded")
            .put("format", if (count > 0) format else JSONObject.NULL))
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
    }

    @Synchronized
    fun finalizeSession() {
        ensureWritable()
        require(frames.length() > 0) { "Cannot close a session without at least one captured frame" }
        sortFrameIndexByCameraTimestamp()
        writeJsonAtomic(File(sessionDirectory, "metadata/frame_index.json"),
            JSONObject().put("schema_version", UCP_VERSION).put("frames", frames))
        validateIndexedFrameFiles()
        updateStream("frames", "metadata/frame_index.json", frames.length().toLong(), "json-frame-index-v0.2.0")
        updateProvisionalTrackingStatus(
            configured = File(sessionDirectory, "tracking/tracking_status.json").let { it.isFile &&
                runCatching { JSONObject(it.readText()).optBoolean("configured", false) }.getOrDefault(false) },
            reason = null
        )
        flushImuStream()
        flushGnssStream()
        if (imuCount > 0) persistImuStreamMetadata()
        if (gnssCount > 0) persistGnssStreamMetadata()
        imuOutput?.close()
        imuOutput = null
        gnssOutput?.close()
        gnssOutput = null

        val endNs = SystemClock.elapsedRealtimeNanos()
        require(endNs > startElapsedRealtimeNs) { "Invalid session end timestamp" }
        manifest.getJSONObject("session")
            .put("status", "closed")
            .put("closed_utc", utcNow())
            .put("end_monotonic_ns", endNs)
        manifest.getJSONObject("integrity").put("verified", true)
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
        try {
            writeChecksums()
            check(verifyChecksums()) { "UCP checksum verification failed after finalization" }
            closed = true
        } catch (exception: Exception) {
            manifest.getJSONObject("session").put("status", "incomplete")
            manifest.getJSONObject("session").put("closed_utc", JSONObject.NULL)
            manifest.getJSONObject("session").put("end_monotonic_ns", JSONObject.NULL)
            manifest.getJSONObject("integrity").put("verified", JSONObject.NULL)
            writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
            runCatching { writeChecksums() }
            throw exception
        }
    }

    @Synchronized
    fun abort(reason: String = "Capture interrupted") {
        if (!started || closed) return
        runCatching {
            sortFrameIndexByCameraTimestamp()
            writeJsonAtomic(File(sessionDirectory, "metadata/frame_index.json"),
                JSONObject().put("schema_version", UCP_VERSION).put("frames", frames))
            updateStream("frames", "metadata/frame_index.json", frames.length().toLong(), "json-frame-index-v0.2.0")
        }
        runCatching { flushImuStream() }
        runCatching { flushGnssStream() }
        if (imuCount > 0) runCatching { persistImuStreamMetadata() }
        if (gnssCount > 0) runCatching { persistGnssStreamMetadata() }
        runCatching { imuOutput?.close() }
        runCatching { gnssOutput?.close() }
        imuOutput = null
        gnssOutput = null
        runCatching {
            val previous = File(sessionDirectory, "tracking/tracking_status.json")
            val configured = previous.isFile && JSONObject(previous.readText()).optBoolean("configured", false)
            updateProvisionalTrackingStatus(configured, reason)
        }
        manifest.getJSONObject("session")
            .put("status", "incomplete")
            .put("closed_utc", JSONObject.NULL)
            .put("end_monotonic_ns", JSONObject.NULL)
            .put("notes", reason.take(1000))
        manifest.getJSONObject("integrity").put("verified", JSONObject.NULL)
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
        // Incomplete sessions are still useful datasets. Keep a verifiable
        // checksum inventory without claiming the package was fully finalized.
        runCatching { writeChecksums() }
        started = false
    }

    @Synchronized
    fun sessionRoot(): File = sessionDirectory

    private fun cameraClockDomainFor(cameraId: String, source: String): String =
        if (source == "realtime") ELAPSED_REALTIME_DOMAIN else "camera2_unknown:$cameraId"

    private fun ensureWritable() {
        check(started && !closed) { "UCP session is not open for writing" }
    }

    private fun validateFramePath(relativePath: String, kind: String): String {
        require(relativePath.isNotBlank()) { "Frame path must not be empty" }
        require(!relativePath.startsWith('/') && !relativePath.contains('\\')) { "Frame path must be relative POSIX path" }
        val parts = relativePath.split('/')
        require(parts.none { it.isBlank() || it == "." || it == ".." }) { "Frame path traversal is forbidden" }
        val expectedFolder = if (kind == "tracking") "tracking" else "keyframes"
        require(parts.size >= 3 && parts[0] == "frames" && parts[1] == expectedFolder) {
            "Frame path must be under frames/$expectedFolder/"
        }
        val root = sessionDirectory.canonicalFile
        val destination = File(sessionDirectory, relativePath).canonicalFile
        require(destination.path.startsWith(root.path + File.separator)) { "Frame path resolves outside the session" }
        return relativePath
    }

    private fun writeChecksums() {
        val checksum = File(sessionDirectory, "checksums.sha256")
        val entries = sessionDirectory.walkTopDown()
            .filter { it.isFile && it.canonicalFile != checksum.canonicalFile }
            .map { file ->
                require(!Files.isSymbolicLink(file.toPath())) { "Symlinks are not allowed in a UCP session" }
                Pair(file.relativeTo(sessionDirectory).invariantSeparatorsPath, sha256(file))
            }
            .sortedBy { it.first }
            .toList()
        val text = entries.joinToString(separator = "", postfix = "") { (path, digest) -> "$digest  $path\n" }
        writeTextAtomic(checksum, text)
    }



    /** Camera2 YUV and JPEG outputs can reach their listeners in different callback order. */
    private fun sortFrameIndexByCameraTimestamp() {
        val ordered = (0 until frames.length()).map { frames.getJSONObject(it) }
            .sortedBy { it.getLong("camera_timestamp_ns") }
        var previous = -1L
        ordered.forEach { frame ->
            val timestamp = frame.getLong("camera_timestamp_ns")
            require(timestamp > previous) { "Camera2 frame timestamps are duplicated or invalid: $timestamp" }
            previous = timestamp
        }
        while (frames.length() > 0) frames.remove(frames.length() - 1)
        ordered.forEach { frames.put(it) }
    }

    private fun validateIndexedFrameFiles() {
        val indexed = (0 until frames.length()).map { index ->
            frames.getJSONObject(index).getString("relative_path")
        }.toSet()
        val framesRoot = File(sessionDirectory, "frames")
        val actual = framesRoot.walkTopDown().filter { it.isFile }.map { file ->
            require(!Files.isSymbolicLink(file.toPath())) { "Symlinks are forbidden in frames/" }
            file.relativeTo(sessionDirectory).invariantSeparatorsPath
        }.toSet()
        require(actual == indexed) {
            "Frame directory and frame index differ; unindexed=${actual - indexed}, missing=${indexed - actual}"
        }
    }

    private fun verifyChecksums(): Boolean {
        val checksum = File(sessionDirectory, "checksums.sha256")
        if (!checksum.isFile) return false
        val expectedFiles = mutableSetOf<String>()
        for (line in checksum.readLines(Charsets.UTF_8)) {
            if (line.isBlank() || line.startsWith("#")) continue
            val separator = line.indexOf("  ")
            if (separator != 64) return false
            val expectedDigest = line.substring(0, separator).lowercase()
            val relative = line.substring(separator + 2)
            if (relative.startsWith("/") || relative.contains("\\") || relative.split('/').any { it.isBlank() || it == ".." }) return false
            if (!expectedFiles.add(relative)) return false
            val file = File(sessionDirectory, relative).canonicalFile
            if (!file.path.startsWith(sessionDirectory.canonicalPath + File.separator) || !file.isFile) return false
            if (sha256(file) != expectedDigest) return false
        }
        val actualFiles = sessionDirectory.walkTopDown()
            .filter { it.isFile && it.canonicalFile != checksum.canonicalFile }
            .map { it.relativeTo(sessionDirectory).invariantSeparatorsPath }
            .toSet()
        return expectedFiles == actualFiles
    }

    private fun unavailableStream(reason: String) = JSONObject()
        .put("available", false)
        .put("path", JSONObject.NULL)
        .put("record_count", 0)
        .put("unavailable_reason", reason)
        .put("format", JSONObject.NULL)

    private fun sensorStatus(available: Boolean, reason: String?) = JSONObject()
        .put("available", available)
        .put("reason", reason ?: JSONObject.NULL)
        .put("name", JSONObject.NULL)
        .put("vendor", JSONObject.NULL)
        .put("version", JSONObject.NULL)
        .put("min_delay_us", JSONObject.NULL)
        .put("measured_rate_hz", JSONObject.NULL)
        .put("timestamp_source", JSONObject.NULL)

    private fun csvField(value: String): String {
        if (!value.contains(',') && !value.contains('"') && !value.contains('\n') && !value.contains('\r')) return value
        return "\"" + value.replace("\"", "\"\"") + "\""
    }

    private fun utcNow(): String = DateTimeFormatter.ISO_INSTANT.format(Instant.now())

    private fun sha256(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes)
        .joinToString("") { byte -> "%02x".format(byte) }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { byte -> "%02x".format(byte) }
    }

    private fun writeJsonAtomic(target: File, json: JSONObject) {
        writeTextAtomic(target, json.toString(2) + "\n")
    }

    private fun writeTextAtomic(target: File, text: String) {
        writeBytesAtomic(target, text.toByteArray(Charsets.UTF_8))
    }

    private fun writeBytesAtomic(target: File, bytes: ByteArray) {
        target.parentFile?.let { require(it.mkdirs() || it.isDirectory) { "Could not create ${it.path}" } }
        val temporary = File(target.parentFile, ".${target.name}.${UUID.randomUUID()}.tmp")
        try {
            FileOutputStream(temporary).use { output ->
                output.write(bytes)
                output.flush()
                output.fd.sync()
            }
            try {
                Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE,
                    StandardCopyOption.REPLACE_EXISTING)
            } catch (_: AtomicMoveNotSupportedException) {
                Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
        } finally {
            if (temporary.exists()) temporary.delete()
        }
    }
}
