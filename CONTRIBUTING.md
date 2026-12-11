# Contributing

1. Create or update an ADR for architecture/interface changes.
2. Preserve raw inputs; generated data must go to ignored data directories.
3. Do not commit private capture imagery or large third-party point clouds.
4. Document CRS, vertical datum, time domain and units in every new data contract.
5. Add tests for parsing, coordinate transforms, time handling and failure/recovery paths.
6. Mark stubs and experimental code clearly; do not label an unvalidated estimate as ground truth.
7. Record external dataset provenance, acquisition epoch, license and attribution.
