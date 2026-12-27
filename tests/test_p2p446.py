import hashlib,json,socket,tempfile,threading,time,unittest
from pathlib import Path
from sokurank.connection import make_pair
from sokurank.relay import Relay,Tunnel
from sokurank.inplace_update import apply,cleanup_previous
class NewTests(unittest.TestCase):
    def test_no_proof_direct_then_game_packets(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host_game,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as guest_game:
            host_game.bind(("127.0.0.1",0));host_game.settimeout(3)
            host,guest=make_pair("127.0.0.1",host_game.getsockname()[1],"A","B")
            # guest proxy is on a distinct port when testing both peers on one machine
            from dataclasses import replace
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as free:
                free.bind(("127.0.0.1",0));port=free.getsockname()[1]
            guest=replace(guest,game_port=port)
            hkey,gkey,dkey=b"h"*32,b"g"*32,b"d"*32
            relay=Relay("127.0.0.1",0,lambda mid:{b"H":hkey,b"G":gkey,"direct":True,"game":True} if mid==host.match_id else None)
            stop=threading.Event();worker=threading.Thread(target=relay.serve,args=(stop,),daemon=True);worker.start()
            h=Tunnel(host,hkey,"127.0.0.1",relay.port,dkey,host_open=False)
            g=Tunnel(guest,gkey,"127.0.0.1",relay.port,dkey,host_open=False)
            try:
                h.start();g.start()
                self.assertTrue(h.try_direct());self.assertTrue(g.try_direct())
                for t in (h,g):t.select_route("direct");t.enable_game()
                limit=time.monotonic()+3
                while not all(t.game_gate_ready() for t in (h,g)) and time.monotonic()<limit:time.sleep(.05)
                guest_game.bind(("127.0.0.1",0));guest_game.settimeout(3)
                guest_game.sendto(b"guest-game",("127.0.0.1",port))
                data,addr=host_game.recvfrom(100);self.assertEqual(data,b"guest-game")
                host_game.sendto(b"host-game",addr)
                self.assertEqual(guest_game.recvfrom(100)[0],b"host-game")
                self.assertEqual(h.diagnostics()["game_direct_rx"],1)
                self.assertEqual(g.diagnostics()["game_direct_tx"],1)
                self.assertEqual(h.diagnostics()["game_relay_tx"],0)
                self.assertEqual(g.diagnostics()["game_relay_tx"],0)
            finally:h.close();g.close();stop.set();worker.join(2);relay.close()
    @staticmethod
    def fixture(root,v):
        root.mkdir();(root/"build").mkdir()
        files={"SokuMatch.exe":v.encode(),"build/d3d9.dll":b"dll"}
        for name,raw in files.items():(root/name).write_bytes(raw)
        (root/"manifest.json").write_text(json.dumps({"experimental":True,"version":v,"files":[{"path":k,"size":len(raw),"sha256":hashlib.sha256(raw).hexdigest()} for k,raw in files.items()]}))
    def test_inplace_preserves_unknown_and_rollback(self):
        for fail in (False,True):
            with self.subTest(fail=fail),tempfile.TemporaryDirectory() as tmp:
                root,stage,backup=(Path(tmp)/n for n in ("fixed","new","backup"))
                self.fixture(root,"0.44.6");self.fixture(stage,"0.44.7")
                (root/"userdata").mkdir();(root/"userdata"/"history").write_bytes(b"history")
                (root/"custom.txt").write_bytes(b"custom")
                def launch(p):
                    self.assertEqual(p,root)
                    if fail:raise OSError("test")
                if fail:
                    with self.assertRaises(OSError):apply(root,stage,backup,launch)
                else:apply(root,stage,backup,launch)
                self.assertEqual((root/"SokuMatch.exe").read_bytes(),b"0.44.6" if fail else b"0.44.7")
                self.assertEqual((root/"userdata"/"history").read_bytes(),b"history")
                self.assertEqual((root/"custom.txt").read_bytes(),b"custom")
                self.assertFalse(backup.exists())
                self.assertFalse((root/"previous-release.json").exists())

    def test_unknown_nested_file_preserved_on_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root,stage,backup=(Path(tmp)/n for n in ("fixed","new",".sokumatch-backup-"+"1"*32))
            self.fixture(root,"0.44.8");self.fixture(stage,"0.44.9")
            (root/"build"/"notes.txt").write_text("user file")
            apply(root,stage,backup,lambda p:None)
            self.assertEqual((backup/"build"/"notes.txt").read_text(),"user file")
            self.assertFalse(cleanup_previous(root))
            self.assertTrue(backup.exists())
    def test_legacy_receipt_cleanup_and_no_arbitrary_folder_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"fixed";backup=Path(tmp)/(".sokumatch-backup-"+"2"*32)
            self.fixture(root,"0.44.9");self.fixture(backup,"0.44.8")
            from sokurank.updater import installed_manifest
            v,h=installed_manifest(backup)
            marker=root/"previous-release.json"
            unrelated=Path(tmp)/"other";self.fixture(unrelated,"0.44.8")
            marker.write_text(json.dumps({"folder":unrelated.name,"version":v,"manifest_sha256":h}))
            self.assertFalse(cleanup_previous(root));self.assertTrue(unrelated.exists())
            marker.write_text(json.dumps({"folder":backup.name,"version":v,"manifest_sha256":h}))
            self.assertTrue(cleanup_previous(root));self.assertFalse(backup.exists())
            self.assertFalse(marker.exists());self.assertTrue(unrelated.exists())
