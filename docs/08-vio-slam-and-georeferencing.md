# 08 — VIO, SLAM and global georeferencing

## Keep three problems separate

1. **Visual-inertial odometry (VIO):** estimates local motion from camera and IMU; drift accumulates.
2. **SLAM/local mapping:** estimates poses and map structure, potentially using loop closures; map consistency depends on the system and session scope.
3. **Global georeferencing:** aligns the local map/trajectory to a declared geographic reference frame using GNSS and/or surveyed/geospatial constraints.

A good VIO result is not automatically a globally accurate city map.

## Candidate research tools

- OpenVINS: candidate for VIO experiments and understanding calibration/timing requirements.
- ORB-SLAM3: candidate visual/inertial SLAM research baseline.
- GTSAM: candidate optimization/factor-graph infrastructure.

These are not interchangeable plug-in modules. Licensing, supported camera/IMU models, Android integration, data ingestion and persistence must be assessed before choosing a production architecture. Record exact versions and build options.

## Global alignment

Use a robust initial alignment from GNSS/known control points where available, then refine using suitable geometric constraints. Smartphone GNSS should be weighted according to its reported and empirically measured uncertainty. Do not use raw phone GNSS as centimetre-accurate control.

## PNOA registration caution

Aerial LiDAR and street-level photogrammetry observe different surfaces. Roofs/terrain may overlap; vertical facades are often missing or sparsely observed in airborne point clouds. Registration should use geometrically compatible subsets and robust initialization. A blind ICP alignment over all points can converge to a plausible but wrong local minimum, especially in repetitive urban geometry.

## Recommended validation

- independent checkpoints not used in optimization;
- residuals split by horizontal and vertical components;
- spatial plots of trajectory residuals and drift;
- repeated traversals and loop-closure consistency;
- alignment stability under removal of individual constraints;
- comparison against known surveyed features where available.

Report median, RMS, 95th percentile and maximum residuals with units and sample count. Do not publish a single accuracy number without describing how it was measured.
