# Schema registry

Schemas use JSON Schema Draft 2020-12. The current development contract is `0.1.0` and may change before `1.0.0`.

- `ucp/manifest.schema.json`: capture session manifest.
- `ucp/frame-index.schema.json`: camera frame index.
- `ucp/sensor-status.schema.json`: advertised/observed sensor availability metadata.
- `map/map-manifest.schema.json`: versioned UrbanMap release manifest, tile-grid conventions and checksum metadata.

The `$id` values use `example.invalid` intentionally; replace them with a stable project namespace before publishing schemas. Run `python scripts/validate_project.py` to validate repository JSON syntax and representative instances against these contracts.
