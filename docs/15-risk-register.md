# 15 — Risk register

| Risk | Impact | Detection | Mitigation |
|---|---|---|---|
| Phone camera timestamp and IMU clocks are misaligned | Poor VIO and distorted geometry | Timestamp offset/drift experiment | Measure clock mapping; calibrate temporal offset; preserve raw stamps |
| Camera intrinsics change with lens/crop/focus | Biased reconstruction | Capability report and reprojection tests | Lock configuration; calibrate each relevant mode |
| Rolling shutter under walking motion | Geometric distortion | Fast-motion calibration sequence | Estimate readout timing; reduce motion; model if needed |
| Phone overheats or drops frames | Incomplete capture | Long-duration profiling | Thermal warnings, adaptive load, explicit gaps |
| GNSS absolute position is poor | Mis-georeferenced map | Independent checkpoints | Robust weighting; do not over-trust GNSS; use control data if available |
| Monocular scale/drift ambiguity | Inconsistent map scale | Known distances and loop tests | IMU, GNSS aiding, constraints and global optimization |
| PNOA and street capture observe different surfaces/epochs | Bad fusion | Layer-by-layer residual/visibility review | Non-destructive layers and date-aware fusion |
| Repetitive facades produce false matches | Incorrect trajectory/mesh | Match visualization and loop consistency | Robust feature filtering, multiple cues and manual review |
| 8 GB GPU memory limits dense processing | Crashes/slow processing | Peak VRAM telemetry | Tile/batch processing and resumable intermediates |
| Data licensing/attribution is lost | Publication restrictions | Release audit | Store source/license metadata at import and export |
| Session corruption after interruption | Lost capture | Crash/recovery tests | Append-only streams, checkpoints, checksums and recovery state |
| Custom formats create lock-in | Hard to inspect/migrate | Format review | Prefer open formats until profiling proves custom encoding necessary |

Review this register after each field experiment and record accepted residual risks.
