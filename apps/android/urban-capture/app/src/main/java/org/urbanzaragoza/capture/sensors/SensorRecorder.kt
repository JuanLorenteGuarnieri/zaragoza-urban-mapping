package org.urbanzaragoza.capture.sensors

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.HandlerThread
import org.urbanzaragoza.capture.ucp.UcpSessionWriter

/** Sensor inventory and raw IMU recorder abstraction. */
interface SensorRecorder {
    fun enumerateSensors(): List<Map<String, Any?>>
    fun start()
    fun stopAndFlush()
}

/**
 * Records calibrated and uncalibrated accelerometer/gyroscope streams.
 * SensorEvent.timestamp is preserved in Android's elapsed-realtime time base;
 * no axis, unit or bias conversion is performed here.
 */
class AndroidSensorRecorder(
    context: Context,
    private val sessionWriter: UcpSessionWriter,
    private val onRecorderError: (String) -> Unit = {}
) : SensorRecorder, SensorEventListener {
    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private var workerThread: HandlerThread? = null
    private var workerHandler: Handler? = null
    private val registeredSensors = mutableMapOf<Int, Sensor>()
    @Volatile private var running = false

    private data class RateStats(
        var firstTimestampNs: Long = -1L,
        var lastTimestampNs: Long = -1L,
        var sampleCount: Long = 0L,
        var monotonicIntervals: Long = 0L,
        var intervalSumNs: Long = 0L,
        var minIntervalNs: Long = Long.MAX_VALUE,
        var maxIntervalNs: Long = 0L,
        var largeGapCount: Long = 0L,
        var outOfOrderCount: Long = 0L
    )

    private val rateStats = mutableMapOf<Int, RateStats>()
    private val requestedPeriodsUs = mutableMapOf<Int, Int>()

    private val requestedTypes = listOf(
        Sensor.TYPE_ACCELEROMETER,
        Sensor.TYPE_ACCELEROMETER_UNCALIBRATED,
        Sensor.TYPE_GYROSCOPE,
        Sensor.TYPE_GYROSCOPE_UNCALIBRATED
    )

    override fun enumerateSensors(): List<Map<String, Any?>> =
        sensorManager.getSensorList(Sensor.TYPE_ALL).map { sensor ->
            mapOf(
                "type" to sensorTypeName(sensor.type),
                "type_id" to sensor.type,
                "name" to sensor.name,
                "vendor" to sensor.vendor,
                "version" to sensor.version,
                "min_delay_us" to sensor.minDelay,
                "max_delay_us" to sensor.maxDelay,
                "maximum_range" to sensor.maximumRange,
                "resolution" to sensor.resolution,
                "power_ma" to sensor.power,
                "reporting_mode" to sensor.reportingMode
            )
        }

    @Synchronized
    override fun start() {
        check(!running) { "Sensor recording is already active" }
        val thread = HandlerThread("UrbanCaptureSensors").apply { start() }
        val handler = Handler(thread.looper)
        workerThread = thread
        workerHandler = handler
        running = true

        try {
            val availableTypes = sensorManager.getSensorList(Sensor.TYPE_ALL).map { it.type }.toSet()
            requestedTypes.forEach { sensorType ->
                val key = sensorTypeName(sensorType)
                if (sensorType !in availableTypes) {
                    sessionWriter.updateSensorStatus(key, false, "device does not expose this sensor")
                    return@forEach
                }
                val sensor = sensorManager.getDefaultSensor(sensorType)
                if (sensor == null) {
                    sessionWriter.updateSensorStatus(key, false, "sensor is listed but no default instance is available")
                    return@forEach
                }

                // Never use SENSOR_DELAY_FASTEST (0 us): on Android 12+ it can
                // require HIGH_SAMPLING_RATE_SENSORS and asks for an unbounded rate.
                // The Vivo profile reports 5,000 us, so this requests at most 200 Hz.
                val requestedPeriodUs = SensorSamplingPolicy.requestedPeriodUs(sensor.minDelay)
                try {
                    val registered = sensorManager.registerListener(
                        this,
                        sensor,
                        requestedPeriodUs,
                        0, // no batching: retain sample arrival order for VIO diagnostics
                        handler
                    )
                    if (registered) {
                        registeredSensors[sensorType] = sensor
                        rateStats[sensorType] = RateStats()
                        requestedPeriodsUs[sensorType] = requestedPeriodUs
                        sessionWriter.updateSensorStatus(
                            key,
                            available = true,
                            reason = null,
                            name = sensor.name,
                            vendor = sensor.vendor,
                            version = sensor.version,
                            minDelayUs = sensor.minDelay,
                            requestedSamplingPeriodUs = requestedPeriodUs,
                            timestampSource = "SensorEvent.timestamp (elapsed realtime since boot)"
                        )
                    } else {
                        sessionWriter.updateSensorStatus(
                            key,
                            available = false,
                            reason = "SensorManager rejected listener registration",
                            name = sensor.name,
                            vendor = sensor.vendor,
                            version = sensor.version,
                            minDelayUs = sensor.minDelay,
                            requestedSamplingPeriodUs = requestedPeriodUs
                        )
                    }
                } catch (failure: RuntimeException) {
                    // A sensor may reject registration independently. Record the
                    // exact reason and continue so a redundant uncalibrated sensor
                    // does not prevent use of its calibrated counterpart.
                    runCatching { sensorManager.unregisterListener(this, sensor) }
                    sessionWriter.updateSensorStatus(
                        key,
                        available = false,
                        reason = "listener registration failed: ${failure.javaClass.simpleName}: ${failure.message}",
                        name = sensor.name,
                        vendor = sensor.vendor,
                        version = sensor.version,
                        minDelayUs = sensor.minDelay,
                        requestedSamplingPeriodUs = requestedPeriodUs
                    )
                }
            }

            val hasAccelerometer = registeredSensors.keys.any {
                it == Sensor.TYPE_ACCELEROMETER || it == Sensor.TYPE_ACCELEROMETER_UNCALIBRATED
            }
            val hasGyroscope = registeredSensors.keys.any {
                it == Sensor.TYPE_GYROSCOPE || it == Sensor.TYPE_GYROSCOPE_UNCALIBRATED
            }
            if (!hasAccelerometer || !hasGyroscope) {
                val missing = buildList {
                    if (!hasAccelerometer) add("accelerometer")
                    if (!hasGyroscope) add("gyroscope")
                }.joinToString(" and ")
                throw IllegalStateException("Could not register a usable $missing stream")
            }
        } catch (failure: Exception) {
            // startSensors() may fail after some listeners have registered.
            // Roll them all back here because the lifecycle controller only
            // marks the sensor source as started after this method returns.
            runCatching { stopAndFlush() }
            throw failure
        }
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (!running || event.values.size < 3) return
        val type = sensorTypeName(event.sensor.type)
        if (type !in setOf(
                "accelerometer", "gyroscope", "accelerometer_uncalibrated", "gyroscope_uncalibrated"
            )) return
        val stats = rateStats[event.sensor.type] ?: return
        val timestamp = event.timestamp
        if (stats.sampleCount == 0L) {
            stats.firstTimestampNs = timestamp
            stats.lastTimestampNs = timestamp
        } else if (timestamp > stats.lastTimestampNs) {
            val interval = timestamp - stats.lastTimestampNs
            stats.monotonicIntervals += 1
            stats.intervalSumNs += interval
            stats.minIntervalNs = minOf(stats.minIntervalNs, interval)
            stats.maxIntervalNs = maxOf(stats.maxIntervalNs, interval)
            val requestedPeriodNs = (requestedPeriodsUs[event.sensor.type] ?: 5_000).toLong() * 1_000L
            if (interval > requestedPeriodNs * 3L) stats.largeGapCount += 1
            stats.lastTimestampNs = timestamp
        } else {
            stats.outOfOrderCount += 1
        }
        stats.sampleCount += 1

        val isAccelerometer = type.startsWith("accelerometer")
        val isUncalibrated = type.endsWith("uncalibrated")
        try {
            sessionWriter.appendImuSample(
                sensorType = type,
                sensorId = "${event.sensor.vendor}:${event.sensor.name}:${event.sensor.version}",
                timestampNs = timestamp,
                accuracy = event.accuracy,
                x = event.values[0],
                y = event.values[1],
                z = event.values[2],
                unit = if (isAccelerometer) "m/s^2" else "rad/s",
                biasX = if (isUncalibrated && event.values.size >= 6) event.values[3] else null,
                biasY = if (isUncalibrated && event.values.size >= 6) event.values[4] else null,
                biasZ = if (isUncalibrated && event.values.size >= 6) event.values[5] else null
            )
        } catch (failure: Exception) {
            onRecorderError("IMU sample write failed for $type: ${failure.javaClass.simpleName}: ${failure.message}")
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {
        // Per-sample accuracy is stored in imu.csv.
    }

    @Synchronized
    override fun stopAndFlush() {
        if (!running && workerThread == null) return
        sensorManager.unregisterListener(this)
        workerThread?.quitSafely()
        workerThread?.join()
        running = false

        registeredSensors.forEach { (type, sensor) ->
            val key = sensorTypeName(type)
            val stats = rateStats[type]
            val elapsedNs = if (stats != null && stats.lastTimestampNs > stats.firstTimestampNs) {
                stats.lastTimestampNs - stats.firstTimestampNs
            } else 0L
            val measuredRate = if (stats != null && stats.monotonicIntervals > 0 && elapsedNs > 0L) {
                stats.monotonicIntervals.toDouble() * 1_000_000_000.0 / elapsedNs.toDouble()
            } else null
            val meanInterval = if (stats != null && stats.monotonicIntervals > 0) {
                stats.intervalSumNs.toDouble() / stats.monotonicIntervals.toDouble()
            } else null
            sessionWriter.updateSensorStatus(
                key,
                available = true,
                reason = if ((stats?.sampleCount ?: 0L) > 0L) null else "registered but no samples delivered",
                name = sensor.name,
                vendor = sensor.vendor,
                version = sensor.version,
                minDelayUs = sensor.minDelay,
                requestedSamplingPeriodUs = requestedPeriodsUs[type],
                measuredRateHz = measuredRate,
                sampleCount = stats?.sampleCount,
                firstTimestampNs = stats?.firstTimestampNs?.takeIf { it >= 0L },
                lastTimestampNs = stats?.lastTimestampNs?.takeIf { it >= 0L },
                meanIntervalNs = meanInterval,
                minIntervalNs = stats?.minIntervalNs?.takeIf { it != Long.MAX_VALUE },
                maxIntervalNs = stats?.maxIntervalNs?.takeIf { it > 0L },
                largeGapCount = stats?.largeGapCount,
                outOfOrderCount = stats?.outOfOrderCount,
                timestampSource = "SensorEvent.timestamp (elapsed realtime since boot)"
            )
        }
        workerThread = null
        workerHandler = null
        registeredSensors.clear()
        rateStats.clear()
        requestedPeriodsUs.clear()
        sessionWriter.flushImuStream()
    }

    private fun sensorTypeName(type: Int): String = when (type) {
        Sensor.TYPE_ACCELEROMETER -> "accelerometer"
        Sensor.TYPE_ACCELEROMETER_UNCALIBRATED -> "accelerometer_uncalibrated"
        Sensor.TYPE_GYROSCOPE -> "gyroscope"
        Sensor.TYPE_GYROSCOPE_UNCALIBRATED -> "gyroscope_uncalibrated"
        else -> "sensor_$type"
    }
}
