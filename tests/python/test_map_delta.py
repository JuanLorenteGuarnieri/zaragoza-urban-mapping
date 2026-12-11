import sys,tempfile,unittest,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT/'python'))
from urban_mapping.map_package import create_map_release,add_tile_asset,finalize_map_release
from urban_mapping.map_delta import create_map_delta,validate_map_delta,apply_map_delta

class MapDeltaTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.project=str(uuid.uuid4())
  self.base=self._release('base','1.0.0',{'a':b'old-a','b':b'keep-b'})
  self.target=self._release('target','1.1.0',{'a':b'new-a','c':b'new-c'})
 def tearDown(self): self.tmp.cleanup()
 def _release(self,name,version,tiles):
  root=self.root/name
  create_map_release(root,project_id=self.project,version=version,horizontal_epsg=25830,
   vertical_datum='unknown',tile_scheme_id='test-100m',tile_size_m=100,
   origin_easting_m=500000,origin_northing_m=4600000)
  for tid,data in tiles.items():
   source=self.root/f'{name}-{tid}.glb'; source.write_bytes(data)
   add_tile_asset(root,source,tile_id=tid,layers=['mesh'])
  finalize_map_release(root)
  return root
 def test_create_validate_apply_delta(self):
  delta=self.root/'delta'; result=create_map_delta(self.base,self.target,delta)
  self.assertTrue(result['valid']); self.assertEqual(result['operations'],3)
  applied=self.root/'installed-v2'; result=apply_map_delta(self.base,delta,applied)
  self.assertTrue(result['valid'])
  self.assertTrue(validate_map_delta(delta)['valid'])
  self.assertTrue((applied/'tiles/a.glb').read_bytes()==b'new-a')
  self.assertTrue((applied/'tiles/c.glb').read_bytes()==b'new-c')
  self.assertFalse((applied/'tiles/b.glb').exists())
 def test_rejects_wrong_base(self):
  delta=self.root/'delta'; create_map_delta(self.base,self.target,delta)
  other=self._release('other','1.0.0',{'x':b'x'})
  with self.assertRaises(ValueError): apply_map_delta(other,delta,self.root/'wrong')
 def test_tampered_payload_detected(self):
  delta=self.root/'delta'; create_map_delta(self.base,self.target,delta)
  payload=next((delta/'payload').iterdir()); payload.write_bytes(b'tampered')
  self.assertFalse(validate_map_delta(delta)['valid'])
 def test_existing_destination_is_not_overwritten(self):
  delta=self.root/'delta'; create_map_delta(self.base,self.target,delta)
  dest=self.root/'already'; dest.mkdir()
  with self.assertRaises(FileExistsError): apply_map_delta(self.base,delta,dest)

if __name__=='__main__': unittest.main()
