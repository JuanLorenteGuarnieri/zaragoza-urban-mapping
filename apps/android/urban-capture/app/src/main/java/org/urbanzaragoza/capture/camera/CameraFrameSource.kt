package org.urbanzaragoza.capture.camera

import android.content.Context
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureFailure
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.CaptureResult
import android.hardware.camera2.TotalCaptureResult
import android.media.Image
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.os.StatFs
import android.util.Size
import android.util.Range
import android.graphics.SurfaceTexture
import android.view.Surface
import android.view.TextureView
import org.urbanzaragoza.capture.ucp.UcpSessionWriter
import org.urbanzaragoza.capture.time.CameraTimestampPolicy
import java.nio.ByteBuffer
import java.io.ByteArrayOutputStream
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong

/** Camera2 still-capture source that stores full-resolution JPEG keyframes in UCP. */
class Camera2StillCaptureSource(
    private val context: Context,
    private val textureView: TextureView,
    private val writer: UcpSessionWriter,
    private val cameraId: String,
    private val onFrameSaved: (Int) -> Unit = {},
    private val onCaptureError: (String) -> Unit = {}
) {
    companion object {
        private const val MIN_FREE_CAPTURE_BYTES = 128L * 1024L * 1024L
        private const val TARGET_TRACKING_FPS = 10
        private const val TRACKING_JPEG_QUALITY = 78
        private const val MAX_PENDING_TRACKING_FRAMES = 3
        private const val MAX_TRACKING_IMAGE_SIDE = 960
    }

    data class CaptureMetadata(
        val sensorTimestampNs: Long,
        val exposureTimeNs: Long?,
        val iso: Int?,
        val focusDistanceDiopters: Float?,
        val focalLengthMm: Float?,
        val autofocusMode: Int?,
        val autofocusState: Int?,
        val autoExposureState: Int?,
        val cropRegion: IntArray?
    )

    private data class PendingJpeg(
        val timestampNs: Long,
        val width: Int,
        val height: Int,
        val bytes: ByteArray,
        val callbackElapsedRealtimeNs: Long
    )

    private data class PendingTrackingFrame(
        val timestampNs: Long,
        val width: Int,
        val height: Int,
        val nv21: ByteArray,
        val callbackElapsedRealtimeNs: Long
    )

    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
    private val writeExecutor: ExecutorService = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "UrbanCaptureImageWriter")
    }
    private val captureResults = ConcurrentHashMap<Long, CaptureMetadata>()
    private val captureInProgress = AtomicBoolean(false)
    private val savedFrames = AtomicInteger(0)
    private val pendingTrackingFrames = AtomicInteger(0)
    private val savedTrackingFrames = AtomicInteger(0)
    private val droppedTrackingFrames = AtomicLong(0L)
    private val throttledTrackingFrames = AtomicLong(0L)
    private var lastTrackingTimestampNs = 0L

    private var cameraThread: HandlerThread? = null
    private var cameraHandler: Handler? = null
    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var imageReader: ImageReader? = null
    private var trackingReader: ImageReader? = null
    private var previewSurface: Surface? = null
    private var stillSize: Size? = null
    private var trackingSize: Size? = null
    private var trackingFpsRange: Range<Int>? = null
    private var trackingConfigured = false
    private var trackingUnavailableReason: String? = null
    private var sensorOrientationDegrees = 0
    private var timestampSource = "unknown"
    @Volatile private var opened = false
    @Volatile private var closing = false

    /**
     * Open the camera and configure the preview/JPEG outputs. Call from a
     * worker thread because Camera2 opens asynchronously and this method waits
     * for the device/session callbacks.
     */
    @Throws(Exception::class)
    fun openAndWait(timeoutSeconds: Long = 15L) {
        check(!opened) { "Camera source is already opened" }
        check(textureView.isAvailable) { "Preview surface is not available yet" }
        val thread = HandlerThread("UrbanCaptureCamera").apply { start() }
        cameraThread = thread
        cameraHandler = Handler(thread.looper)

        val characteristics = cameraManager.getCameraCharacteristics(cameraId)
        sensorOrientationDegrees = characteristics.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
        val source = if (characteristics.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE) ==
            CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME) {
            CameraTimestampPolicy.Source.REALTIME
        } else {
            CameraTimestampPolicy.Source.UNKNOWN
        }
        val timestampSemantics = CameraTimestampPolicy.describe(source, cameraId)
        timestampSource = timestampSemantics.source.name.lowercase()
        val streamMap = characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            ?: throw IllegalStateException("Camera $cameraId has no stream configuration map")
        val regularJpegSizes = streamMap.getOutputSizes(ImageFormat.JPEG)?.toList().orEmpty()
        // Camera2 separates normal-rate outputs from high-resolution still sizes
        // on some devices. These modes may have lower throughput, which is fine
        // for manual photogrammetry keyframes. Do not silently omit them.
        val highResolutionJpegSizes = streamMap.getHighResolutionOutputSizes(ImageFormat.JPEG)?.toList().orEmpty()
        require(regularJpegSizes.isNotEmpty() || highResolutionJpegSizes.isNotEmpty()) {
            "Camera $cameraId does not expose a JPEG output"
        }
        val previewSizes = streamMap.getOutputSizes(SurfaceTexture::class.java)?.toList().orEmpty()
        val previewSize = previewSizes
            .filter { it.width <= 1280 && it.height <= 960 }
            .maxByOrNull { it.width.toLong() * it.height.toLong() }
            ?: previewSizes.minByOrNull { it.width.toLong() * it.height.toLong() }
            ?: throw IllegalStateException("Camera $cameraId does not expose a preview output")

        val surfaceTexture = textureView.surfaceTexture
            ?: throw IllegalStateException("TextureView surface disappeared")
        surfaceTexture.setDefaultBufferSize(previewSize.width, previewSize.height)
        previewSurface = Surface(surfaceTexture)

        // Some devices advertise a very large JPEG output that cannot be
        // combined with a simultaneous preview stream. Try the largest modes
        // first, but fall back deterministically instead of failing the entire
        // session on the first unsupported stream combination.
        val jpegCandidates = (
            highResolutionJpegSizes
                .sortedByDescending { it.width.toLong() * it.height.toLong() }
                .take(4) +
                regularJpegSizes
                    .sortedByDescending { it.width.toLong() * it.height.toLong() }
                    .take(8)
            )
            .distinctBy { Pair(it.width, it.height) }
            .sortedByDescending { it.width.toLong() * it.height.toLong() }
        require(jpegCandidates.isNotEmpty()) { "No usable JPEG size is available" }

        val openLatch = CountDownLatch(1)
        var openFailure: Exception? = null
        try {
            cameraManager.openCamera(cameraId, object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    cameraDevice = camera
                    openLatch.countDown()
                }

                override fun onDisconnected(camera: CameraDevice) {
                    camera.close()
                    if (cameraDevice === camera) cameraDevice = null
                    openFailure = IllegalStateException("Camera $cameraId disconnected")
                    openLatch.countDown()
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    camera.close()
                    openFailure = IllegalStateException("Camera $cameraId failed with CameraDevice error $error")
                    openLatch.countDown()
                }
            }, cameraHandler)
        } catch (failure: CameraAccessException) {
            cleanupOpenFailure()
            throw failure
        }
        if (!openLatch.await(timeoutSeconds, TimeUnit.SECONDS)) {
            cleanupOpenFailure()
            throw IllegalStateException("Timed out waiting for Camera2 device open")
        }
        openFailure?.let {
            cleanupOpenFailure()
            throw it
        }

        val device = cameraDevice ?: throw IllegalStateException("Camera callback completed without a device")
        val configuredPreviewSurface = previewSurface ?: throw IllegalStateException("Preview surface is unavailable")
        val yuvSizes = streamMap.getOutputSizes(ImageFormat.YUV_420_888)?.toList().orEmpty()
        val candidateTrackingSize = yuvSizes
            .filter { it.width <= MAX_TRACKING_IMAGE_SIDE && it.height <= MAX_TRACKING_IMAGE_SIDE }
            .minByOrNull { kotlin.math.abs(it.width - 640) + kotlin.math.abs(it.height - 480) }
        val supportedFpsRanges = characteristics.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)
            ?.toList().orEmpty()
        val candidateFpsRange = supportedFpsRanges.firstOrNull {
            it.lower == TARGET_TRACKING_FPS && it.upper == TARGET_TRACKING_FPS
        } ?: supportedFpsRanges
            .filter { it.lower <= TARGET_TRACKING_FPS && it.upper >= TARGET_TRACKING_FPS }
            .minByOrNull { it.upper - it.lower }

        if (candidateTrackingSize == null) {
            trackingUnavailableReason = "Camera2 does not advertise a YUV_420_888 output at or below ${MAX_TRACKING_IMAGE_SIDE}px"
        } else if (candidateFpsRange == null) {
            trackingUnavailableReason = "Camera2 does not advertise an AE FPS range containing ${TARGET_TRACKING_FPS} FPS"
        }

        var lastConfigurationFailure: Exception? = null
        var configured = false

        // First search all supported JPEG sizes for one that can coexist with
        // the low-resolution tracking output. Only if none works do we retry
        // JPEG-only, so a high-resolution combination failure does not disable
        // tracking when a smaller still output would support it.
        if (candidateTrackingSize != null && candidateFpsRange != null) {
            for (candidate in jpegCandidates) {
                val trackingReaderCandidate = ImageReader.newInstance(
                    candidateTrackingSize.width,
                    candidateTrackingSize.height,
                    ImageFormat.YUV_420_888,
                    MAX_PENDING_TRACKING_FRAMES + 1
                )
                trackingReaderCandidate.setOnImageAvailableListener(
                    { source -> onTrackingImageAvailable(source) }, cameraHandler
                )
                val jpegReaderCandidate = ImageReader.newInstance(candidate.width, candidate.height, ImageFormat.JPEG, 3)
                jpegReaderCandidate.setOnImageAvailableListener({ source -> onImageAvailable(source) }, cameraHandler)
                imageReader = jpegReaderCandidate
                trackingReader = trackingReaderCandidate
                val failure = try {
                    configureCaptureSession(
                        device = device,
                        preview = configuredPreviewSurface,
                        jpegReader = jpegReaderCandidate,
                        trackingReader = trackingReaderCandidate,
                        trackingFpsRange = candidateFpsRange,
                        timeoutSeconds = timeoutSeconds
                    )
                } catch (exception: Exception) {
                    cleanupOpenFailure()
                    throw exception
                }
                if (failure == null) {
                    stillSize = candidate
                    trackingSize = candidateTrackingSize
                    trackingFpsRange = candidateFpsRange
                    trackingConfigured = true
                    configured = true
                    break
                }
                lastConfigurationFailure = failure
                runCatching { jpegReaderCandidate.setOnImageAvailableListener(null, null) }
                runCatching { jpegReaderCandidate.close() }
                runCatching { trackingReaderCandidate.setOnImageAvailableListener(null, null) }
                runCatching { trackingReaderCandidate.close() }
                imageReader = null
                trackingReader = null
                captureSession = null
            }
        }

        // Manual high-resolution keyframes remain available even when
        // simultaneous YUV tracking is unsupported by the camera HAL.
        if (!configured) {
            for (candidate in jpegCandidates) {
                val jpegReaderCandidate = ImageReader.newInstance(candidate.width, candidate.height, ImageFormat.JPEG, 3)
                jpegReaderCandidate.setOnImageAvailableListener({ source -> onImageAvailable(source) }, cameraHandler)
                imageReader = jpegReaderCandidate
                val failure = try {
                    configureCaptureSession(
                        device = device,
                        preview = configuredPreviewSurface,
                        jpegReader = jpegReaderCandidate,
                        trackingReader = null,
                        trackingFpsRange = null,
                        timeoutSeconds = timeoutSeconds
                    )
                } catch (exception: Exception) {
                    cleanupOpenFailure()
                    throw exception
                }
                if (failure == null) {
                    stillSize = candidate
                    configured = true
                    trackingUnavailableReason = trackingUnavailableReason
                        ?: "Camera2 could not configure concurrent preview + YUV + JPEG outputs"
                    break
                }
                lastConfigurationFailure = failure
                runCatching { jpegReaderCandidate.setOnImageAvailableListener(null, null) }
                runCatching { jpegReaderCandidate.close() }
                imageReader = null
                captureSession = null
            }
        }
        if (!configured) {
            cleanupOpenFailure()
            throw IllegalStateException(
                "Camera2 could not configure preview ${previewSize.width}x${previewSize.height} " +
                    "with any of ${jpegCandidates.size} regular/high-resolution JPEG output sizes",
                lastConfigurationFailure
            )
        }
        writer.updateProvisionalTrackingStatus(
            configured = trackingConfigured,
            reason = if (trackingConfigured) null else trackingUnavailableReason,
            width = trackingSize?.width,
            height = trackingSize?.height,
            requestedFps = if (trackingConfigured) TARGET_TRACKING_FPS else null,
            droppedFrames = 0L
        )
        opened = true
    }

    private fun configureCaptureSession(
        device: CameraDevice,
        preview: Surface,
        jpegReader: ImageReader,
        trackingReader: ImageReader?,
        trackingFpsRange: Range<Int>?,
        timeoutSeconds: Long
    ): Exception? {
        val latch = CountDownLatch(1)
        var failure: Exception? = null
        val outputs = buildList {
            add(preview)
            add(jpegReader.surface)
            trackingReader?.let { add(it.surface) }
        }
        try {
            device.createCaptureSession(outputs, object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(session: CameraCaptureSession) {
                    captureSession = session
                    try {
                        val request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                            addTarget(preview)
                            trackingReader?.let { addTarget(it.surface) }
                            set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                            set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
                            trackingFpsRange?.let { set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it) }
                        }
                        session.setRepeatingRequest(request.build(), null, cameraHandler)
                    } catch (exception: Exception) {
                        failure = exception
                        captureSession = null
                        runCatching { session.close() }
                    }
                    latch.countDown()
                }

                override fun onConfigureFailed(session: CameraCaptureSession) {
                    failure = IllegalStateException("Camera2 rejected output combination: ${outputs.size} surfaces")
                    session.close()
                    latch.countDown()
                }
            }, cameraHandler)
        } catch (exception: Exception) {
            failure = exception
            latch.countDown()
        }
        if (!latch.await(timeoutSeconds, TimeUnit.SECONDS)) {
            runCatching { captureSession?.close() }
            captureSession = null
            throw IllegalStateException("Timed out waiting for Camera2 capture session configuration")
        }
        return failure
    }


    /** Trigger one full-resolution, sensor-native JPEG keyframe. */
    fun captureKeyframe(): Boolean {
        if (!opened || closing || !captureInProgress.compareAndSet(false, true)) return false
        val freeBytes = runCatching { StatFs(context.filesDir.absolutePath).availableBytes }.getOrDefault(0L)
        if (freeBytes < MIN_FREE_CAPTURE_BYTES) {
            captureInProgress.set(false)
            notifyCaptureError("Capture refused: less than 128 MiB of free internal storage remains")
            return false
        }
        val handler = cameraHandler ?: run {
            captureInProgress.set(false)
            return false
        }
        val posted = handler.post {
            try {
                val device = cameraDevice ?: throw IllegalStateException("Camera is not open")
                val session = captureSession ?: throw IllegalStateException("Capture session is not configured")
                val request = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                    addTarget(imageReader!!.surface)
                    set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                    set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
                    // Keep sensor-native pixel orientation. Orientation is
                    // explicit metadata in frame_index.json rather than silently
                    // rotating the pixels during capture.
                    set(CaptureRequest.JPEG_ORIENTATION, 0)
                }
                session.capture(request.build(), object : CameraCaptureSession.CaptureCallback() {
                    override fun onCaptureCompleted(
                        session: CameraCaptureSession,
                        request: CaptureRequest,
                        result: TotalCaptureResult
                    ) {
                        val timestampNs = result.get(CaptureResult.SENSOR_TIMESTAMP)
                        if (timestampNs != null && timestampNs > 0L) {
                            captureResults[timestampNs] = CaptureMetadata(
                                sensorTimestampNs = timestampNs,
                                exposureTimeNs = result.get(CaptureResult.SENSOR_EXPOSURE_TIME),
                                iso = result.get(CaptureResult.SENSOR_SENSITIVITY),
                                focusDistanceDiopters = result.get(CaptureResult.LENS_FOCUS_DISTANCE),
                                focalLengthMm = result.get(CaptureResult.LENS_FOCAL_LENGTH),
                                autofocusMode = result.get(CaptureResult.CONTROL_AF_MODE),
                                autofocusState = result.get(CaptureResult.CONTROL_AF_STATE),
                                autoExposureState = result.get(CaptureResult.CONTROL_AE_STATE),
                                cropRegion = result.get(CaptureResult.SCALER_CROP_REGION)?.let {
                                    intArrayOf(it.left, it.top, it.right, it.bottom)
                                }
                            )
                        }
                    }

                    override fun onCaptureFailed(
                        session: CameraCaptureSession,
                        request: CaptureRequest,
                        failure: CaptureFailure
                    ) {
                        captureInProgress.set(false)
                        notifyCaptureError("Camera2 still capture failed (reason=${failure.reason})")
                    }

                    override fun onCaptureSequenceAborted(session: CameraCaptureSession, sequenceId: Int) {
                        captureInProgress.set(false)
                        notifyCaptureError("Camera2 capture sequence was aborted")
                    }
                }, cameraHandler)
            } catch (failure: Exception) {
                captureInProgress.set(false)
                notifyCaptureError("Could not request JPEG capture: ${failure.message ?: failure.javaClass.simpleName}")
            }
        }
        if (!posted) {
            captureInProgress.set(false)
            return false
        }
        return true
    }

    private fun onImageAvailable(reader: ImageReader) {
        val image = try {
            reader.acquireNextImage()
        } catch (failure: Exception) {
            captureInProgress.set(false)
            notifyCaptureError("Camera2 image acquisition failed: ${failure.message ?: failure.javaClass.simpleName}")
            null
        } ?: return
        val pending = try {
            val plane = image.planes.firstOrNull()
                ?: throw IllegalStateException("Camera2 returned an image without a JPEG plane")
            val buffer: ByteBuffer = plane.buffer
            val bytes = ByteArray(buffer.remaining())
            buffer.get(bytes)
            PendingJpeg(
                timestampNs = image.timestamp,
                width = image.width,
                height = image.height,
                bytes = bytes,
                callbackElapsedRealtimeNs = SystemClock.elapsedRealtimeNanos()
            )
        } catch (failure: Exception) {
            captureInProgress.set(false)
            notifyCaptureError("Could not read JPEG from Camera2: ${failure.message ?: failure.javaClass.simpleName}")
            return
        } finally {
            image.close()
        }

        try {
            writeExecutor.execute { persistJpeg(pending) }
        } catch (failure: Exception) {
            captureInProgress.set(false)
            notifyCaptureError("Could not queue JPEG persistence: ${failure.message ?: failure.javaClass.simpleName}")
        }
    }

    private fun persistJpeg(pending: PendingJpeg) {
        try {
            // CaptureResult and ImageReader callbacks are asynchronous. Pair by
            // SENSOR_TIMESTAMP (Android guarantees equality for one capture),
            // waiting briefly for the result metadata if it has not arrived yet.
            var metadata: CaptureMetadata? = null
            var attempts = 0
            while (metadata == null && attempts < 100) {
                metadata = captureResults.remove(pending.timestampNs)
                if (metadata == null) {
                    Thread.sleep(10L)
                    attempts += 1
                }
            }
            // Reserve the next filename without incrementing the visible counter
            // until the image and its frame-index record have both committed.
            val number = savedFrames.get() + 1
            writer.appendFrame(
                relativePath = "frames/keyframes/frame_${number.toString().padStart(6, '0')}.jpg",
                cameraTimestampNs = pending.timestampNs,
                imageCallbackElapsedRealtimeNs = pending.callbackElapsedRealtimeNs,
                bytes = pending.bytes,
                width = pending.width,
                height = pending.height,
                kind = "keyframe",
                cameraId = cameraId,
                cameraTimestampSource = timestampSource,
                sensorOrientationDegrees = sensorOrientationDegrees,
                jpegOrientationDegrees = 0,
                captureResultAvailable = metadata != null,
                exposureTimeNs = metadata?.exposureTimeNs,
                iso = metadata?.iso,
                focusDistanceDiopters = metadata?.focusDistanceDiopters,
                focalLengthMm = metadata?.focalLengthMm,
                autofocusMode = metadata?.autofocusMode,
                autofocusState = metadata?.autofocusState,
                autoExposureState = metadata?.autoExposureState,
                cropRegion = metadata?.cropRegion
            )
            savedFrames.set(number)
            onFrameSaved(number)
        } catch (failure: Exception) {
            // A frame that cannot be committed is not indexed. The UCP writer
            // never marks an orphan image as a valid frame.
            notifyCaptureError("JPEG was received but could not be committed to UCP: ${failure.message ?: failure.javaClass.simpleName}")
        } finally {
            captureInProgress.set(false)
        }
    }

    /**
     * Store a bounded, low-resolution visual stream. The camera callback only
     * copies the YUV planes; JPEG encoding and file I/O run on the writer thread.
     * Frames are intentionally dropped under back-pressure rather than allowing
     * an unbounded queue to exhaust memory or delay still keyframes.
     */
    private fun onTrackingImageAvailable(reader: ImageReader) {
        val image = try {
            reader.acquireLatestImage()
        } catch (failure: Exception) {
            droppedTrackingFrames.incrementAndGet()
            return
        } ?: return

        val pending = try {
            val timestamp = image.timestamp
            if (timestamp <= 0L) throw IllegalStateException("YUV image has an invalid Camera2 timestamp")
            if (lastTrackingTimestampNs > 0L && timestamp - lastTrackingTimestampNs < 100_000_000L) {
                throttledTrackingFrames.incrementAndGet()
                return
            }
            lastTrackingTimestampNs = timestamp
            if (pendingTrackingFrames.get() >= MAX_PENDING_TRACKING_FRAMES) {
                droppedTrackingFrames.incrementAndGet()
                return
            }
            val nv21 = copyYuv420ToNv21(image)
            pendingTrackingFrames.incrementAndGet()
            PendingTrackingFrame(
                timestampNs = timestamp,
                width = image.width,
                height = image.height,
                nv21 = nv21,
                callbackElapsedRealtimeNs = SystemClock.elapsedRealtimeNanos()
            )
        } catch (failure: Exception) {
            droppedTrackingFrames.incrementAndGet()
            notifyCaptureError("Tracking frame conversion failed: ${failure.message ?: failure.javaClass.simpleName}")
            null
        } finally {
            image.close()
        } ?: return

        try {
            writeExecutor.execute { persistTrackingFrame(pending) }
        } catch (failure: Exception) {
            pendingTrackingFrames.decrementAndGet()
            droppedTrackingFrames.incrementAndGet()
            notifyCaptureError("Could not queue tracking frame: ${failure.message ?: failure.javaClass.simpleName}")
        }
    }

    private fun copyYuv420ToNv21(image: Image): ByteArray {
        val width = image.width
        val height = image.height
        require(width > 0 && height > 0 && width % 2 == 0 && height % 2 == 0) {
            "YUV_420_888 requires positive even image dimensions"
        }
        require(image.planes.size == 3) { "YUV_420_888 must expose Y, U and V planes" }
        val ySize = width * height
        val chromaSize = (width / 2) * (height / 2)
        val output = ByteArray(ySize + 2 * chromaSize)
        copyPlane(image.planes[0], width, height, output, 0, 1)
        val uPlane = image.planes[1]
        val vPlane = image.planes[2]
        val uBuffer = uPlane.buffer.duplicate()
        val vBuffer = vPlane.buffer.duplicate()
        val uBase = uBuffer.position()
        val vBase = vBuffer.position()
        var destination = ySize
        for (row in 0 until height / 2) {
            for (column in 0 until width / 2) {
                val vIndex = vBase + row * vPlane.rowStride + column * vPlane.pixelStride
                val uIndex = uBase + row * uPlane.rowStride + column * uPlane.pixelStride
                output[destination++] = vBuffer.get(vIndex)
                output[destination++] = uBuffer.get(uIndex)
            }
        }
        return output
    }

    private fun copyPlane(
        plane: Image.Plane,
        width: Int,
        height: Int,
        output: ByteArray,
        outputOffset: Int,
        outputPixelStride: Int
    ) {
        val buffer = plane.buffer.duplicate()
        val base = buffer.position()
        for (row in 0 until height) {
            for (column in 0 until width) {
                val sourceIndex = base + row * plane.rowStride + column * plane.pixelStride
                val destinationIndex = outputOffset + (row * width + column) * outputPixelStride
                output[destinationIndex] = buffer.get(sourceIndex)
            }
        }
    }

    private fun persistTrackingFrame(pending: PendingTrackingFrame) {
        try {
            if (StatFs(context.filesDir.absolutePath).availableBytes < MIN_FREE_CAPTURE_BYTES) {
                droppedTrackingFrames.incrementAndGet()
                return
            }
            val output = ByteArrayOutputStream()
            val image = YuvImage(pending.nv21, ImageFormat.NV21, pending.width, pending.height, null)
            check(image.compressToJpeg(Rect(0, 0, pending.width, pending.height), TRACKING_JPEG_QUALITY, output)) {
                "YuvImage refused to compress the tracking frame"
            }
            val number = savedTrackingFrames.get() + 1
            writer.appendFrame(
                relativePath = "frames/tracking/frame_${number.toString().padStart(6, '0')}.jpg",
                cameraTimestampNs = pending.timestampNs,
                imageCallbackElapsedRealtimeNs = pending.callbackElapsedRealtimeNs,
                bytes = output.toByteArray(),
                width = pending.width,
                height = pending.height,
                kind = "tracking",
                cameraId = cameraId,
                cameraTimestampSource = timestampSource,
                sensorOrientationDegrees = sensorOrientationDegrees,
                jpegOrientationDegrees = 0,
                captureResultAvailable = false
            )
            savedTrackingFrames.set(number)
        } catch (failure: Exception) {
            droppedTrackingFrames.incrementAndGet()
            notifyCaptureError("Tracking frame was dropped: ${failure.message ?: failure.javaClass.simpleName}")
        } finally {
            pendingTrackingFrames.decrementAndGet()
        }
    }

    /** Stop acquisition, drain queued image writes, then release Camera2 resources. */
    @Synchronized
    fun closeAndDrain(timeoutSeconds: Long = 20L) {
        if (!opened && cameraThread == null && closing) return
        closing = true
        var closeFailure: String? = null
        // A still capture is an asynchronous Camera2 request followed by an
        // ImageReader callback and a disk commit. Give that operation time to
        // finish before abortCaptures(), otherwise Stop can discard the last
        // requested keyframe. The lifecycle thread is not the camera callback thread.
        val captureDeadline = SystemClock.elapsedRealtime() + timeoutSeconds * 1000L
        while (captureInProgress.get() && SystemClock.elapsedRealtime() < captureDeadline) {
            Thread.sleep(25L)
        }
        if (captureInProgress.get()) {
            closeFailure = "Timed out waiting for the outstanding still capture to be committed"
        }
        val handler = cameraHandler
        if (handler != null) {
            val latch = CountDownLatch(1)
            handler.post {
                runCatching { captureSession?.stopRepeating() }
                runCatching { captureSession?.abortCaptures() }
                runCatching { captureSession?.close() }
                captureSession = null
                runCatching { cameraDevice?.close() }
                cameraDevice = null
                latch.countDown()
            }
            if (!latch.await(timeoutSeconds, TimeUnit.SECONDS)) closeFailure = closeFailure ?: "Timed out while closing Camera2 resources"
            val barrier = CountDownLatch(1)
            handler.post { barrier.countDown() }
            if (!barrier.await(timeoutSeconds, TimeUnit.SECONDS)) closeFailure = closeFailure ?: "Timed out draining Camera2 callbacks"
        }
        runCatching { imageReader?.setOnImageAvailableListener(null, null) }
        runCatching { imageReader?.close() }
        imageReader = null
        runCatching { trackingReader?.setOnImageAvailableListener(null, null) }
        runCatching { trackingReader?.close() }
        trackingReader = null
        runCatching { previewSurface?.release() }
        previewSurface = null
        writeExecutor.shutdown()
        val writesDrained = writeExecutor.awaitTermination(timeoutSeconds, TimeUnit.SECONDS)
        if (!writesDrained) {
            writeExecutor.shutdownNow()
            closeFailure = closeFailure ?: "Timed out waiting for image writes to finish"
        }
        // Persist tracking counters only after every accepted YUV frame has
        // either been committed or counted as dropped.
        runCatching {
            writer.updateProvisionalTrackingStatus(
                configured = trackingConfigured,
                reason = if (trackingConfigured) null else trackingUnavailableReason,
                width = trackingSize?.width,
                height = trackingSize?.height,
                requestedFps = if (trackingConfigured) TARGET_TRACKING_FPS else null,
                droppedFrames = droppedTrackingFrames.get(),
                throttledFrames = throttledTrackingFrames.get()
            )
        }.onFailure { failure ->
            closeFailure = closeFailure ?: "Could not persist tracking status: ${failure.message}"
        }
        cameraThread?.quitSafely()
        cameraThread?.join()
        cameraThread = null
        cameraHandler = null
        captureResults.clear()
        opened = false
        if (closeFailure != null) {
            throw IllegalStateException("Camera shutdown was not clean: $closeFailure; session must remain incomplete")
        }
    }

    fun isCapturePending(): Boolean = captureInProgress.get()

    fun selectedStillSize(): Size? = stillSize

    fun trackingStatus(): Map<String, Any?> = mapOf(
        "configured" to trackingConfigured,
        "width" to trackingSize?.width,
        "height" to trackingSize?.height,
        "requested_fps" to if (trackingConfigured) TARGET_TRACKING_FPS else null,
        "saved_frames" to savedTrackingFrames.get(),
        "dropped_frames" to droppedTrackingFrames.get(),
        "throttled_frames" to throttledTrackingFrames.get(),
        "reason" to trackingUnavailableReason
    )

    fun timestampSourceName(): String = timestampSource

    private fun notifyCaptureError(message: String) {
        runCatching { onCaptureError(message) }
    }

    private fun cleanupOpenFailure() {
        runCatching { imageReader?.setOnImageAvailableListener(null, null) }
        runCatching { imageReader?.close() }
        imageReader = null
        runCatching { trackingReader?.setOnImageAvailableListener(null, null) }
        runCatching { trackingReader?.close() }
        trackingReader = null
        runCatching { previewSurface?.release() }
        previewSurface = null
        runCatching { cameraDevice?.close() }
        cameraDevice = null
        cameraThread?.quitSafely()
        cameraThread?.join()
        cameraThread = null
        cameraHandler = null
    }
}
