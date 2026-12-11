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
    private val sessionWriter: UcpSessionWriter
) : SensorRecorder, SensorEventListener {
    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private var workerThread: HandlerThread? = null
    private var workerHandler: Handler? = null
    private val registeredSensors = mutableMapOf<Int, Sensor>()
    @Volatile private var running = false

    private data class RateStats(
        var firstTimestampNs: Long = -1L,
        var lastTimestampNs: Long = -1L,
        var count: Long = 0L
    )
    private val rateStats = mutableMapOf<Int, RateStats>()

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
            val registered = sensorManager.registerListener(
                this,
                sensor,
                SensorManager.SENSOR_DELAY_FASTEST,
                handler
            )
            if (registered) {
                registeredSensors[sensorType] = sensor
                rateStats[sensorType] = RateStats()
                sessionWriter.updateSensorStatus(
                    key,
                    available = true,
                    reason = null,
                    name = sensor.name,
                    vendor = sensor.vendor,
                    version = sensor.version,
                    minDelayUs = sensor.minDelay,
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
                    minDelayUs = sensor.minDelay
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
            // Do not allow the UI to report a usable inertial capture when one
            // of the two essential motion channels failed to register.
            stopAndFlush()
            val missing = buildList {
                if (!hasAccelerometer) add("accelerometer")
                if (!hasGyroscope) add("gyroscope")
            }.joinToString(" and ")
            throw IllegalStateException("Could not register a usable $missing stream")
        }
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (!running || event.values.size < 3) return
        val type = sensorTypeName(event.sensor.type)
        if (type !in setOf(
                "accelerometer", "gyroscope", "accelerometer_uncalibrated", "gyroscope_uncalibrated"
            )) return
        val stats = rateStats[event.sensor.type] ?: return
        if (stats.firstTimestampNs < 0L) stats.firstTimestampNs = event.timestamp
        stats.lastTimestampNs = event.timestamp
        stats.count += 1

        val isAccelerometer = type.startsWith("accelerometer")
        val isUncalibrated = type.endsWith("uncalibrated")
        sessionWriter.appendImuSample(
            sensorType = type,
            sensorId = "${event.sensor.vendor}:${event.sensor.name}:${event.sensor.version}",
            timestampNs = event.timestamp,
            accuracy = event.accuracy,
            x = event.values[0],
            y = event.values[1],
            z = event.values[2],
            unit = if (isAccelerometer) "m/s^2" else "rad/s",
            biasX = if (isUncalibrated && event.values.size >= 6) event.values[3] else null,
            biasY = if (isUncalibrated && event.values.size >= 6) event.values[4] else null,
            biasZ = if (isUncalibrated && event.values.size >= 6) event.values[5] else null
        )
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
            val measuredRate = if (stats != null && stats.count > 1 && stats.lastTimestampNs > stats.firstTimestampNs) {
                (stats.count - 1).toDouble() * 1_000_000_000.0 /
                    (stats.lastTimestampNs - stats.firstTimestampNs).toDouble()
            } else null
            sessionWriter.updateSensorStatus(
                key,
                available = true,
                reason = if ((stats?.count ?: 0L) > 0L) null else "registered but no samples delivered",
                name = sensor.name,
                vendor = sensor.vendor,
                version = sensor.version,
                minDelayUs = sensor.minDelay,
                measuredRateHz = measuredRate,
                timestampSource = "SensorEvent.timestamp (elapsed realtime since boot)"
            )
        }
        workerThread = null
        workerHandler = null
        registeredSensors.clear()
        rateStats.clear()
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
