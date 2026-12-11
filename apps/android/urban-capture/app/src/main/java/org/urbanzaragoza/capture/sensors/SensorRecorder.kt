package org.urbanzaragoza.capture.sensors

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.HandlerThread
import org.urbanzaragoza.capture.ucp.UcpSessionWriter

/** Sensor inventory and raw accelerometer/gyroscope recorder. */
interface SensorRecorder {
    fun enumerateSensors(): List<Map<String, Any?>>
    fun start()
    fun stopAndFlush()
}

/**
 * Records native Android sensor event values and timestamps without axis or
 * unit conversion. The event timestamp is preserved for offline calibration.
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
    private data class RateStats(var firstTimestampNs: Long = -1L, var lastTimestampNs: Long = -1L, var count: Long = 0L)
    private val rateStats = mutableMapOf<Int, RateStats>()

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

        listOf(Sensor.TYPE_ACCELEROMETER, Sensor.TYPE_GYROSCOPE).forEach { sensorType ->
            val key = sensorTypeName(sensorType)
            val sensor = sensorManager.getDefaultSensor(sensorType)
            if (sensor == null) {
                sessionWriter.updateSensorStatus(key, false, "device does not expose this sensor")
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
                    true,
                    null,
                    name = sensor.name,
                    vendor = sensor.vendor,
                    version = sensor.version,
                    minDelayUs = sensor.minDelay
                )
            } else {
                sessionWriter.updateSensorStatus(key, false, "SensorManager rejected listener registration",
                    sensor.name, sensor.vendor, sensor.version, sensor.minDelay)
            }
        }
        running = true
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (!running || event.values.size < 3) return
        val type = when (event.sensor.type) {
            Sensor.TYPE_ACCELEROMETER -> "accelerometer"
            Sensor.TYPE_GYROSCOPE -> "gyroscope"
            else -> return
        }
        val stats = rateStats[event.sensor.type] ?: return
        if (stats.firstTimestampNs < 0L) stats.firstTimestampNs = event.timestamp
        stats.lastTimestampNs = event.timestamp
        stats.count += 1
        val unit = if (type == "accelerometer") "m/s^2" else "rad/s"
        sessionWriter.appendImuSample(
            sensorType = type,
            sensorId = "${event.sensor.vendor}:${event.sensor.name}:${event.sensor.version}",
            timestampNs = event.timestamp,
            accuracy = event.accuracy,
            x = event.values[0],
            y = event.values[1],
            z = event.values[2],
            unit = unit
        )
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {
        // Per-sample accuracy is stored in imu.csv; no separate event is needed.
    }

    @Synchronized
    override fun stopAndFlush() {
        if (!running) return
        sensorManager.unregisterListener(this)
        running = false
        workerThread?.quitSafely()
        workerThread?.join()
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
                measuredRateHz = measuredRate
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
        Sensor.TYPE_GYROSCOPE -> "gyroscope"
        Sensor.TYPE_MAGNETIC_FIELD -> "magnetometer"
        Sensor.TYPE_PRESSURE -> "barometer"
        else -> "sensor_$type"
    }
}
