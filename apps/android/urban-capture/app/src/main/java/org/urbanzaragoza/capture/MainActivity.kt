package org.urbanzaragoza.capture

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.graphics.SurfaceTexture
import android.view.TextureView
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.urbanzaragoza.capture.backend.AndroidCaptureBackend
import org.urbanzaragoza.capture.capture.CaptureSessionController
import org.urbanzaragoza.capture.device.DeviceProfileProbe
import org.urbanzaragoza.capture.ucp.UcpSessionRecovery
import java.io.BufferedOutputStream
import java.io.OutputStream
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Main UrbanCapture screen: device profile, offline camera/IMU/GNSS capture and UCP export. */
class MainActivity : Activity(), TextureView.SurfaceTextureListener {
    companion object {
        private const val REQUEST_CAPTURE_PERMISSIONS = 1001
        private const val REQUEST_EXPORT_PROFILE = 1002
        private const val REQUEST_EXPORT_SESSION = 1003
        private const val REQUEST_PROFILE_PERMISSION = 1004
        private const val CAMERA_PERMISSION = Manifest.permission.CAMERA
        private const val FINE_LOCATION_PERMISSION = Manifest.permission.ACCESS_FINE_LOCATION
        private const val COARSE_LOCATION_PERMISSION = Manifest.permission.ACCESS_COARSE_LOCATION
    }

    private val lifecycleExecutor: ExecutorService = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "UrbanCaptureLifecycle")
    }

    private lateinit var previewView: TextureView
    private lateinit var statusView: TextView
    private lateinit var profileButton: Button
    private lateinit var startButton: Button
    private lateinit var captureButton: Button
    private lateinit var stopButton: Button
    private lateinit var exportButton: Button
    private lateinit var exportProfileButton: Button

    @Volatile private var backend: AndroidCaptureBackend? = null
    @Volatile private var controller: CaptureSessionController? = null
    private var profileJson: String? = null
    private var locationPermissionAsked = false
    private var lastSavedFrameCount = 0
    @Volatile private var lastSessionDirectory: java.io.File? = null
    @Volatile private var pendingExportDirectory: java.io.File? = null
    @Volatile private var exportSelectionPending = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildUi()
        previewView.surfaceTextureListener = this
        renderState("Ready. Grant camera permission, then start a local capture session.")
        refreshButtons()
        recoverLocalSessions()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(16, 16, 16, 16)
        }
        val title = TextView(this).apply {
            text = "UrbanCapture — field capture"
            textSize = 22f
            setTypeface(typeface, Typeface.BOLD)
        }
        val description = TextView(this).apply {
            text = "Offline capture for the Vivo V2109. Camera frames retain their Camera2 clock domain; IMU and GNSS retain elapsed-realtime timestamps. No network connection is required."
            textSize = 13f
            setPadding(0, 8, 0, 12)
        }
        previewView = TextureView(this).apply {
            surfaceTextureListener = this@MainActivity
            contentDescription = "Camera preview"
        }
        root.addView(title)
        root.addView(description)
        root.addView(previewView, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, dp(260)
        ))

        statusView = TextView(this).apply {
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
            setPadding(0, 12, 0, 12)
            text = "Waiting for camera preview surface."
        }
        root.addView(statusView)

        profileButton = Button(this).apply {
            text = "Generate device profile"
            setOnClickListener { generateProfile() }
        }
        exportProfileButton = Button(this).apply {
            text = "Export device profile JSON"
            setOnClickListener { exportProfile() }
        }
        startButton = Button(this).apply {
            text = "Start capture session"
            setOnClickListener { requestPermissionsThenStart() }
        }
        captureButton = Button(this).apply {
            text = "Capture keyframe"
            setOnClickListener { captureKeyframe() }
        }
        stopButton = Button(this).apply {
            text = "Stop and close session"
            setOnClickListener { stopCapture() }
        }
        exportButton = Button(this).apply {
            text = "Export UCP session ZIP"
            setOnClickListener { exportSession() }
        }
        listOf(profileButton, exportProfileButton, startButton, captureButton, stopButton, exportButton)
            .forEach(root::addView)

        val scroll = ScrollView(this).apply { addView(root) }
        setContentView(scroll)
    }

    /** Recover interrupted sessions and make the newest stored UCP exportable after restart. */
    private fun recoverLocalSessions() {
        lifecycleExecutor.execute {
            val result = runCatching { UcpSessionRecovery(this).recoverAndList() }
            runOnUiThread {
                val sessions = result.getOrNull()
                if (sessions != null) {
                    lastSessionDirectory = sessions.firstOrNull()?.directory
                    val recoveredCount = sessions.count { it.wasRecovered }
                    val latest = sessions.firstOrNull()
                    val message = when {
                        latest == null -> "Ready. No previous local capture sessions were found."
                        recoveredCount > 0 -> "Recovered $recoveredCount interrupted session(s). Latest: ${latest.directory.name} " +
                            "(${latest.status}, ${latest.frameCount} frames). Export it or start a new capture."
                        else -> "Found ${sessions.size} stored session(s). Latest: ${latest.directory.name} " +
                            "(${latest.status}, ${latest.frameCount} frames)."
                    }
                    renderState(message)
                    refreshButtons()
                } else {
                    renderState("Session recovery scan failed: ${result.exceptionOrNull()?.message ?: "unknown error"}")
                    refreshButtons()
                }
            }
        }
    }

    private fun requestPermissionsThenStart() {
        if (controller?.state == CaptureSessionController.State.RECORDING) return
        val missing = mutableListOf<String>()
        if (checkSelfPermission(CAMERA_PERMISSION) != PackageManager.PERMISSION_GRANTED) missing.add(CAMERA_PERMISSION)
        if (!locationPermissionAsked && checkSelfPermission(FINE_LOCATION_PERMISSION) != PackageManager.PERMISSION_GRANTED) {
            missing.add(FINE_LOCATION_PERMISSION)
            missing.add(COARSE_LOCATION_PERMISSION)
        }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.distinct().toTypedArray(), REQUEST_CAPTURE_PERMISSIONS)
            return
        }
        startCaptureAfterPermissions()
    }

    private fun startCaptureAfterPermissions() {
        if (!previewView.isAvailable) {
            renderState("Camera preview surface is not ready. Keep the app open and try again.")
            return
        }
        if (checkSelfPermission(CAMERA_PERMISSION) != PackageManager.PERMISSION_GRANTED) {
            renderState("Camera permission is required to capture images.")
            return
        }
        if (controller != null && controller?.state !in setOf(
                CaptureSessionController.State.IDLE,
                CaptureSessionController.State.CLOSED,
                CaptureSessionController.State.INCOMPLETE,
                CaptureSessionController.State.INTERRUPTED,
                CaptureSessionController.State.PREFLIGHT_FAILED,
                CaptureSessionController.State.PERMISSION_DENIED,
                CaptureSessionController.State.CAMERA_UNAVAILABLE,
                CaptureSessionController.State.STORAGE_LOW
            )) {
            renderState("A capture session is already prepared or active.")
            return
        }

        lastSavedFrameCount = 0
        setBusy(true)
        renderState("Running preflight, profiling the device and preparing the UCP session…")
        val newBackend = AndroidCaptureBackend(
            context = this,
            previewView = previewView,
            onFrameSaved = { count ->
                runOnUiThread {
                    lastSavedFrameCount = count
                    renderState("Saved keyframe $count. Camera, IMU and GNSS streams are being recorded locally.")
                }
            },
            onCameraReady = { cameraId -> runOnUiThread { renderState("Selected rear camera $cameraId. Opening preview…") } },
            onProfileGenerated = { profile ->
                runOnUiThread { profileJson = profile.toString(2) + "\n" }
            },
            onCaptureError = { message ->
                runOnUiThread {
                    renderState("Capture warning: $message")
                    Toast.makeText(this, message, Toast.LENGTH_LONG).show()
                }
            }
        )
        val newController = CaptureSessionController(newBackend)
        backend = newBackend
        controller = newController
        lifecycleExecutor.execute {
            val state = runCatching { newController.prepare() }
                .getOrElse { failure ->
                    runOnUiThread {
                        renderState("Preflight failed: ${failure.message ?: failure.javaClass.simpleName}")
                        setBusy(false)
                    }
                    return@execute
                }
            val preparedDirectory = newBackend.sessionDirectory()
            runOnUiThread {
                if (preparedDirectory?.isDirectory == true) lastSessionDirectory = preparedDirectory
                when (state) {
                    CaptureSessionController.State.READY -> startPreparedSession(newController)
                    CaptureSessionController.State.SENSOR_DEGRADED -> {
                        AlertDialog.Builder(this)
                            .setTitle("IMU sensors unavailable")
                            .setMessage((newController.lastError ?: "One or more required IMU sensors are missing") +
                                "\n\nContinue with a degraded session? The missing streams will be recorded as unavailable.")
                            .setNegativeButton("Cancel") { _, _ ->
                                lifecycleExecutor.execute {
                                    newBackend.markIncomplete("User cancelled degraded-sensor capture")
                                    runOnUiThread {
                                        lastSessionDirectory = newBackend.sessionDirectory()
                                        renderState("Session left incomplete because degraded capture was declined. It can still be exported.")
                                        controller = null
                                        backend = null
                                        setBusy(false)
                                        refreshButtons()
                                    }
                                }
                            }
                            .setPositiveButton("Continue") { _, _ -> startPreparedSession(newController, allowDegraded = true) }
                            .show()
                    }
                    else -> {
                        renderState("Preflight result: $state\n${newController.lastError ?: "No further details"}")
                        setBusy(false)
                        refreshButtons()
                    }
                }
            }
        }
    }

    private fun startPreparedSession(sessionController: CaptureSessionController, allowDegraded: Boolean = false) {
        setBusy(true)
        renderState("Starting IMU/GNSS streams and opening Camera2…")
        lifecycleExecutor.execute {
            val result = runCatching { sessionController.start(allowSensorDegraded = allowDegraded) }
                .getOrElse { failure ->
                    runOnUiThread {
                        renderState("Capture start failed: ${failure.message ?: failure.javaClass.simpleName}")
                        setBusy(false)
                        refreshButtons()
                    }
                    return@execute
                }
            runOnUiThread {
                if (result == CaptureSessionController.State.RECORDING) {
                    window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    val size = backend?.selectedStillSizeLabel() ?: "device-selected JPEG"
                    renderState("RECORDING\nCamera: ${backend?.selectedCameraId()}\nJPEG: $size\n" +
                        "Clock policy: ${if (profileTimestampSource() == "realtime") "Camera2 REALTIME" else "Camera2 UNKNOWN (not synchronized to IMU/GNSS)"}\n" +
                        "Take overlapping keyframes while walking slowly. Keep the app in the foreground.")
                    setBusy(false)
                    refreshButtons()
                } else {
                    renderState("Could not start recording: $result\n${sessionController.lastError ?: "Unknown error"}")
                    setBusy(false)
                    refreshButtons()
                }
            }
        }
    }

    private fun captureKeyframe() {
        if (controller?.state != CaptureSessionController.State.RECORDING) return
        val accepted = backend?.captureKeyframe() == true
        renderState(if (accepted) {
            "Capture requested. Waiting for the JPEG and matching Camera2 capture metadata…"
        } else {
            "A keyframe is already being captured, or Camera2 is not ready."
        })
    }

    private fun stopCapture() {
        val activeController = controller ?: return
        if (activeController.state != CaptureSessionController.State.RECORDING) return
        setBusy(true)
        renderState("Stopping Camera2, draining JPEG writes, flushing IMU/GNSS and validating checksums…")
        lifecycleExecutor.execute {
            val result = runCatching { activeController.stopAndClose() }
                .getOrElse { failure ->
                    runOnUiThread {
                        renderState("Stop failed: ${failure.message ?: failure.javaClass.simpleName}")
                        setBusy(false)
                        refreshButtons()
                    }
                    return@execute
                }
            runOnUiThread {
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                renderState("Session state: $result\n${activeController.lastError ?: "UCP finalization completed."}\n" +
                    "Frames saved: $lastSavedFrameCount\nSession: ${backend?.sessionDirectory()?.absolutePath ?: "unknown"}")
                setBusy(false)
                refreshButtons()
            }
        }
    }

    private fun generateProfile() {
        if (checkSelfPermission(CAMERA_PERMISSION) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(CAMERA_PERMISSION), REQUEST_PROFILE_PERMISSION)
            return
        }
        try {
            val profile = DeviceProfileProbe(this).collect()
            profileJson = profile.toString(2) + "\n"
            val localFile = java.io.File(filesDir, "device_profile.json")
            localFile.writeText(profileJson!!, Charsets.UTF_8)
            renderState("Device profile saved: ${localFile.absolutePath}\n" +
                "Rear camera timestamp source: ${profile.optJSONArray("cameras")?.optJSONObject(0)?.optString("sensor_timestamp_source")}")
            Toast.makeText(this, "Device profile generated", Toast.LENGTH_SHORT).show()
        } catch (exception: Exception) {
            renderState("Device profile failed: ${exception.javaClass.simpleName}: ${exception.message}")
        }
    }

    private fun exportProfile() {
        if (profileJson == null) generateProfile()
        if (profileJson == null) return
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/json"
            putExtra(Intent.EXTRA_TITLE, "urban_capture_device_profile.json")
        }
        startActivityForResult(intent, REQUEST_EXPORT_PROFILE)
    }

    private fun exportSession() {
        val state = controller?.state
        if (state in setOf(
                CaptureSessionController.State.PREPARING,
                CaptureSessionController.State.READY,
                CaptureSessionController.State.RECORDING,
                CaptureSessionController.State.STOPPING,
                CaptureSessionController.State.VALIDATING
            )) {
            renderState("Stop and close the capture session before exporting it. Live session directories are never archived.")
            return
        }
        val root = backend?.sessionDirectory()?.takeIf { it.isDirectory }
            ?: lastSessionDirectory?.takeIf { it.isDirectory }
        if (root == null || !root.isDirectory) {
            renderState("There is no session directory to export yet.")
            return
        }
        val validation = runCatching { validateSessionForExport(root) }
        if (validation.isFailure) {
            renderState("Session is not safe to export: ${validation.exceptionOrNull()?.message ?: "integrity check failed"}")
            return
        }
        pendingExportDirectory = root
        exportSelectionPending = true
        setBusy(true)
        renderState("Choose a destination for the verified ${root.name} session archive…")
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/zip"
            putExtra(Intent.EXTRA_TITLE, "${root.name}.zip")
        }
        try {
            startActivityForResult(intent, REQUEST_EXPORT_SESSION)
        } catch (failure: Exception) {
            pendingExportDirectory = null
            exportSelectionPending = false
            renderState("Could not open the export destination picker: ${failure.message}")
            refreshButtons()
        }
    }

    @Deprecated("Storage Access Framework result callback retained for minSdk compatibility")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        when (requestCode) {
            REQUEST_EXPORT_PROFILE -> {
                if (resultCode != RESULT_OK) return
                val uri: Uri = data?.data ?: return
                writeDocument(uri, "application/json") { output ->
                    output.write((profileJson ?: "{}").toByteArray(Charsets.UTF_8))
                }
            }
            REQUEST_EXPORT_SESSION -> {
                val root = pendingExportDirectory
                pendingExportDirectory = null
                exportSelectionPending = false
                if (resultCode != RESULT_OK) {
                    renderState("Session export cancelled.")
                    refreshButtons()
                    return
                }
                val uri: Uri = data?.data ?: run {
                    renderState("No export destination was selected.")
                    refreshButtons()
                    return
                }
                if (root == null) {
                    renderState("Export cancelled because the selected session is no longer available.")
                    refreshButtons()
                    return
                }
                setBusy(true)
                lifecycleExecutor.execute {
                    try {
                        validateSessionForExport(root)
                        contentResolver.openOutputStream(uri)?.use { output -> zipSession(root, output) }
                            ?: throw IllegalStateException("Could not open selected output URI")
                        runOnUiThread {
                            renderState("UCP session exported successfully: ${uri.lastPathSegment}")
                            setBusy(false)
                            Toast.makeText(this, "UCP ZIP exported", Toast.LENGTH_LONG).show()
                        }
                    } catch (failure: Exception) {
                        runOnUiThread {
                            renderState("UCP export failed: ${failure.message}")
                            setBusy(false)
                            refreshButtons()
                        }
                    }
                }
            }
        }
    }

    private fun writeDocument(uri: Uri, mimeType: String, action: (OutputStream) -> Unit) {
        try {
            contentResolver.openOutputStream(uri)?.use(action)
                ?: throw IllegalStateException("Could not open selected output URI")
            Toast.makeText(this, "Export complete", Toast.LENGTH_LONG).show()
        } catch (failure: Exception) {
            renderState("Export failed ($mimeType): ${failure.message}")
        }
    }

    /**
     * An exportable UCP must be closed or explicitly incomplete, and its
     * checksum inventory must cover every regular file exactly once. This
     * permits recovery exports while refusing live or partially-written data.
     */
    private fun validateSessionForExport(root: java.io.File) {
        require(root.isDirectory && !java.nio.file.Files.isSymbolicLink(root.toPath())) {
            "Session root is missing or is a symbolic link"
        }
        val canonicalRoot = root.canonicalFile
        val manifestFile = java.io.File(canonicalRoot, "manifest.json")
        require(manifestFile.isFile && !java.nio.file.Files.isSymbolicLink(manifestFile.toPath())) {
            "manifest.json is missing or invalid"
        }
        val manifest = org.json.JSONObject(manifestFile.readText(Charsets.UTF_8))
        val status = manifest.optJSONObject("session")?.optString("status")
        require(status == "closed" || status == "incomplete") {
            "Only closed or recovered incomplete sessions can be exported (status=$status)"
        }
        if (status == "closed") {
            require(manifest.optJSONObject("integrity")?.optBoolean("verified", false) == true) {
                "Closed session does not declare verified integrity"
            }
        }

        val checksum = java.io.File(canonicalRoot, "checksums.sha256")
        require(checksum.isFile && !java.nio.file.Files.isSymbolicLink(checksum.toPath())) {
            "checksums.sha256 is missing"
        }
        val expected = linkedMapOf<String, String>()
        checksum.readLines(Charsets.UTF_8).forEachIndexed { index, line ->
            if (line.isBlank() || line.startsWith("#")) return@forEachIndexed
            val separator = line.indexOf("  ")
            require(separator == 64) { "Malformed checksum entry at line ${index + 1}" }
            val digest = line.substring(0, separator).lowercase()
            val relative = line.substring(separator + 2)
            require(digest.matches(Regex("[0-9a-f]{64}"))) { "Invalid SHA-256 at line ${index + 1}" }
            require(relative.isNotBlank() && !relative.startsWith("/") && !relative.contains("\\") &&
                relative.split('/').none { it.isBlank() || it == "." || it == ".." }) {
                "Unsafe path in checksum inventory: $relative"
            }
            require(expected.put(relative, digest) == null) { "Duplicate checksum path: $relative" }
        }
        require(expected.isNotEmpty()) { "Checksum inventory is empty" }

        val actual = linkedSetOf<String>()
        canonicalRoot.walkTopDown().forEach { file ->
            require(!java.nio.file.Files.isSymbolicLink(file.toPath())) {
                "Symbolic links are not allowed in a UCP export: ${file.relativeTo(canonicalRoot)}"
            }
            if (file.isFile && file.canonicalFile != checksum.canonicalFile) {
                val relative = file.relativeTo(canonicalRoot).invariantSeparatorsPath
                require(!relative.endsWith(".tmp")) { "Temporary write remains in session: $relative" }
                actual.add(relative)
                val expectedDigest = expected[relative]
                    ?: throw IllegalStateException("File is not listed in checksums.sha256: $relative")
                val digest = java.security.MessageDigest.getInstance("SHA-256")
                file.inputStream().buffered().use { input ->
                    val buffer = ByteArray(1024 * 1024)
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        digest.update(buffer, 0, count)
                    }
                }
                val actualDigest = digest.digest().joinToString("") { "%02x".format(it) }
                require(actualDigest == expectedDigest) { "SHA-256 mismatch: $relative" }
            }
        }
        require(actual == expected.keys) {
            "Checksum inventory does not match package files; missing=${expected.keys - actual}, unlisted=${actual - expected.keys}"
        }
    }

    private fun zipSession(root: java.io.File, output: OutputStream) {
        validateSessionForExport(root)
        ZipOutputStream(BufferedOutputStream(output)).use { zip ->
            val files = root.walkTopDown()
                .filter { it.isFile }
                .sortedBy { it.relativeTo(root).invariantSeparatorsPath }
                .toList()
            require(files.isNotEmpty()) { "Session directory is empty" }
            files.forEach { file ->
                require(!java.nio.file.Files.isSymbolicLink(file.toPath())) { "Symlinks cannot be exported" }
                val relative = file.relativeTo(root).invariantSeparatorsPath
                zip.putNextEntry(ZipEntry("${root.name}/$relative"))
                file.inputStream().buffered().use { it.copyTo(zip) }
                zip.closeEntry()
            }
            zip.finish()
        }
    }

    private fun profileTimestampSource(): String {
        val profile = profileJson ?: return "unknown"
        return runCatching {
            val cameras = org.json.JSONObject(profile).getJSONArray("cameras")
            (0 until cameras.length()).map { cameras.getJSONObject(it) }
                .firstOrNull { it.optString("lens_facing") == "back" }
                ?.optString("sensor_timestamp_source", "unknown") ?: "unknown"
        }.getOrDefault("unknown")
    }

    private fun renderState(message: String) {
        if (::statusView.isInitialized) statusView.text = message
    }

    private fun setBusy(busy: Boolean) {
        if (!::startButton.isInitialized) return
        val state = controller?.state
        val transitionActive = state in setOf(
            CaptureSessionController.State.PREPARING,
            CaptureSessionController.State.READY,
            CaptureSessionController.State.RECORDING,
            CaptureSessionController.State.STOPPING,
            CaptureSessionController.State.VALIDATING
        )
        val currentRoot = backend?.sessionDirectory()?.takeIf { it.isDirectory }
            ?: lastSessionDirectory?.takeIf { it.isDirectory }
        val status = currentRoot?.let { root ->
            runCatching { org.json.JSONObject(java.io.File(root, "manifest.json").readText()).optJSONObject("session")?.optString("status") }
                .getOrNull()
        }
        val exportable = status == "closed" || status == "incomplete"
        profileButton.isEnabled = !busy && !transitionActive
        exportProfileButton.isEnabled = !busy && !transitionActive
        startButton.isEnabled = !busy && !transitionActive && !exportSelectionPending && previewView.isAvailable
        captureButton.isEnabled = !busy && state == CaptureSessionController.State.RECORDING
        stopButton.isEnabled = !busy && state == CaptureSessionController.State.RECORDING
        exportButton.isEnabled = !busy && !transitionActive && !exportSelectionPending && exportable
    }

    private fun refreshButtons() = setBusy(false)

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density + 0.5f).toInt()

    override fun onSurfaceTextureAvailable(surface: SurfaceTexture, width: Int, height: Int) {
        renderState("Preview surface ready. You can start a capture session.")
        refreshButtons()
    }

    override fun onSurfaceTextureSizeChanged(surface: SurfaceTexture, width: Int, height: Int) = Unit

    override fun onSurfaceTextureDestroyed(surface: SurfaceTexture): Boolean {
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        requestSafeInterrupt("Camera preview surface was destroyed")
        return true
    }

    override fun onSurfaceTextureUpdated(surface: SurfaceTexture) = Unit

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_PROFILE_PERMISSION) {
            if (checkSelfPermission(CAMERA_PERMISSION) == PackageManager.PERMISSION_GRANTED) generateProfile()
            else renderState("Camera permission denied; cannot enumerate Camera2 details.")
            return
        }
        if (requestCode == REQUEST_CAPTURE_PERMISSIONS) {
            locationPermissionAsked = true
            if (checkSelfPermission(CAMERA_PERMISSION) == PackageManager.PERMISSION_GRANTED) {
                // Precise location is optional; the UCP records GNSS unavailable
                // rather than fabricating fixes if permission was denied.
                startCaptureAfterPermissions()
            } else {
                renderState("Camera permission denied. Camera capture cannot start.")
            }
        }
    }

    private fun requestSafeInterrupt(reason: String) {
        val activeController = controller ?: return
        if (activeController.state != CaptureSessionController.State.RECORDING) return
        lifecycleExecutor.execute {
            if (activeController.state == CaptureSessionController.State.RECORDING) {
                runCatching { activeController.interrupt(reason) }
            }
        }
    }

    override fun onDestroy() {
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        requestSafeInterrupt("Activity destroyed while recording")
        lifecycleExecutor.shutdown()
        super.onDestroy()
    }
}
