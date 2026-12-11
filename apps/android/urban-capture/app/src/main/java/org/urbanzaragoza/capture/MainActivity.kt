package org.urbanzaragoza.capture

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.urbanzaragoza.capture.device.DeviceProfileProbe
import org.json.JSONObject
import java.io.OutputStreamWriter

/** Device capability inventory screen; this is not yet the camera capture UI. */
class MainActivity : Activity() {
    companion object {
        private const val CAMERA_PERMISSION_REQUEST = 1001
        private const val CREATE_PROFILE_REQUEST = 1002
    }

    private lateinit var reportView: TextView
    private var profileJson: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 24, 24, 24)
        }
        val title = TextView(this).apply {
            text = "UrbanCapture — Device profile"
            textSize = 21f
        }
        val description = TextView(this).apply {
            text = "Offline capability inventory for Camera2 and Android sensors. " +
                "This reports advertised capabilities; actual frame rates, timestamps and calibration still need measurement."
            textSize = 14f
            setPadding(0, 12, 0, 12)
        }
        val refreshButton = Button(this).apply {
            text = "Generate / refresh device profile"
            setOnClickListener { generateProfile() }
        }
        val exportButton = Button(this).apply {
            text = "Export JSON report"
            setOnClickListener { exportProfile() }
        }
        reportView = TextView(this).apply {
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
            text = "Press Generate to inspect the available cameras and sensors."
        }
        layout.addView(title)
        layout.addView(description)
        layout.addView(refreshButton)
        layout.addView(exportButton)
        layout.addView(ScrollView(this).apply { addView(reportView) },
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(layout)

        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            generateProfile()
        } else {
            requestPermissions(arrayOf(Manifest.permission.CAMERA), CAMERA_PERMISSION_REQUEST)
            reportView.text = "Camera permission is required to enumerate Camera2 characteristics."
        }
    }

    private fun generateProfile() {
        try {
            val profile = DeviceProfileProbe(this).collect()
            profileJson = profile.toString(2) + "\n"
            val localFile = java.io.File(filesDir, "device_profile.json")
            localFile.writeText(profileJson!!, Charsets.UTF_8)
            reportView.text = profile.toString(2)
            Toast.makeText(this, "Profile saved locally: ${localFile.name}", Toast.LENGTH_SHORT).show()
        } catch (exception: Exception) {
            reportView.text = "Device profile failed: ${exception.javaClass.simpleName}: ${exception.message}"
        }
    }

    private fun exportProfile() {
        val report = profileJson
        if (report == null) {
            generateProfile()
        }
        if (profileJson == null) return
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/json"
            putExtra(Intent.EXTRA_TITLE, "urban_capture_device_profile.json")
        }
        startActivityForResult(intent, CREATE_PROFILE_REQUEST)
    }

    @Deprecated("Deprecated in Android API; retained for a minimal SDK-only implementation")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == CREATE_PROFILE_REQUEST && resultCode == RESULT_OK) {
            val uri: Uri = data?.data ?: return
            try {
                contentResolver.openOutputStream(uri)?.use { stream ->
                    OutputStreamWriter(stream, Charsets.UTF_8).use { writer ->
                        writer.write(profileJson ?: "{}")
                    }
                } ?: throw IllegalStateException("Could not open selected output URI")
                Toast.makeText(this, "Device profile exported", Toast.LENGTH_LONG).show()
            } catch (exception: Exception) {
                Toast.makeText(this, "Export failed: ${exception.message}", Toast.LENGTH_LONG).show()
            }
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == CAMERA_PERMISSION_REQUEST) {
            if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                generateProfile()
            } else {
                reportView.text = "Camera permission denied. Sensor inventory requires no camera permission, " +
                    "but this screen currently waits for permission before generating the combined report."
            }
        }
    }
}
