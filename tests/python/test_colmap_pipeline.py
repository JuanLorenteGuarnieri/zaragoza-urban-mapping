import tempfile
import unittest
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from unittest.mock import patch, Mock
from urban_mapping.colmap_pipeline import build_colmap_plan, run_colmap_plan

class ColmapPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.images=self.root/'images'; self.images.mkdir()
        (self.images/'frame.jpg').write_bytes(b'not-a-real-jpeg')
    def tearDown(self): self.tmp.cleanup()
    def test_sparse_sequential_plan(self):
        plan=build_colmap_plan(self.images,self.root/'work')
        self.assertEqual([x[1] for x in plan],['feature_extractor','sequential_matcher','mapper'])
        self.assertIn('OPENCV',plan[0])
    def test_dense_plan_adds_mvs_steps(self):
        plan=build_colmap_plan(self.images,self.root/'work',dense=True,matching='exhaustive')
        self.assertEqual(plan[1][1],'exhaustive_matcher')
        self.assertIn('stereo_fusion',[x[1] for x in plan])
    def test_invalid_camera_and_matching_rejected(self):
        with self.assertRaises(ValueError): build_colmap_plan(self.images,self.root/'w',camera_model='MAGIC')
        with self.assertRaises(ValueError): build_colmap_plan(self.images,self.root/'w',matching='random')
        with self.assertRaises(ValueError): build_colmap_plan(self.images,self.root/'w',dense=True,use_gpu=False)
    @patch('urban_mapping.colmap_pipeline.shutil.which',return_value='/usr/bin/colmap')
    @patch('urban_mapping.colmap_pipeline.subprocess.run')
    def test_runner_executes_in_order(self,run,_which):
        run.return_value=Mock(returncode=0,stdout='ok',stderr='')
        plan=build_colmap_plan(self.images,self.root/'work')
        result=run_colmap_plan(plan)
        self.assertEqual(len(result),3); self.assertEqual(run.call_count,3)

if __name__=='__main__': unittest.main()
