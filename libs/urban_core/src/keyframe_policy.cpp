#include "urban/capture/keyframe_policy.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <utility>

namespace urban::capture {
namespace {

double clamp01(const double value) {
    return std::clamp(value, 0.0, 1.0);
}

bool finite(const double value) {
    return std::isfinite(value);
}

double overlap_score(const double overlap, const KeyframePolicyConfig& config) {
    if (overlap < config.minimum_overlap_ratio || overlap > config.maximum_overlap_ratio) {
        return 0.0;
    }
    if (overlap < config.preferred_overlap_min) {
        const double range = config.preferred_overlap_min - config.minimum_overlap_ratio;
        return range > 0.0 ? clamp01((overlap - config.minimum_overlap_ratio) / range) : 1.0;
    }
    if (overlap <= config.preferred_overlap_max) {
        return 1.0;
    }
    const double range = config.maximum_overlap_ratio - config.preferred_overlap_max;
    return range > 0.0 ? clamp01((config.maximum_overlap_ratio - overlap) / range) : 1.0;
}

} // namespace

KeyframePolicy::KeyframePolicy(KeyframePolicyConfig config) : config_(std::move(config)) {
    const double thresholds[] = {
        config_.minimum_baseline_m, config_.ideal_baseline_m,
        config_.minimum_parallax_px, config_.ideal_parallax_px,
        config_.minimum_overlap_ratio, config_.preferred_overlap_min,
        config_.preferred_overlap_max, config_.maximum_overlap_ratio,
        config_.minimum_sharpness_score, config_.minimum_exposure_score,
        config_.minimum_tracking_confidence, config_.acceptance_threshold
    };
    for (const double threshold : thresholds) {
        if (!finite(threshold)) {
            throw std::invalid_argument("Keyframe policy thresholds must be finite");
        }
    }
    if (config_.minimum_baseline_m < 0.0 ||
        config_.ideal_baseline_m <= config_.minimum_baseline_m ||
        config_.minimum_parallax_px < 0.0 ||
        config_.ideal_parallax_px <= config_.minimum_parallax_px ||
        config_.minimum_overlap_ratio < 0.0 ||
        config_.preferred_overlap_min < config_.minimum_overlap_ratio ||
        config_.preferred_overlap_max < config_.preferred_overlap_min ||
        config_.maximum_overlap_ratio <= config_.preferred_overlap_max ||
        config_.maximum_overlap_ratio > 1.0 ||
        config_.minimum_sharpness_score < 0.0 || config_.minimum_sharpness_score > 1.0 ||
        config_.minimum_exposure_score < 0.0 || config_.minimum_exposure_score > 1.0 ||
        config_.minimum_tracking_confidence < 0.0 || config_.minimum_tracking_confidence > 1.0 ||
        config_.acceptance_threshold < 0.0 || config_.acceptance_threshold > 1.0) {
        throw std::invalid_argument("Invalid keyframe policy thresholds");
    }

    const double total_weight = config_.baseline_weight + config_.parallax_weight +
        config_.overlap_weight + config_.image_quality_weight +
        config_.tracking_weight + config_.novelty_weight;
    if (!finite(total_weight) || total_weight <= 0.0) {
        throw std::invalid_argument("Keyframe policy weights must sum to a positive finite value");
    }
    const double weights[] = {config_.baseline_weight, config_.parallax_weight,
        config_.overlap_weight, config_.image_quality_weight,
        config_.tracking_weight, config_.novelty_weight};
    for (const double weight : weights) {
        if (!finite(weight) || weight < 0.0) {
            throw std::invalid_argument("Keyframe policy weights must be finite and non-negative");
        }
    }
}

KeyframeDecision KeyframePolicy::evaluate(const KeyframeCandidateMetrics& metrics) const {
    KeyframeDecision decision;

    const double values[] = {metrics.baseline_m, metrics.median_parallax_px,
        metrics.overlap_ratio, metrics.sharpness_score, metrics.exposure_score,
        metrics.tracking_confidence, metrics.novelty_score};
    for (const double value : values) {
        if (!finite(value)) {
            decision.reasons.emplace_back("rejected_non_finite_metric");
            return decision;
        }
    }
    if (metrics.baseline_m < 0.0 || metrics.median_parallax_px < 0.0 ||
        metrics.overlap_ratio < 0.0 || metrics.overlap_ratio > 1.0 ||
        metrics.sharpness_score < 0.0 || metrics.sharpness_score > 1.0 ||
        metrics.exposure_score < 0.0 || metrics.exposure_score > 1.0 ||
        metrics.tracking_confidence < 0.0 || metrics.tracking_confidence > 1.0 ||
        metrics.novelty_score < 0.0 || metrics.novelty_score > 1.0) {
        decision.reasons.emplace_back("rejected_metric_out_of_range");
        return decision;
    }
    if (metrics.hard_quality_rejection) {
        decision.reasons.emplace_back("rejected_external_quality_gate");
        return decision;
    }
    if (metrics.sharpness_score < config_.minimum_sharpness_score) {
        decision.reasons.emplace_back("rejected_blurry_frame");
        return decision;
    }
    if (metrics.exposure_score < config_.minimum_exposure_score) {
        decision.reasons.emplace_back("rejected_poor_exposure");
        return decision;
    }
    if (metrics.tracking_confidence < config_.minimum_tracking_confidence) {
        decision.reasons.emplace_back("rejected_low_tracking_confidence");
        return decision;
    }
    if (metrics.overlap_ratio < config_.minimum_overlap_ratio ||
        metrics.overlap_ratio > config_.maximum_overlap_ratio) {
        decision.reasons.emplace_back("rejected_overlap_outside_safe_range");
        return decision;
    }
    if (metrics.baseline_m < config_.minimum_baseline_m &&
        metrics.median_parallax_px < config_.minimum_parallax_px) {
        decision.reasons.emplace_back("rejected_insufficient_viewpoint_change");
        return decision;
    }

    const double baseline = clamp01(metrics.baseline_m / config_.ideal_baseline_m);
    const double parallax = clamp01(metrics.median_parallax_px / config_.ideal_parallax_px);
    const double overlap = overlap_score(metrics.overlap_ratio, config_);
    const double image_quality = 0.5 * metrics.sharpness_score + 0.5 * metrics.exposure_score;

    const double weighted_sum =
        config_.baseline_weight * baseline +
        config_.parallax_weight * parallax +
        config_.overlap_weight * overlap +
        config_.image_quality_weight * image_quality +
        config_.tracking_weight * metrics.tracking_confidence +
        config_.novelty_weight * metrics.novelty_score;
    const double total_weight = config_.baseline_weight + config_.parallax_weight +
        config_.overlap_weight + config_.image_quality_weight +
        config_.tracking_weight + config_.novelty_weight;

    decision.normalized_score = clamp01(weighted_sum / total_weight);
    decision.accept = decision.normalized_score >= config_.acceptance_threshold;
    decision.reasons.emplace_back(decision.accept ? "accepted_score_threshold" : "rejected_score_below_threshold");
    if (baseline >= 0.99) decision.reasons.emplace_back("sufficient_baseline");
    if (parallax >= 0.99) decision.reasons.emplace_back("sufficient_parallax");
    if (overlap >= 0.99) decision.reasons.emplace_back("preferred_overlap");
    if (metrics.novelty_score >= 0.75) decision.reasons.emplace_back("high_scene_novelty");
    return decision;
}

} // namespace urban::capture
