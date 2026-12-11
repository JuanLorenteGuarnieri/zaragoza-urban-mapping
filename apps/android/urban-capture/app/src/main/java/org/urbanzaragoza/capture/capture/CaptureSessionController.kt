package org.urbanzaragoza.capture.capture

/** Device/storage facts collected before a session is opened. */
data class CapturePreflightReport(
    val cameraPermissionGranted: Boolean,
    val cameraAvailable: Boolean,
    val availableStorageBytes: Long,
    val requiredStorageBytes: Long,
    val accelerometerAvailable: Boolean,
    val gyroscopeAvailable: Boolean
)

/**
 * Boundary between the capture lifecycle and Android implementations.
 * Implementations must preserve device-native clock domains in their streams.
 */
interface CaptureBackend {
    fun inspectPreflight(): CapturePreflightReport
    fun createSession()
    fun startSensors()
    fun startCamera()
    fun stopCamera()
    fun stopSensors()
    fun finalizeAndValidate(): Boolean
    fun markIncomplete(reason: String)
}

/**
 * Small, synchronized state machine for the offline capture lifecycle.
 *
 * The class owns ordering and failure semantics, not Camera2 or SensorManager
 * objects. Its backend is injected so the lifecycle can be tested on a JVM
 * without a physical phone. Crash recovery still requires persistent session
 * inspection on the next process start and is not supplied by this controller.
 */
class CaptureSessionController(private val backend: CaptureBackend) {
    enum class State {
        IDLE,
        PREPARING,
        PREFLIGHT_FAILED,
        READY,
        RECORDING,
        STOPPING,
        VALIDATING,
        CLOSED,
        PERMISSION_DENIED,
        CAMERA_UNAVAILABLE,
        SENSOR_DEGRADED,
        STORAGE_LOW,
        INTERRUPTED,
        INCOMPLETE
    }

    @Volatile
    var state: State = State.IDLE
        private set

    @Volatile
    var lastError: String? = null
        private set

    private var sessionCreated = false
    private var sensorsStarted = false
    private var cameraStarted = false

    /**
     * Probe permission, camera, storage and required IMU sensors, then create
     * the UCP session. A missing accel/gyro is reported as SENSOR_DEGRADED;
     * the caller must explicitly allow degraded recording in [start].
     */
    @Synchronized
    fun prepare(): State {
        check(state == State.IDLE) { "prepare() is only valid from IDLE, was $state" }
        state = State.PREPARING
        lastError = null

        val report = try {
            backend.inspectPreflight()
        } catch (failure: Exception) {
            return failBeforeSession("Preflight failed: ${failure.message ?: failure.javaClass.simpleName}")
        }

        if (!report.cameraPermissionGranted) {
            lastError = "Camera permission has not been granted"
            state = State.PERMISSION_DENIED
            return state
        }
        if (!report.cameraAvailable) {
            lastError = "No usable Camera2 camera is available"
            state = State.CAMERA_UNAVAILABLE
            return state
        }
        if (report.availableStorageBytes < 0L || report.requiredStorageBytes < 0L ||
            report.availableStorageBytes < report.requiredStorageBytes) {
            lastError = "Insufficient storage: available=${report.availableStorageBytes}, required=${report.requiredStorageBytes}"
            state = State.STORAGE_LOW
            return state
        }

        return try {
            // Mark this before the call: createSession may fail after partially
            // writing a directory, so markIncomplete must still be attempted.
            sessionCreated = true
            backend.createSession()
            val degraded = !report.accelerometerAvailable || !report.gyroscopeAvailable
            if (degraded) {
                val missing = buildList {
                    if (!report.accelerometerAvailable) add("accelerometer")
                    if (!report.gyroscopeAvailable) add("gyroscope")
                }.joinToString(", ")
                lastError = "IMU sensors unavailable: $missing"
                state = State.SENSOR_DEGRADED
            } else {
                state = State.READY
            }
            state
        } catch (failure: Exception) {
            failAfterSession("Could not create UCP session: ${failure.message ?: failure.javaClass.simpleName}")
        }
    }

    /** Start sensor collection before camera acquisition to avoid missing the initial motion segment. */
    @Synchronized
    fun start(allowSensorDegraded: Boolean = false): State {
        val canStart = state == State.READY || (state == State.SENSOR_DEGRADED && allowSensorDegraded)
        if (!canStart) {
            if (state == State.SENSOR_DEGRADED && !allowSensorDegraded) {
                lastError = "Recording without both accelerometer and gyroscope requires explicit opt-in"
                return state
            }
            check(state == State.READY || state == State.SENSOR_DEGRADED) {
                "start() is only valid after successful prepare(), was $state"
            }
        }

        return try {
            backend.startSensors()
            sensorsStarted = true
            backend.startCamera()
            cameraStarted = true
            state = State.RECORDING
            lastError = null
            state
        } catch (failure: Exception) {
            val reason = "Capture start failed: ${failure.message ?: failure.javaClass.simpleName}"
            stopSourcesBestEffort()
            markIncompleteBestEffort(reason)
            lastError = reason
            state = State.INCOMPLETE
            state
        }
    }

    /** Stop both streams, then close only if the backend verifies the UCP. */
    @Synchronized
    fun stopAndClose(): State {
        check(state == State.RECORDING) { "stopAndClose() is only valid from RECORDING, was $state" }
        state = State.STOPPING
        val stopFailures = stopSourcesBestEffort()
        if (stopFailures.isNotEmpty()) {
            val reason = "One or more capture streams failed to stop: ${stopFailures.joinToString("; ")}"
            markIncompleteBestEffort(reason)
            lastError = reason
            state = State.INCOMPLETE
            return state
        }

        state = State.VALIDATING
        return try {
            if (backend.finalizeAndValidate()) {
                state = State.CLOSED
                lastError = null
            } else {
                val reason = "UCP validation failed; session must remain incomplete"
                markIncompleteBestEffort(reason)
                lastError = reason
                state = State.INCOMPLETE
            }
            state
        } catch (failure: Exception) {
            val reason = "UCP finalization failed: ${failure.message ?: failure.javaClass.simpleName}"
            markIncompleteBestEffort(reason)
            lastError = reason
            state = State.INCOMPLETE
            state
        }
    }

    /** Mark an active recording interrupted and preserve it as an incomplete UCP. */
    @Synchronized
    fun interrupt(reason: String): State {
        check(state == State.RECORDING) { "interrupt() is only valid from RECORDING, was $state" }
        val message = reason.ifBlank { "Capture interrupted" }
        val stopFailures = stopSourcesBestEffort()
        val fullReason = if (stopFailures.isEmpty()) message else
            "$message; stream stop failures: ${stopFailures.joinToString("; ")}"
        markIncompleteBestEffort(fullReason)
        lastError = fullReason
        state = State.INTERRUPTED
        return state
    }

    private fun failBeforeSession(reason: String): State {
        lastError = reason
        state = State.PREFLIGHT_FAILED
        return state
    }

    private fun failAfterSession(reason: String): State {
        markIncompleteBestEffort(reason)
        lastError = reason
        state = State.INCOMPLETE
        return state
    }

    private fun stopSourcesBestEffort(): List<String> {
        val failures = mutableListOf<String>()
        if (cameraStarted) {
            try {
                backend.stopCamera()
            } catch (failure: Exception) {
                failures.add("camera: ${failure.message ?: failure.javaClass.simpleName}")
            } finally {
                cameraStarted = false
            }
        }
        if (sensorsStarted) {
            try {
                backend.stopSensors()
            } catch (failure: Exception) {
                failures.add("sensors: ${failure.message ?: failure.javaClass.simpleName}")
            } finally {
                sensorsStarted = false
            }
        }
        return failures
    }

    private fun markIncompleteBestEffort(reason: String) {
        if (!sessionCreated) return
        try {
            backend.markIncomplete(reason)
        } catch (_: Exception) {
            // Keep the original failure as lastError. A failed marker write must
            // never be mistaken for a successfully finalized package.
        }
    }
}
