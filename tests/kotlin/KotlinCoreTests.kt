import org.urbanzaragoza.capture.capture.CaptureBackend
import org.urbanzaragoza.capture.capture.CapturePreflightReport
import org.urbanzaragoza.capture.capture.CaptureSessionController
import org.urbanzaragoza.capture.keyframes.KeyframeSelector
import org.urbanzaragoza.capture.time.CameraTimestampPolicy
import org.urbanzaragoza.capture.sensors.SensorSamplingPolicy

private class FakeCaptureBackend(
    var preflight: CapturePreflightReport = CapturePreflightReport(
        cameraPermissionGranted = true,
        cameraAvailable = true,
        availableStorageBytes = 2_000_000_000L,
        requiredStorageBytes = 100_000_000L,
        accelerometerAvailable = true,
        gyroscopeAvailable = true
    ),
    var failCameraStart: Boolean = false,
    var validationResult: Boolean = true
) : CaptureBackend {
    val calls = mutableListOf<String>()

    override fun inspectPreflight() = preflight.also { calls.add("preflight") }
    override fun createSession() { calls.add("createSession") }
    override fun startSensors() { calls.add("startSensors") }
    override fun startCamera() {
        calls.add("startCamera")
        if (failCameraStart) error("synthetic camera open failure")
    }
    override fun stopCamera() { calls.add("stopCamera") }
    override fun stopSensors() { calls.add("stopSensors") }
    override fun finalizeAndValidate(): Boolean {
        calls.add("finalizeAndValidate")
        return validationResult
    }
    override fun markIncomplete(reason: String) { calls.add("markIncomplete:$reason") }
}

private fun selectorTests() {
    val selector = KeyframeSelector()
    val highQuality = KeyframeSelector.Metrics(
        baselineMetres = 0.8,
        medianParallaxPixels = 14.0,
        overlapRatio = 0.75,
        sharpnessScore = 0.9,
        exposureScore = 0.9,
        trackingConfidence = 0.95,
        novelty = 0.8
    )
    val accepted = selector.evaluate(highQuality)
    check(accepted.accepted)
    check(kotlin.math.abs((accepted.score ?: 0.0) - 0.944) < 1e-9)

    val blurry = selector.evaluate(highQuality.copy(sharpnessScore = 0.05))
    check(!blurry.accepted && blurry.reasons.contains("rejected_blurry_frame"))

    val duplicate = selector.evaluate(highQuality.copy(baselineMetres = 0.02, medianParallaxPixels = 0.2))
    check(!duplicate.accepted && duplicate.reasons.contains("rejected_insufficient_viewpoint_change"))

    val forced = selector.evaluate(
        highQuality.copy(baselineMetres = 0.02, medianParallaxPixels = 0.2, novelty = 0.1),
        forcedCaptureReason = "junction"
    )
    check(forced.accepted && forced.reasons.contains("accepted_forced_capture"))

    val forcedStillRejectsBlur = selector.evaluate(
        highQuality.copy(sharpnessScore = 0.05), forcedCaptureReason = "junction"
    )
    check(!forcedStillRejectsBlur.accepted)

    val missing = selector.evaluate(highQuality.copy(exposureScore = null))
    check(!missing.accepted && missing.reasons.contains("rejected_missing_metric"))

    val invalidConfigRejected = runCatching {
        KeyframeSelector(KeyframeSelector.Config(idealBaselineMetres = 0.1))
    }.isFailure
    check(invalidConfigRejected)
}

private fun sensorSamplingPolicyTests() {
    // Vivo V2109 advertises minDelayUs=5,000 (200 Hz): never request 0 us.
    check(SensorSamplingPolicy.requestedPeriodUs(5_000) == 5_000)
    check(SensorSamplingPolicy.requestedPeriodUs(10_000) == 10_000)
    check(SensorSamplingPolicy.requestedPeriodUs(0) == 5_000)
    check(SensorSamplingPolicy.requestedPeriodUs(-1) == 5_000)
    check(SensorSamplingPolicy.requestedPeriodUs(2_500) == 5_000)
}

private fun timestampPolicyTests() {
    val unknown = CameraTimestampPolicy.describe(CameraTimestampPolicy.Source.UNKNOWN, "0")
    check(unknown.clockDomain == "camera2_unknown:0")
    check(!unknown.comparableToElapsedRealtime)

    val realtime = CameraTimestampPolicy.describe(CameraTimestampPolicy.Source.REALTIME, "0")
    check(realtime.clockDomain == "android_elapsed_realtime_ns")
    check(realtime.comparableToElapsedRealtime)

    check(runCatching { CameraTimestampPolicy.describe(CameraTimestampPolicy.Source.UNKNOWN, "") }.isFailure)
}

private fun controllerTests() {
    run {
        val backend = object : CaptureBackend {
            override fun inspectPreflight(): CapturePreflightReport = error("synthetic probe failure")
            override fun createSession() = Unit
            override fun startSensors() = Unit
            override fun startCamera() = Unit
            override fun stopCamera() = Unit
            override fun stopSensors() = Unit
            override fun finalizeAndValidate() = false
            override fun markIncomplete(reason: String) = Unit
        }
        val controller = CaptureSessionController(backend)
        check(controller.prepare() == CaptureSessionController.State.PREFLIGHT_FAILED)
        check(controller.lastError?.contains("probe failure") == true)
    }

    run {
        val backend = FakeCaptureBackend(preflight = CapturePreflightReport(
            cameraPermissionGranted = false, cameraAvailable = true,
            availableStorageBytes = 1_000L, requiredStorageBytes = 1L,
            accelerometerAvailable = true, gyroscopeAvailable = true
        ))
        val controller = CaptureSessionController(backend)
        check(controller.prepare() == CaptureSessionController.State.PERMISSION_DENIED)
        check("createSession" !in backend.calls)
    }

    run {
        val backend = FakeCaptureBackend(preflight = CapturePreflightReport(
            cameraPermissionGranted = true, cameraAvailable = true,
            availableStorageBytes = 2_000L, requiredStorageBytes = 1_000L,
            accelerometerAvailable = true, gyroscopeAvailable = false
        ))
        val controller = CaptureSessionController(backend)
        check(controller.prepare() == CaptureSessionController.State.SENSOR_DEGRADED)
        check(controller.start() == CaptureSessionController.State.SENSOR_DEGRADED)
        check("startSensors" !in backend.calls)
        check(controller.start(allowSensorDegraded = true) == CaptureSessionController.State.RECORDING)
        check(backend.calls.indexOf("startSensors") < backend.calls.indexOf("startCamera"))
        check(controller.stopAndClose() == CaptureSessionController.State.CLOSED)
        check("finalizeAndValidate" in backend.calls)
    }

    run {
        val backend = FakeCaptureBackend(failCameraStart = true)
        val controller = CaptureSessionController(backend)
        check(controller.prepare() == CaptureSessionController.State.READY)
        check(controller.start() == CaptureSessionController.State.INCOMPLETE)
        check("stopSensors" in backend.calls)
        check(backend.calls.any { it.startsWith("markIncomplete:") })
    }

    run {
        val backend = FakeCaptureBackend(validationResult = false)
        val controller = CaptureSessionController(backend)
        check(controller.prepare() == CaptureSessionController.State.READY)
        check(controller.start() == CaptureSessionController.State.RECORDING)
        check(controller.stopAndClose() == CaptureSessionController.State.INCOMPLETE)
    }

    run {
        val backend = FakeCaptureBackend()
        val controller = CaptureSessionController(backend)
        check(controller.prepare() == CaptureSessionController.State.READY)
        check(controller.start() == CaptureSessionController.State.RECORDING)
        check(controller.interrupt("user left the capture area") == CaptureSessionController.State.INTERRUPTED)
        check(backend.calls.any { it.startsWith("markIncomplete:") })
    }
}

fun main() {
    selectorTests()
    sensorSamplingPolicyTests()
    timestampPolicyTests()
    controllerTests()
    println("Kotlin core tests: PASS")
}
