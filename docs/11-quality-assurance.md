# 11 — Quality assurance and acceptance

## Quality gates

### Capture gate
- Camera stream and sensor streams have monotonic timestamps.
- Calibration matches camera/lens/resolution configuration.
- No unexplained timestamp discontinuities.
- Session closure and checksums pass.
- Sensor dropouts and capture events are reported.

### Trajectory gate
- Tracking failure intervals are identified.
- Scale is plausible and stable.
- Covariance/quality estimates are available or the limitation is explicit.
- Loop closures do not introduce unexplained jumps.
- Georeferencing residuals are measured against independent checkpoints.

### Reconstruction gate
- Reprojection error distribution is reported.
- Depth/point-cloud completeness is assessed.
- Duplicate surfaces, ghosting and scale distortions are reviewed.
- Facade coverage is quantified.
- Geometry is not accepted solely because its texture looks convincing.

### Fusion gate
- Source dates and provenance are known.
- Source layers remain recoverable.
- Conflicts are flagged rather than silently overwritten.
- Alignment residuals are spatially inspected.

### Asset gate
- Mesh bounds and transforms are correct.
- Normals and winding are consistent.
- UVs/textures are valid.
- LOD transitions are acceptable.
- Collision geometry is simplified and tested separately.
- GLB opens in at least one independent viewer/importer.

## Metrics to report

| Area | Metrics |
|---|---|
| Capture | frames/km, keyframes/km, bytes/km, blur rejection rate, sensor dropout |
| Tracking | tracked-feature count, inlier ratio, pose covariance, failure intervals |
| Trajectory | drift, loop-closure residual, checkpoint RMSE/median/P95 |
| SfM | registered image ratio, reprojection error, sparse points/image |
| Dense | points/m² by surface, depth consistency, completeness |
| Mesh | completeness, geometric deviation, texture coverage, triangle count |
| Delivery | tile size, load time, LOD count, update size, checksum failures |

## Independent validation

Do not use the same points both to optimize and to claim accuracy. Hold out independent checkpoints or use a separate measurement campaign. State whether metrics are relative, internally consistent or externally georeferenced.
