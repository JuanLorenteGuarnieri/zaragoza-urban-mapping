package org.urbanzaragoza.capture.keyframes

import kotlin.math.max
import kotlin.math.min

/**
 * On-device candidate scoring policy. This class consumes metrics calculated by
 * the vision pipeline; it deliberately does not pretend to calculate optical
 * flow, image sharpness or parallax itself.
 *
 * Defaults mirror the workstation C++ KeyframePolicy. They are experimental
 * starting values and must be tuned with captures from the target device.
 */
class KeyframeSelector(
    private val config: Config = Config()
) {
    data class Config(
        val minimumBaselineMetres: Double = 0.15,
        val idealBaselineMetres: Double = 0.80,
        val minimumParallaxPixels: Double = 1.5,
        val idealParallaxPixels: Double = 12.0,
        val minimumOverlapRatio: Double = 0.25,
        val preferredOverlapMin: Double = 0.65,
        val preferredOverlapMax: Double = 0.85,
        val maximumOverlapRatio: Double = 0.98,
        val minimumSharpnessScore: Double = 0.15,
        val minimumExposureScore: Double = 0.15,
        val minimumTrackingConfidence: Double = 0.20,
        val acceptanceThreshold: Double = 0.52,
        val baselineWeight: Double = 0.18,
        val parallaxWeight: Double = 0.18,
        val overlapWeight: Double = 0.15,
        val imageQualityWeight: Double = 0.18,
        val trackingWeight: Double = 0.16,
        val noveltyWeight: Double = 0.15
    )

    data class Metrics(
        val baselineMetres: Double?,
        val medianParallaxPixels: Double?,
        val overlapRatio: Double?,
        val sharpnessScore: Double?,
        val exposureScore: Double?,
        val trackingConfidence: Double?,
        val novelty: Double?,
        val hardQualityRejection: Boolean = false
    )

    data class Decision(
        val accepted: Boolean,
        val score: Double?,
        val reasons: List<String>
    )

    init {
        val thresholds = listOf(
            config.minimumBaselineMetres, config.idealBaselineMetres,
            config.minimumParallaxPixels, config.idealParallaxPixels,
            config.minimumOverlapRatio, config.preferredOverlapMin,
            config.preferredOverlapMax, config.maximumOverlapRatio,
            config.minimumSharpnessScore, config.minimumExposureScore,
            config.minimumTrackingConfidence, config.acceptanceThreshold
        )
        require(thresholds.all { it.isFinite() }) { "Keyframe thresholds must be finite" }
        require(config.minimumBaselineMetres >= 0.0 &&
            config.idealBaselineMetres > config.minimumBaselineMetres)
        require(config.minimumParallaxPixels >= 0.0 &&
            config.idealParallaxPixels > config.minimumParallaxPixels)
        require(config.minimumOverlapRatio >= 0.0 &&
            config.preferredOverlapMin >= config.minimumOverlapRatio &&
            config.preferredOverlapMax >= config.preferredOverlapMin &&
            config.maximumOverlapRatio > config.preferredOverlapMax &&
            config.maximumOverlapRatio <= 1.0)
        require(listOf(
            config.minimumSharpnessScore, config.minimumExposureScore,
            config.minimumTrackingConfidence, config.acceptanceThreshold
        ).all { it in 0.0..1.0 })

        val weights = weights()
        require(weights.all { it.isFinite() && it >= 0.0 } && weights.sum().isFinite() && weights.sum() > 0.0) {
            "Keyframe weights must be finite, non-negative and have a positive sum"
        }
    }

    /**
     * Evaluate one candidate. A forced event (e.g. entering a junction) may
     * override viewpoint-change/score thresholds, but never blur, exposure,
     * overlap safety or tracking-confidence rejection.
     */
    fun evaluate(metrics: Metrics, forcedCaptureReason: String? = null): Decision {
        val values = listOf(
            metrics.baselineMetres,
            metrics.medianParallaxPixels,
            metrics.overlapRatio,
            metrics.sharpnessScore,
            metrics.exposureScore,
            metrics.trackingConfidence,
            metrics.novelty
        )
        if (values.any { it == null }) {
            return Decision(false, null, listOf("rejected_missing_metric"))
        }

        val baseline = metrics.baselineMetres!!
        val parallax = metrics.medianParallaxPixels!!
        val overlap = metrics.overlapRatio!!
        val sharpness = metrics.sharpnessScore!!
        val exposure = metrics.exposureScore!!
        val tracking = metrics.trackingConfidence!!
        val novelty = metrics.novelty!!
        val numericValues = listOf(baseline, parallax, overlap, sharpness, exposure, tracking, novelty)

        if (numericValues.any { !it.isFinite() }) {
            return Decision(false, null, listOf("rejected_non_finite_metric"))
        }
        if (baseline < 0.0 || parallax < 0.0 || overlap !in 0.0..1.0 ||
            sharpness !in 0.0..1.0 || exposure !in 0.0..1.0 ||
            tracking !in 0.0..1.0 || novelty !in 0.0..1.0) {
            return Decision(false, null, listOf("rejected_metric_out_of_range"))
        }
        if (metrics.hardQualityRejection) {
            return Decision(false, null, listOf("rejected_external_quality_gate"))
        }
        if (sharpness < config.minimumSharpnessScore) {
            return Decision(false, null, listOf("rejected_blurry_frame"))
        }
        if (exposure < config.minimumExposureScore) {
            return Decision(false, null, listOf("rejected_poor_exposure"))
        }
        if (tracking < config.minimumTrackingConfidence) {
            return Decision(false, null, listOf("rejected_low_tracking_confidence"))
        }
        if (overlap < config.minimumOverlapRatio || overlap > config.maximumOverlapRatio) {
            return Decision(false, null, listOf("rejected_overlap_outside_safe_range"))
        }

        val forced = !forcedCaptureReason.isNullOrBlank()
        if (!forced && baseline < config.minimumBaselineMetres &&
            parallax < config.minimumParallaxPixels) {
            return Decision(false, null, listOf("rejected_insufficient_viewpoint_change"))
        }

        val baselineScore = clamp01(baseline / config.idealBaselineMetres)
        val parallaxScore = clamp01(parallax / config.idealParallaxPixels)
        val overlapScore = overlapScore(overlap)
        val imageQualityScore = 0.5 * sharpness + 0.5 * exposure
        val weightedSum =
            config.baselineWeight * baselineScore +
            config.parallaxWeight * parallaxScore +
            config.overlapWeight * overlapScore +
            config.imageQualityWeight * imageQualityScore +
            config.trackingWeight * tracking +
            config.noveltyWeight * novelty
        val score = clamp01(weightedSum / weights().sum())
        val accepted = forced || score >= config.acceptanceThreshold
        val reasons = mutableListOf(
            when {
                forced -> "accepted_forced_capture"
                accepted -> "accepted_score_threshold"
                else -> "rejected_score_below_threshold"
            }
        )
        if (forced) reasons.add("forced_event:${forcedCaptureReason!!.trim()}")
        if (baselineScore >= 0.99) reasons.add("sufficient_baseline")
        if (parallaxScore >= 0.99) reasons.add("sufficient_parallax")
        if (overlapScore >= 0.99) reasons.add("preferred_overlap")
        if (novelty >= 0.75) reasons.add("high_scene_novelty")
        return Decision(accepted, score, reasons)
    }

    private fun overlapScore(value: Double): Double {
        if (value < config.minimumOverlapRatio || value > config.maximumOverlapRatio) return 0.0
        if (value < config.preferredOverlapMin) {
            val range = config.preferredOverlapMin - config.minimumOverlapRatio
            return if (range > 0.0) clamp01((value - config.minimumOverlapRatio) / range) else 1.0
        }
        if (value <= config.preferredOverlapMax) return 1.0
        val range = config.maximumOverlapRatio - config.preferredOverlapMax
        return if (range > 0.0) clamp01((config.maximumOverlapRatio - value) / range) else 1.0
    }

    private fun weights() = listOf(
        config.baselineWeight,
        config.parallaxWeight,
        config.overlapWeight,
        config.imageQualityWeight,
        config.trackingWeight,
        config.noveltyWeight
    )

    private fun clamp01(value: Double): Double = min(1.0, max(0.0, value))
}
