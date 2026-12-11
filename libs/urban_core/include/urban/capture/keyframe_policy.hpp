#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace urban::capture {

struct KeyframeCandidateMetrics {
    double baseline_m{};
    double median_parallax_px{};
    double overlap_ratio{};
    double sharpness_score{};       // Normalized to [0, 1] by the caller.
    double exposure_score{};        // Normalized to [0, 1] by the caller.
    double tracking_confidence{};   // Normalized to [0, 1] by the caller.
    double novelty_score{};         // Normalized to [0, 1] by the caller.
    bool hard_quality_rejection{false};
};

struct KeyframePolicyConfig {
    // These are starting heuristics, not universal capture thresholds. Tune
    // against representative streets and the target device before field use.
    double minimum_baseline_m{0.15};
    double ideal_baseline_m{0.80};
    double minimum_parallax_px{1.5};
    double ideal_parallax_px{12.0};
    double minimum_overlap_ratio{0.25};
    double preferred_overlap_min{0.65};
    double preferred_overlap_max{0.85};
    double maximum_overlap_ratio{0.98};
    double minimum_sharpness_score{0.15};
    double minimum_exposure_score{0.15};
    double minimum_tracking_confidence{0.20};
    double acceptance_threshold{0.52};

    double baseline_weight{0.18};
    double parallax_weight{0.18};
    double overlap_weight{0.15};
    double image_quality_weight{0.18};
    double tracking_weight{0.16};
    double novelty_weight{0.15};
};

struct KeyframeDecision {
    bool accept{false};
    double normalized_score{};
    std::vector<std::string> reasons;
};

class KeyframePolicy {
public:
    explicit KeyframePolicy(KeyframePolicyConfig config = {});
    KeyframeDecision evaluate(const KeyframeCandidateMetrics& metrics) const;

private:
    KeyframePolicyConfig config_;
};

} // namespace urban::capture
