package org.urbanzaragoza.capture.time

/** Pure clock-semantics model for Camera2 SENSOR_TIMESTAMP. */
object CameraTimestampPolicy {
    enum class Source { UNKNOWN, REALTIME }

    data class Semantics(
        val source: Source,
        val clockDomain: String,
        val comparableToElapsedRealtime: Boolean
    )

    /**
     * UNKNOWN timestamps are monotonic within one camera but not cross-sensor
     * comparable. REALTIME shares SystemClock.elapsedRealtimeNanos timebase.
     */
    fun describe(source: Source, cameraId: String): Semantics {
        require(cameraId.isNotBlank()) { "Camera ID must not be blank" }
        return when (source) {
            Source.REALTIME -> Semantics(
                source = Source.REALTIME,
                clockDomain = "android_elapsed_realtime_ns",
                comparableToElapsedRealtime = true
            )
            Source.UNKNOWN -> Semantics(
                source = Source.UNKNOWN,
                clockDomain = "camera2_unknown:$cameraId",
                comparableToElapsedRealtime = false
            )
        }
    }
}
