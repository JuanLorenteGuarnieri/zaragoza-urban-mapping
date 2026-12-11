package org.urbanzaragoza.capture.camera

/** Camera2 abstraction. No Camera2 session implementation exists yet. */
interface CameraFrameSource {
    data class FrameMetadata(
        val cameraId: String,
        val sensorTimestampNs: Long,
        val timestampSource: String,
        val width: Int,
        val height: Int,
        val exposureTimeNs: Long?,
        val iso: Int?,
        val focusDistanceDiopters: Float?
    )

    fun enumerateCapabilities(): Map<String, Any>
    fun open(configuration: Map<String, Any>)
    fun close()
}
