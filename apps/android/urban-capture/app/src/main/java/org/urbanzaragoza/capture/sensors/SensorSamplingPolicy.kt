package org.urbanzaragoza.capture.sensors

/**
 * Conservative sampling policy for phone IMUs.
 *
 * SENSOR_DELAY_FASTEST is zero microseconds and can request rates above the
 * Android 12+ high-rate threshold. We deliberately cap requests at 200 Hz
 * unless a future, explicitly validated device profile and policy says
 * otherwise. Sensor.minDelay is the hardware-advertised minimum interval.
 */
object SensorSamplingPolicy {
    const val MAX_RATE_WITHOUT_HIGH_RATE_REQUEST_US: Int = 5_000

    /** Return a positive interval no faster than either 200 Hz or the sensor's advertised limit. */
    fun requestedPeriodUs(sensorMinDelayUs: Int): Int {
        val advertisedMinimum = sensorMinDelayUs.takeIf { it > 0 } ?: MAX_RATE_WITHOUT_HIGH_RATE_REQUEST_US
        return maxOf(MAX_RATE_WITHOUT_HIGH_RATE_REQUEST_US, advertisedMinimum)
    }
}
