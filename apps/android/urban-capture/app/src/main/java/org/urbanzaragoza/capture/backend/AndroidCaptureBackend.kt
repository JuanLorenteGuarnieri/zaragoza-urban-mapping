package org.urbanzaragoza.capture.backend

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.os.StatFs
import android.view.TextureView
import org.json.JSONObject
import org.urbanzaragoza.capture.camera.Camera2StillCaptureSource
import org.urbanzaragoza.capture.capture.CaptureBackend
import org.urbanzaragoza.capture.capture.CapturePreflightReport
import org.urbanzaragoza.capture.device.DeviceProfileProbe
import org.urbanzaragoza.capture.location.AndroidGnssRecorder
import org.urbanzaragoza.capture.sensors.AndroidSensorRecorder
import org.urbanzaragoza.capture.ucp.UcpSessionWriter
import java.io.File
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.UUID

/** Concrete Android implementation of the tested capture lifecycle boundary. */
class AndroidCaptureBackend(
    private val context: Context,
    private val previewView: TextureView,
    private val onFrameSaved: (Int) -> Unit,
    private val onCameraReady: (String) -> Unit,
    private val onProfileGenerated: (JSONObject) -> Unit = {},
    private val onCaptureError: (String) -> Unit = {}
) : CaptureBackend {
    companion object {
        private const val REQUIRED_FREE_BYTES = 512L * 1024L * 1024L
    }

    private var writer: UcpSessionWriter? = null
    private var sensorRecorder: AndroidSensorRecorder? = null
    private var gnssRecorder: AndroidGnssRecorder? = null
    private var cameraSource: Camera2StillCaptureSource? = null
    private var selectedCameraId: String? = null
    private var sessionDirectory: File? = null

    override fun inspectPreflight(): CapturePreflightReport {
        val cameraPermission = context.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
        val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val backCamera = cameraManager.cameraIdList.firstOrNull { id ->
            val facing = cameraManager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING)
            facing == CameraCharacteristics.LENS_FACING_BACK
        } ?: cameraManager.cameraIdList.firstOrNull()
        selectedCameraId = backCamera

        val sensors = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
        val accelerometerAvailable = sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) != null ||
            sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER_UNCALIBRATED) != null
        val gyroscopeAvailable = sensors.getDefaultSensor(Sensor.TYPE_GYROSCOPE) != null ||
            sensors.getDefaultSensor(Sensor.TYPE_GYROSCOPE_UNCALIBRATED) != null
        val stat = StatFs(context.filesDir.absolutePath)
        return CapturePreflightReport(
            cameraPermissionGranted = cameraPermission,
            cameraAvailable = backCamera != null,
            availableStorageBytes = stat.availableBytes,
            requiredStorageBytes = REQUIRED_FREE_BYTES,
            accelerometerAvailable = accelerometerAvailable,
            gyroscopeAvailable = gyroscopeAvailable
        )
    }

    override fun createSession() {
        check(writer == null) { "A capture session is already prepared" }
        val cameraId = selectedCameraId ?: throw IllegalStateException("No camera selected during preflight")
        val profileJson = DeviceProfileProbe(context).collect()
        onProfileGenerated(profileJson)
        val timestamp = DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss").withZone(ZoneOffset.UTC).format(Instant.now())
        val directory = File(context.filesDir, "sessions/session_${timestamp}_${UUID.randomUUID().toString().take(8)}")
        val sessionWriter = UcpSessionWriter(directory)
        sessionWriter.begin(profileJson)
        sessionDirectory = directory
        writer = sessionWriter
        sensorRecorder = AndroidSensorRecorder(context, sessionWriter)
        gnssRecorder = AndroidGnssRecorder(context, sessionWriter)
        // Preflight selects the camera and records why GNSS may be absent; GPS
        // is optional because a usable visual/IMU session can still be captured.
        if (context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            sessionWriter.updateSensorStatus("gnss", false, "ACCESS_FINE_LOCATION permission not granted")
        }
        onCameraReady(cameraId)
    }

    override fun startSensors() {
        val sessionWriter = writer ?: throw IllegalStateException("UCP session has not been created")
        sensorRecorder?.start() ?: throw IllegalStateException("Sensor recorder is unavailable")
        if (context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
            gnssRecorder?.start()
        } else {
            sessionWriter.updateSensorStatus("gnss", false, "ACCESS_FINE_LOCATION permission not granted")
        }
    }

    override fun startCamera() {
        val sessionWriter = writer ?: throw IllegalStateException("UCP session has not been created")
        val cameraId = selectedCameraId ?: throw IllegalStateException("No camera selected")
        val source = Camera2StillCaptureSource(
            context, previewView, sessionWriter, cameraId,
            onFrameSaved = onFrameSaved,
            onCaptureError = onCaptureError
        )
        cameraSource = source
        try {
            source.openAndWait()
            sessionWriter.updateSensorStatus(
                "camera", available = true, reason = null,
                name = "Camera2 camera_id=$cameraId",
                timestampSource = source.timestampSourceName()
            )
        } catch (failure: Exception) {
            runCatching { source.closeAndDrain() }
            cameraSource = null
            throw failure
        }
    }

    override fun stopCamera() {
        cameraSource?.closeAndDrain()
        cameraSource = null
    }

    override fun stopSensors() {
        // Stop GNSS and IMU only after camera image writes have been drained by
        // stopCamera(), so no late frame can appear after sensor streams close.
        gnssRecorder?.stopAndFlush()
        sensorRecorder?.stopAndFlush()
        writer?.flushImuStream()
        writer?.flushGnssStream()
    }

    override fun finalizeAndValidate(): Boolean {
        val sessionWriter = writer ?: throw IllegalStateException("No UCP writer exists")
        sessionWriter.finalizeSession()
        return sessionDirectory?.let { verifyChecksums(it) } ?: false
    }

    override fun markIncomplete(reason: String) {
        runCatching { cameraSource?.closeAndDrain() }
        cameraSource = null
        runCatching { gnssRecorder?.stopAndFlush() }
        runCatching { sensorRecorder?.stopAndFlush() }
        runCatching { writer?.abort(reason) }
    }

    fun captureKeyframe(): Boolean = cameraSource?.captureKeyframe() ?: false

    fun isFrameCapturePending(): Boolean = cameraSource?.isCapturePending() ?: false

    fun sessionDirectory(): File? = sessionDirectory

    fun selectedCameraId(): String? = selectedCameraId

    fun selectedStillSizeLabel(): String? = cameraSource?.selectedStillSize()?.let { "${it.width} × ${it.height}" }

    /** Verify every line in checksums.sha256, including the device profile and all streams. */
    private fun verifyChecksums(root: File): Boolean {
        val manifest = runCatching { org.json.JSONObject(File(root, "manifest.json").readText()) }.getOrNull()
            ?: return false
        if (manifest.optJSONObject("session")?.optString("status") != "closed") return false
        if (manifest.optJSONObject("integrity")?.optBoolean("verified", false) != true) return false
        val checksum = File(root, "checksums.sha256")
        if (!checksum.isFile) return false
        val entries = checksum.readLines(Charsets.UTF_8).filter { it.isNotBlank() && !it.startsWith("#") }
        if (entries.isEmpty()) return false
        val seen = mutableSetOf<String>()
        for (line in entries) {
            val separator = line.indexOf("  ")
            if (separator != 64) return false
            val expected = line.substring(0, separator).lowercase()
            val relative = line.substring(separator + 2)
            if (relative.startsWith("/") || relative.contains("\\") || relative.split('/').any { it == ".." || it.isBlank() }) return false
            if (!seen.add(relative)) return false
            val file = File(root, relative).canonicalFile
            if (!file.path.startsWith(root.canonicalPath + File.separator) || !file.isFile) return false
            val digest = java.security.MessageDigest.getInstance("SHA-256")
            file.inputStream().buffered().use { input ->
                val buffer = ByteArray(1024 * 1024)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    digest.update(buffer, 0, count)
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (actual != expected) return false
        }
        // The checksum inventory must cover every regular file except itself.
        val actualFiles = root.walkTopDown().filter { it.isFile && it.canonicalFile != checksum.canonicalFile }
            .map { it.relativeTo(root).invariantSeparatorsPath }.toSet()
        return seen == actualFiles
    }
}
