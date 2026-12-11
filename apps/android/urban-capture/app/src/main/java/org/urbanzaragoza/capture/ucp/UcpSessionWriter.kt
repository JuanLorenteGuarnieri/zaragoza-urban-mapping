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
 * Append-oriented writer for UCP 0.1.0.
 *
 * Image bytes and IMU samples are stored as received. This class does not
 * transform axes, infer camera/IMU clock equivalence or fabricate UTC times.
 * Use app-private storage for the session directory and export the closed
 * directory through Android's Storage Access Framework.
 */
class UcpSessionWriter(private val sessionDirectory: File) {
    companion object {
        private const val UCP_VERSION = "0.1.0"
        private const val APP_VERSION = "0.3.0-dev"
        private const val IMU_FLUSH_EVERY = 32
    }

    private lateinit var manifest: JSONObject
    private val frames = JSONArray()
    private var started = false
    private var closed = false
    private var startMonotonicNs = 0L
    private var lastFrameTimestampNs = -1L
    private var imuCount = 0L
    private var imuBufferedCount = 0
    private var imuOutput: FileOutputStream? = null
    private var cameraClockDomain: String? = null

    @Synchronized
    fun begin() {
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

        startMonotonicNs = SystemClock.elapsedRealtimeNanos()
        val sessionId = UUID.randomUUID().toString()
        manifest = JSONObject()
            .put("schema_version", UCP_VERSION)
            .put("ucp_version", UCP_VERSION)
            .put("session", JSONObject()
                .put("session_id", sessionId)
                .put("status", "recording")
                .put("created_utc", utcNow())
                .put("closed_utc", JSONObject.NULL)
                .put("start_monotonic_ns", startMonotonicNs)
                .put("end_monotonic_ns", JSONObject.NULL)
                .put("notes", "Recorded by UrbanCapture Android app."))
            .put("device", JSONObject()
                .put("manufacturer", Build.MANUFACTURER ?: "unknown")
                .put("model", Build.MODEL ?: "unknown")
                .put("android_api", Build.VERSION.SDK_INT)
                .put("app_version", APP_VERSION)
                .put("build_fingerprint", Build.FINGERPRINT ?: JSONObject.NULL)
                .put("device_profile_id", JSONObject.NULL))
            .put("time_model", JSONObject()
                .put("primary_clock_domain", "android_elapsedRealtimeNanos")
                .put("utc_mapping_available", false)
                .put("mapping_method", JSONObject.NULL)
                .put("estimated_offset_ns", JSONObject.NULL)
                .put("estimated_drift_ppm", JSONObject.NULL)
                .put("uncertainty_ns", JSONObject.NULL))
            .put("coordinate_reference", JSONObject()
                .put("gnss_source_crs", "EPSG:4326")
                .put("project_horizontal_epsg", 25830)
                .put("height_reference", "unknown")
                .put("vertical_transform_applied", false)
                .put("vertical_transform_id", JSONObject.NULL))
            .put("streams", JSONObject()
                .put("frames", unavailableStream("No camera frames recorded"))
                .put("imu", unavailableStream("No IMU samples recorded"))
                .put("gnss", unavailableStream("No GNSS fixes recorded"))
                .put("provisional_tracking", unavailableStream("Provisional tracking is not implemented")))
            .put("calibration", JSONObject()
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
        writeJsonAtomic(File(sessionDirectory, "sensors/sensor_status.json"),
            JSONObject().put("schema_version", UCP_VERSION).put("sensors", JSONObject()
                .put("accelerometer", sensorStatus(false, "not started"))
                .put("gyroscope", sensorStatus(false, "not started"))
                .put("gnss", sensorStatus(false, "not started"))
                .put("camera", sensorStatus(false, "not started"))))
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
        writeTextAtomic(File(sessionDirectory, "checksums.sha256"),
            "# SHA-256 for all regular UCP files except this file.\n")
        started = true
    }

    /**
     * Store one camera image and append its index entry.
     *
     * `relativePath` must be below frames/tracking or frames/keyframes. The
     * supplied timestamp must be strictly increasing in this camera stream's
     * own clock domain. Do not label it REALTIME unless Camera2 reports that
     * timestamp source for the selected camera.
     */
    @Synchronized
    fun appendFrame(
        relativePath: String,
        timestampNs: Long,
        bytes: ByteArray,
        width: Int,
        height: Int,
        kind: String,
        clockDomain: String,
        cameraId: String? = null,
        exposureTimeNs: Long? = null,
        iso: Int? = null,
        focusDistanceDiopters: Float? = null
    ) {
        ensureWritable()
        require(timestampNs >= 0L && timestampNs > lastFrameTimestampNs) {
            "Frame timestamps must be non-negative and strictly increasing"
        }
        require(width > 0 && height > 0) { "Frame dimensions must be positive" }
        require(kind in setOf("tracking", "keyframe", "tracking_and_keyframe")) { "Invalid frame kind" }
        require(clockDomain.isNotBlank()) { "Clock domain must be explicitly specified" }
        if (cameraClockDomain != null) require(cameraClockDomain == clockDomain) { "Camera clock domain changed within the session" }
        cameraClockDomain = clockDomain
        require(bytes.isNotEmpty()) { "Image payload must not be empty" }

        val safePath = validateFramePath(relativePath, kind)
        val target = File(sessionDirectory, safePath)
        require(!target.exists()) { "Frame already exists: $relativePath" }
        target.parentFile?.let { require(it.mkdirs() || it.isDirectory) { "Could not create frame directory" } }
        writeBytesAtomic(target, bytes)

        val record = JSONObject()
            .put("frame_id", "frame_${frames.length().plus(1).toString().padStart(6, '0')}")
            .put("relative_path", safePath)
            .put("timestamp_monotonic_ns", timestampNs)
            .put("timestamp_utc", JSONObject.NULL)
            .put("clock_domain", clockDomain)
            .put("width", width)
            .put("height", height)
            .put("kind", kind)
            .put("camera_id", cameraId ?: JSONObject.NULL)
            .put("exposure_time_ns", exposureTimeNs ?: JSONObject.NULL)
            .put("iso", iso ?: JSONObject.NULL)
            .put("focus_distance_diopters", focusDistanceDiopters?.toDouble() ?: JSONObject.NULL)
            .put("sha256", sha256(target))

        frames.put(record)
        lastFrameTimestampNs = timestampNs
        writeJsonAtomic(File(sessionDirectory, "metadata/frame_index.json"),
            JSONObject().put("schema_version", UCP_VERSION).put("frames", frames))

        val streams = manifest.getJSONObject("streams")
        streams.put("frames", JSONObject()
            .put("available", true)
            .put("path", "metadata/frame_index.json")
            .put("record_count", frames.length())
            .put("unavailable_reason", JSONObject.NULL)
            .put("format", "json-frame-index-v0.1.0"))
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
    }

    /** Append a raw, unmodified 3-axis IMU measurement to the session CSV. */
    @Synchronized
    fun appendImuSample(
        sensorType: String,
        sensorId: String,
        timestampNs: Long,
        accuracy: Int,
        x: Float,
        y: Float,
        z: Float,
        unit: String
    ) {
        ensureWritable()
        require(timestampNs >= 0L) { "IMU timestamp must be non-negative" }
        require(sensorType in setOf("accelerometer", "gyroscope")) { "Unsupported IMU sensor type" }
        require(x.isFinite() && y.isFinite() && z.isFinite()) { "IMU samples must be finite" }
        val file = File(sessionDirectory, "sensors/imu.csv")
        if (imuOutput == null) {
            imuOutput = FileOutputStream(file, true)
            if (file.length() == 0L) {
                imuOutput!!.write("timestamp_monotonic_ns,sensor_type,sensor_id,accuracy,x,y,z,unit\n".toByteArray(Charsets.UTF_8))
            }
        }
        val safeSensorId = sensorId.replace(',', '_').replace('\n', '_').replace('\r', '_')
        val safeUnit = unit.replace(',', '_').replace('\n', '_').replace('\r', '_')
        val line = "$timestampNs,$sensorType,$safeSensorId,$accuracy,$x,$y,$z,$safeUnit\n"
        imuOutput!!.write(line.toByteArray(Charsets.UTF_8))
        imuCount += 1
        imuBufferedCount += 1
        if (imuCount == 1L || imuBufferedCount >= IMU_FLUSH_EVERY) {
            flushImuStream()
            persistImuStreamMetadata()
        }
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
        measuredRateHz: Double? = null
    ) {
        ensureWritable()
        require(sensorKey in setOf("accelerometer", "gyroscope", "gnss", "camera"))
        val statusFile = File(sessionDirectory, "sensors/sensor_status.json")
        val status = if (statusFile.exists()) JSONObject(statusFile.readText()) else JSONObject()
            .put("schema_version", UCP_VERSION).put("sensors", JSONObject())
        val sensor = sensorStatus(available, reason)
            .put("name", name ?: JSONObject.NULL)
            .put("vendor", vendor ?: JSONObject.NULL)
            .put("version", version ?: JSONObject.NULL)
            .put("min_delay_us", minDelayUs ?: JSONObject.NULL)
            .put("measured_rate_hz", measuredRateHz ?: JSONObject.NULL)
        status.getJSONObject("sensors").put(sensorKey, sensor)
        writeJsonAtomic(statusFile, status)
    }

    @Synchronized
    fun flushImuStream() {
        imuOutput?.flush()
        imuOutput?.fd?.sync()
        imuBufferedCount = 0
    }

    private fun persistImuStreamMetadata() {
        manifest.getJSONObject("streams").put("imu", JSONObject()
            .put("available", true)
            .put("path", "sensors/imu.csv")
            .put("record_count", imuCount)
            .put("unavailable_reason", JSONObject.NULL)
            .put("format", "csv-imu-raw-v0.1.0"))
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
    }

    @Synchronized
    fun finalizeSession() {
        ensureWritable()
        require(frames.length() > 0) { "Cannot close an empty capture session" }
        flushImuStream()
        if (imuCount > 0) persistImuStreamMetadata()
        imuOutput?.close()
        imuOutput = null

        val endNs = SystemClock.elapsedRealtimeNanos()
        require(endNs > startMonotonicNs) { "Invalid session end timestamp" }
        manifest.getJSONObject("session")
            .put("status", "closed")
            .put("closed_utc", utcNow())
            .put("end_monotonic_ns", endNs)
        manifest.getJSONObject("integrity").put("verified", true)
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
        try {
            writeChecksums()
            closed = true
        } catch (exception: Exception) {
            manifest.getJSONObject("session").put("status", "incomplete")
            manifest.getJSONObject("session").put("closed_utc", JSONObject.NULL)
            manifest.getJSONObject("session").put("end_monotonic_ns", JSONObject.NULL)
            manifest.getJSONObject("integrity").put("verified", JSONObject.NULL)
            writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
            throw exception
        }
    }

    @Synchronized
    fun abort() {
        if (!started || closed) return
        flushImuStream()
        if (imuCount > 0) persistImuStreamMetadata()
        imuOutput?.close()
        imuOutput = null
        manifest.getJSONObject("session").put("status", "incomplete")
        manifest.getJSONObject("integrity").put("verified", JSONObject.NULL)
        writeJsonAtomic(File(sessionDirectory, "manifest.json"), manifest)
        started = false
    }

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

    private fun unavailableStream(reason: String) = JSONObject()
        .put("available", false)
        .put("path", JSONObject.NULL)
        .put("record_count", 0)
        .put("unavailable_reason", reason)
        .put("format", JSONObject.NULL)

    private fun sensorStatus(available: Boolean, reason: String?) = JSONObject()
        .put("available", available)
        .put("reason", reason ?: JSONObject.NULL)

    private fun utcNow(): String = DateTimeFormatter.ISO_INSTANT.format(Instant.now())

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
