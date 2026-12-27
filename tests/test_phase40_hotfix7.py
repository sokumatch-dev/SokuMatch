import tempfile,unittest
from pathlib import Path
from sokurank import tsk_setup as t
from sokurank.direct_launch import _swr_config
from test_phase16 import pe
class ModTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
    def test_ap_isolated_only_for_requested_session(self):
        p=self.root/'SWRSToys.ini'
        raw=b'[Module]\r\nMod0=modules/AutoPunch/Autopunch.dll\r\nMod1=modules/Palette/Palette.dll\r\n'
        p.write_bytes(raw)
        for n in ['d3d9.dll','modules/AutoPunch/Autopunch.dll','modules/Palette/Palette.dll']:pe(self.root/n)
        for isolate in [True,False]:
            _,_,_,mods,off=_swr_config(self.root/'th123.exe','a'*32,'0'*64,isolate_ap=isolate)
            self.assertEqual('mod0' in mods,not isolate)
            self.assertEqual('mod0' in off,isolate)
            self.assertIn('mod1',mods)
            self.assertEqual(p.read_bytes(),raw)
    def test_tsk_preserve(self):
        for enc in ('cp932','utf-8-sig','utf-16'):
            data='; 対戦\r\n[SWRSAddress]\r\nSWRS_ADDR_PBATTLEMGR = 0x123456 ; note\r\nswrs_addr_pbattlemgr=10\r\n[Other]\r\nSWRS_ADDR_PBATTLEMGR=100'
            raw=data.encode(enc);p=self.root/'SWRSAddr.ini';p.write_bytes(raw)
            backup=t.apply(p,raw)
            self.assertEqual(backup.read_bytes(),raw)
            self.assertEqual(p.read_bytes(),data.replace('0x123456',t.VALUE).replace('swrs_addr','; swrs_addr').encode(enc))
            self.assertIsNone(t.apply(p,p.read_bytes()))
            with self.assertRaises(ValueError):t.apply(p,raw)
    def test_refuse_unknown(self):
        for bad in [b'[Other]\nSWRS_ADDR_PBATTLEMGR=0',b'[SWRSAddress]\n;SWRS_ADDR_PBATTLEMGR=0',b'[SWRSAddress]\nSWRS_ADDR_PBATTLEMGR=oops']:
            with self.assertRaises(ValueError):t.plan(bad)
