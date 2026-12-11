package org.urbanzaragoza.capture.ucp

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.nio.file.Files
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.UUID

/** Summary for a locally stored capture that can be exported or inspected. */
data class LocalSessionSummary(
    val directory: File,
    val sessionId: String,
    val status: String,
    val frameCount: Int,
    val modifiedAtMs: Long,
    val wasRecovered: Boolean
)

/**
 * Startup recovery for sessions left in `recording` state after process death.
 * It never fabricates sensor/image records, never marks a session closed and
 * never claims full integrity verification. It refreshes stream counts and
 * writes a new checksum inventory so the incomplete package is transferable.
 */
class UcpSessionRecovery(context: Context) {
    private val sessionsRoot = File(context.filesDir, "sessions")

    fun recoverAndList(): List<LocalSessionSummary> {
        if (!sessionsRoot.exists()) return emptyList()
        require(sessionsRoot.isDirectory && !Files.isSymbolicLink(sessionsRoot.toPath())) {
            "Session root is not a regular directory"
        }
        val results = mutableListOf<LocalSessionSummary>()
        sessionsRoot.listFiles()?.filter { it.isDirectory && !Files.isSymbolicLink(it.toPath()) }
            ?.sortedByDescending { it.lastModified() }
            ?.forEach { directory ->
                val manifestFile = File(directory, "manifest.json")
                if (!manifestFile.isFile || Files.isSymbolicLink(manifestFile.toPath())) return@forEach
                val manifest = runCatching { JSONObject(manifestFile.readText(Charsets.UTF_8)) }.getOrNull()
                    ?: return@forEach
                val session = manifest.optJSONObject("session") ?: return@forEach
                val originalStatus = session.optString("status", "unknown")
                var recovered = false
                if (originalStatus == "recording") {
                    // Atomic writes use .<target>.<UUID>.tmp names. These files
                    // were never published and must not enter the recovered UCP.
                    removeAbandonedAtomicTemps(directory)
                    sortRecoveredFrameIndex(directory)
                    refreshStreamCounts(directory, manifest)
                    val existingNotes = session.optString("notes", "").trim()
                    session.put("status", "incomplete")
                        .put("closed_utc", JSONObject.NULL)
                        .put("end_monotonic_ns", JSONObject.NULL)
                        .put(
                            "notes",
                            listOf(existingNotes, "Recovered at app startup after capture process ended before normal finalization; end timestamp is unknown.")
                                .filter { it.isNotBlank() }.joinToString(" ").take(1000)
                        )
                    manifest.optJSONObject("integrity")?.put("verified", JSONObject.NULL)
                    writeJsonAtomic(manifestFile, manifest)
                    // The resulting checksums establish file integrity from this
                    // recovery point onward; they do not prove that the capture
                    // process closed cleanly or that all samples were delivered.
                    writeChecksums(directory)
                    recovered = true
                }
                val frameIndex = File(directory, "metadata/frame_index.json")
                val frameCount = runCatching {
                    JSONObject(frameIndex.readText(Charsets.UTF_8)).optJSONArray("frames")?.length() ?: 0
                }.getOrDefault(0)
                results += LocalSessionSummary(
                    directory = directory,
                    sessionId = session.optString("session_id", directory.name),
                    status = session.optString("status", "unknown"),
                    frameCount = frameCount,
                    modifiedAtMs = directory.lastModified(),
                    wasRecovered = recovered
                )
            }
        return results.sortedByDescending { it.modifiedAtMs }
    }

    /** Camera2 JPEG and YUV callbacks may be committed in different orders; normalize at recovery. */
    private fun sortRecoveredFrameIndex(root: File) {
        val indexFile = File(root, "metadata/frame_index.json")
        if (!indexFile.isFile || Files.isSymbolicLink(indexFile.toPath())) return
        val index = JSONObject(indexFile.readText(Charsets.UTF_8))
        val frames = index.optJSONArray("frames") ?: return
        val ordered = (0 until frames.length()).map { frames.getJSONObject(it) }
            .sortedBy { it.optLong("camera_timestamp_ns", Long.MIN_VALUE) }
        var previous = Long.MIN_VALUE
        ordered.forEach { frame ->
            val timestamp = frame.optLong("camera_timestamp_ns", Long.MIN_VALUE)
            require(timestamp > previous && timestamp > 0L) {
                "Recovered frame index has a missing, duplicated or invalid Camera2 timestamp: $timestamp"
            }
            previous = timestamp
        }
        val normalized = org.json.JSONArray()
        ordered.forEach { normalized.put(it) }
        index.put("frames", normalized)
        writeJsonAtomic(indexFile, index)
    }

    private fun refreshStreamCounts(root: File, manifest: JSONObject) {
        val streams = manifest.optJSONObject("streams") ?: JSONObject().also { manifest.put("streams", it) }
        val version = manifest.optString("ucp_version", manifest.optString("schema_version", "0.1.0"))
        val isV02 = version.startsWith("0.2")
        val frameIndex = File(root, "metadata/frame_index.json")
        val frameCount = runCatching {
            JSONObject(frameIndex.readText(Charsets.UTF_8)).optJSONArray("frames")?.length() ?: 0
        }.getOrDefault(0)
        updateStream(
            streams, "frames", frameCount,
            if (frameCount > 0) "metadata/frame_index.json" else null,
            if (isV02) "json-frame-index-v0.2.0" else "json-frame-index-v0.1.0"
        )
        val indexedFrames = runCatching {
            JSONObject(frameIndex.readText(Charsets.UTF_8)).optJSONArray("frames") ?: org.json.JSONArray()
        }.getOrDefault(org.json.JSONArray())
        val trackingCount = (0 until indexedFrames.length()).count { index ->
            indexedFrames.optJSONObject(index)?.optString("kind") in setOf("tracking", "tracking_and_keyframe")
        }
        streams.put("provisional_tracking", JSONObject()
            .put("available", trackingCount > 0)
            .put("path", if (trackingCount > 0) "metadata/frame_index.json" else JSONObject.NULL)
            .put("record_count", trackingCount)
            .put("unavailable_reason", if (trackingCount > 0) JSONObject.NULL else "No committed tracking frames found during recovery")
            .put("format", if (trackingCount > 0) "json-provisional-tracking-frame-index-v0.2.0" else JSONObject.NULL))
        val trackingStatusFile = File(root, "tracking/tracking_status.json")
        if (trackingStatusFile.isFile && !Files.isSymbolicLink(trackingStatusFile.toPath())) {
            val trackingStatus = runCatching { JSONObject(trackingStatusFile.readText(Charsets.UTF_8)) }.getOrNull()
                ?: JSONObject()
            trackingStatus.put("status", if (trackingCount > 0) "recovered_interrupted" else
                if (trackingStatus.optBoolean("configured", false)) "configured_no_samples" else "unavailable")
                .put("recorded_frame_count", trackingCount)
                .put("recovered_after_process_interruption", true)
            writeJsonAtomic(trackingStatusFile, trackingStatus)
        }
        val imuFile = File(root, "sensors/imu.csv")
        val imuCount = countCsvRecords(imuFile)
        updateStream(streams, "imu", imuCount, if (imuCount > 0) "sensors/imu.csv" else null,
            if (isV02) "csv-imu-raw-v0.2.0" else "csv-imu-raw-v0.1.0")
        val gnssFile = File(root, "sensors/gnss.csv")
        val gnssCount = countCsvRecords(gnssFile)
        updateStream(streams, "gnss", gnssCount, if (gnssCount > 0) "sensors/gnss.csv" else null,
            if (isV02) "csv-gnss-raw-v0.2.0" else "csv-gnss-raw-v0.1.0")
    }

    /** Truncate only an incomplete final CSV row; complete rows are never rewritten. */
    private fun countCsvRecords(file: File): Int {
        if (!file.isFile || Files.isSymbolicLink(file.toPath())) return 0
        return runCatching {
            RandomAccessFile(file, "rw").use { stream ->
                val length = stream.length()
                if (length == 0L) return@use 0
                stream.seek(length - 1L)
                if (stream.read() != '\n'.code) {
                    var position = length - 2L
                    var newlinePosition = -1L
                    while (position >= 0L) {
                        stream.seek(position)
                        if (stream.read() == '\n'.code) {
                            newlinePosition = position
                            break
                        }
                        position -= 1L
                    }
                    stream.setLength(newlinePosition + 1L)
                }
                val completeLines = file.useLines { lines -> lines.count().toLong() }
                (completeLines - 1L).coerceAtLeast(0L).coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
            }
        }.getOrDefault(0)
    }

    private fun removeAbandonedAtomicTemps(root: File) {
        val pattern = Regex("^\\..+\\.[0-9a-fA-F-]{36}\\.tmp$")
        root.walkTopDown().forEach { file ->
            if (file.isFile && pattern.matches(file.name)) {
                require(!Files.isSymbolicLink(file.toPath())) {
                    "Symlink found where an abandoned atomic-write temporary file was expected"
                }
                check(file.delete()) { "Could not remove abandoned temporary file: ${file.relativeTo(root)}" }
            }
        }
    }

    private fun updateStream(
        streams: JSONObject,
        key: String,
        count: Int,
        path: String?,
        format: String
    ) {
        streams.put(key, JSONObject()
            .put("available", count > 0)
            .put("path", path ?: JSONObject.NULL)
            .put("record_count", count)
            .put("unavailable_reason", if (count > 0) JSONObject.NULL else "No committed records found during recovery")
            .put("format", if (count > 0) format else JSONObject.NULL))
    }

    private fun writeChecksums(root: File) {
        val checksum = File(root, "checksums.sha256")
        val entries = root.walkTopDown()
            .filter { it.isFile && it.canonicalFile != checksum.canonicalFile }
            .map { file ->
                require(!Files.isSymbolicLink(file.toPath())) { "Symlink found in session: ${file.relativeTo(root)}" }
                file.relativeTo(root).invariantSeparatorsPath to sha256(file)
            }
            .sortedBy { it.first }
            .toList()
        val text = entries.joinToString(separator = "") { (relative, hash) -> "$hash  $relative\n" }
        writeTextAtomic(checksum, text)
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val size = input.read(buffer)
                if (size < 0) break
                digest.update(buffer, 0, size)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun writeJsonAtomic(file: File, json: JSONObject) = writeTextAtomic(file, json.toString(2) + "\n")

    private fun writeTextAtomic(file: File, text: String) {
        val parent = file.parentFile ?: throw IllegalArgumentException("File has no parent directory")
        val temporary = File(parent, ".${file.name}.${UUID.randomUUID()}.tmp")
        try {
            FileOutputStream(temporary).use { output ->
                output.write(text.toByteArray(Charsets.UTF_8))
                output.flush()
                output.fd.sync()
            }
            try {
                Files.move(temporary.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
            } catch (_: AtomicMoveNotSupportedException) {
                Files.move(temporary.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
        } finally {
            if (temporary.exists()) temporary.delete()
        }
    }
}
