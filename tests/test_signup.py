import unittest,tempfile,os,json
from pathlib import Path
from unittest.mock import patch
from sokurank import signup as s
from sokurank.internet_room import create_room,load_room,load_invite

class SignupTests(unittest.TestCase):
 def test_local_account(self):
  with tempfile.TemporaryDirectory() as d:
   room=Path(d)/"room"
   create_room(room,"127.0.0.1",["one","two"])
   pin=load_room(room)["fingerprint"]
   from contextlib import ExitStack
   with ExitStack() as stack:
    stack.enter_context(patch.dict(os.environ,LOCALAPPDATA=d))
    stack.enter_context(patch.multiple(s,HOST="127.0.0.1",PIN=pin))
    stack.enter_context(patch.object(s,"certificate",return_value=(room/"server.pem").read_text()))
    if os.name!="nt":stack.enter_context(patch.object(s,"crypt",side_effect=lambda x,p:x[::-1]))
    enroll=stack.enter_context(patch.object(s,"enroll",side_effect=[TimeoutError(),None]))
    ref=Path(d)/"ref.json"
    with self.assertRaises(TimeoutError):s.register(ref,"テスト利用者")
    self.assertEqual(s.pending_name(),"テスト利用者")
    cfg=s.register(ref,"テスト利用者")
    self.assertFalse(cfg["force_relay"])
    self.assertEqual(enroll.call_args_list[0],enroll.call_args_list[1])
    self.assertNotIn(enroll.call_args.args[0]["secret"].encode(),s.account_path().read_bytes())
    self.assertEqual(s.register(ref),cfg)
    self.assertEqual(enroll.call_count,2)
    self.assertEqual(load_invite(ref)["name"],"テスト利用者")
