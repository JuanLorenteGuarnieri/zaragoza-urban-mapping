# 07 — Keyframe selection design

## Goal

Select images that improve geometric observability and reconstruction coverage while limiting redundant storage and processing. The selection objective is not simply “one image every N metres”.

## Candidate signals

- `baseline`: translation of the camera centre relative to recent accepted keyframes;
- `parallax`: robust distribution of feature displacement/depth-sensitive motion;
- `overlap`: estimated common field of view or matched-feature ratio;
- `quality`: blur, exposure/clipping, noise and resolution;
- `tracking_confidence`: feature count, inlier ratio, pose covariance and tracker state;
- `novelty`: new facade region, viewpoint, corner or previously unseen surface;
- `coverage_gap`: whether the candidate contributes to an under-observed surface.

## Conceptual score

`S = wb * S_baseline + wp * S_parallax + wo * S_overlap + wq * S_quality + wn * S_novelty + wc * S_coverage`

Normalize terms and define rejection gates separately. Do not let a weighted sum rescue a frame that is critically blurred or whose pose is unreliable.

## Required safeguards

- Hysteresis/minimum time between accepted keyframes to prevent bursts.
- Maximum time/distance gap to avoid loss of track during long corridors.
- Forced keyframe triggers at structural events.
- Exposure/focus stability monitoring.
- A fallback mode when VIO confidence drops.
- Record why a frame was selected or rejected.
- Preserve enough non-keyframe observations for reprocessing and failure diagnosis.

## Evaluation protocol

Build a labelled dataset of walks containing varied facades, glass, repeated windows, occlusions, shadows, fast motion and low light. Compare policies using:
- keyframes per metre and bytes per metre;
- feature track survival;
- reconstruction completeness;
- reprojection error and depth consistency;
- surface coverage and mesh completeness;
- trajectory drift and failure rate;
- manual review effort.

Evaluate the downstream result, not only the score distribution. Keep the scoring configuration and software revision in the UCP.
