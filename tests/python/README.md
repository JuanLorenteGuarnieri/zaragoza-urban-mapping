# Python tests

Run the suite from the repository root:

```bash
python -m unittest discover -s tests/python -v
```

The tests cover UCP session lifecycle and validation, local PNOA inventory and
auditing, and versioned UrbanMap release packaging. Tile and image bytes used
by tests are synthetic; these tests verify data-contract mechanics, not real
LAS/LAZ decoding, camera image quality or photogrammetric accuracy.
