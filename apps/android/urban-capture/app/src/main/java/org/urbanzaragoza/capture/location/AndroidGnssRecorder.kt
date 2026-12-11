package org.urbanzaragoza.capture.location

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Handler
import android.os.HandlerThread
import org.urbanzaragoza.capture.ucp.UcpSessionWriter

/** Records GPS-provider fixes, retaining both UTC and elapsed-realtime timestamps. */
class AndroidGnssRecorder(
    private val context: Context,
    private val writer: UcpSessionWriter
) : LocationListener {
    private val locationManager = context.getSystemService(Context.LOCATION_SERVICE) as LocationManager
    private var workerThread: HandlerThread? = null
    private var workerHandler: Handler? = null
    private var registered = false
    private var sampleCount = 0L
    private var firstTimestampNs = -1L
    private var lastTimestampNs = -1L

    @Synchronized
    fun start() {
        check(!registered && workerThread == null) { "GNSS recorder is already active" }
        if (context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            writer.updateSensorStatus("gnss", false, "ACCESS_FINE_LOCATION permission not granted")
            return
        }
        if (!locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            writer.updateSensorStatus("gnss", false, "GPS provider is disabled")
            return
        }

        val thread = HandlerThread("UrbanCaptureGnss").apply { start() }
        val handler = Handler(thread.looper)
        workerThread = thread
        workerHandler = handler
        try {
            locationManager.requestLocationUpdates(
                LocationManager.GPS_PROVIDER,
                1000L,
                0f,
                this,
                handler.looper
            )
            registered = true
            writer.updateSensorStatus(
                "gnss",
                available = true,
                reason = "Waiting for first GPS fix; no stale last-known position is copied",
                name = "GPS_PROVIDER",
                vendor = "Android LocationManager",
                timestampSource = "Location.elapsedRealtimeNanos (elapsed realtime since boot)"
            )
        } catch (security: SecurityException) {
            shutdownThread()
            writer.updateSensorStatus("gnss", false, "Location permission revoked: ${security.message}")
        } catch (failure: Exception) {
            shutdownThread()
            writer.updateSensorStatus("gnss", false, "Could not register GPS updates: ${failure.message}")
        }
    }

    override fun onLocationChanged(location: Location) {
        // Location.elapsedRealtimeNanos is the time of the fix, not callback arrival.
        val elapsedNs = location.elapsedRealtimeNanos
        if (elapsedNs <= lastTimestampNs) return
        try {
            writer.appendGnssFix(
                elapsedRealtimeNs = elapsedNs,
                elapsedRealtimeUncertaintyNs = if (android.os.Build.VERSION.SDK_INT >= 29 && location.hasElapsedRealtimeUncertaintyNanos()) {
                    location.elapsedRealtimeUncertaintyNanos
                } else null,
                utcTimeMs = location.time,
                provider = location.provider ?: "unknown",
                latitudeDegrees = location.latitude,
                longitudeDegrees = location.longitude,
                altitudeMeters = if (location.hasAltitude()) location.altitude else null,
                horizontalAccuracyMeters = if (location.hasAccuracy()) location.accuracy else null,
                verticalAccuracyMeters = if (android.os.Build.VERSION.SDK_INT >= 26 && location.hasVerticalAccuracy()) {
                    location.verticalAccuracyMeters
                } else null,
                speedMetersPerSecond = if (location.hasSpeed()) location.speed else null,
                speedAccuracyMetersPerSecond = if (android.os.Build.VERSION.SDK_INT >= 26 && location.hasSpeedAccuracy()) {
                    location.speedAccuracyMetersPerSecond
                } else null,
                bearingDegrees = if (location.hasBearing()) location.bearing else null,
                bearingAccuracyDegrees = if (android.os.Build.VERSION.SDK_INT >= 26 && location.hasBearingAccuracy()) {
                    location.bearingAccuracyDegrees
                } else null,
                isMock = if (android.os.Build.VERSION.SDK_INT >= 31) location.isMock else false
            )
            if (firstTimestampNs < 0L) firstTimestampNs = elapsedNs
            lastTimestampNs = elapsedNs
            sampleCount += 1
        } catch (_: IllegalArgumentException) {
            // A malformed or duplicate provider fix is discarded, never repaired silently.
        }
    }

    override fun onProviderEnabled(provider: String) = Unit

    override fun onProviderDisabled(provider: String) = Unit

    override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) = Unit

    @Synchronized
    fun stopAndFlush() {
        if (!registered && workerThread == null) {
            writer.flushGnssStream()
            return
        }
        if (registered) {
            runCatching { locationManager.removeUpdates(this) }
            registered = false
        }
        workerThread?.quitSafely()
        workerThread?.join()
        workerThread = null
        workerHandler = null
        val measuredRate = if (sampleCount > 1 && lastTimestampNs > firstTimestampNs) {
            (sampleCount - 1).toDouble() * 1_000_000_000.0 / (lastTimestampNs - firstTimestampNs).toDouble()
        } else null
        writer.updateSensorStatus(
            "gnss",
            available = sampleCount > 0,
            reason = if (sampleCount > 0) null else "No GPS fixes were delivered during this capture",
            name = "GPS_PROVIDER",
            vendor = "Android LocationManager",
            measuredRateHz = measuredRate,
            timestampSource = "Location.elapsedRealtimeNanos (elapsed realtime since boot)"
        )
        writer.flushGnssStream()
        sampleCount = 0L
        firstTimestampNs = -1L
        lastTimestampNs = -1L
    }

    private fun shutdownThread() {
        workerThread?.quitSafely()
        workerThread?.join()
        workerThread = null
        workerHandler = null
    }
}
