import json
import tempfile
import unittest
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from unittest.mock import patch, Mock

from urban_mapping.pnoa_processing import (
    build_preview_pipeline, build_ground_dem_pipeline, build_split_pipeline, run_pdal_pipeline,
)

class PnoaProcessingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.laz"
        self.source.write_bytes(b"synthetic-not-a-real-laz")

    def tearDown(self): self.tmp.cleanup()

    def test_preview_plan_has_voxel_and_explicit_reprojection(self):
        out = self.root / "preview.ply"
        plan = build_preview_pipeline(self.source, out, voxel_size_m=0.25,
                                      target_epsg=25830, source_srs="EPSG:25830",
                                      bounds=(500000,4600000,0,500100,4600100,100))
        stages = plan["pipeline"]
        self.assertEqual(stages[1]["out_srs"], "EPSG:25830")
        self.assertEqual(stages[-2]["cell"], 0.25)
        self.assertEqual(stages[-1]["filename"], str(out))
        self.assertEqual(stages[2]["type"], "filters.crop")

    def test_ground_dem_filters_ground_class(self):
        plan = build_ground_dem_pipeline(self.source, self.root / "ground.tif", ground_class=2)
        self.assertEqual(plan["pipeline"][1]["limits"], "Classification[2:2]")
        self.assertEqual(plan["pipeline"][-1]["output_type"], "min")

    def test_split_requires_pattern(self):
        with self.assertRaises(ValueError):
            build_split_pipeline(self.source, self.root / "tile.laz")
        plan = build_split_pipeline(self.source, self.root / "tile_#.laz", tile_size_m=100)
        self.assertEqual(plan["pipeline"][-2]["type"], "filters.splitter")

    def test_rejects_bad_bounds_and_existing_output(self):
        with self.assertRaises(ValueError):
            build_preview_pipeline(self.source, self.root / "x.ply", bounds=(0,0,0,1,1))
        out = self.root / "exists.ply"; out.touch()
        with self.assertRaises(FileExistsError): build_preview_pipeline(self.source, out)

    @patch("urban_mapping.pnoa_processing.subprocess.run")
    @patch("urban_mapping.pnoa_processing.shutil.which", return_value="/usr/bin/pdal")
    def test_runner_writes_pipeline_and_checks_output(self, _which, run):
        out = self.root / "preview.ply"
        plan = build_preview_pipeline(self.source, out)
        def fake_run(args, **kwargs):
            pipeline = json.loads(Path(args[2]).read_text())
            self.assertEqual(pipeline, plan)
            out.write_bytes(b"ply")
            return Mock(returncode=0, stdout="ok", stderr="")
        run.side_effect = fake_run
        result = run_pdal_pipeline(plan)
        self.assertEqual(result["returncode"], 0)
        self.assertTrue(out.exists())

if __name__ == "__main__": unittest.main()
