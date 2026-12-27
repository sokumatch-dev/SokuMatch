import unittest,urllib.request,urllib.parse,secrets
from unittest.mock import patch
from sokurank import discord_account as a
class Local(unittest.TestCase):
 def test_loopback(self):
  s={k:secrets.token_urlsafe(32) for k in ('state','challenge','flow')}
  s['client_id']='123456789012345678'
  def launch(url):
   import threading
   q=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
   self.assertEqual(q['code_challenge_method'],['S256'])
   self.assertEqual(q['scope'],['identify'])
   self.assertNotIn(s['flow'],url)
   def visit():
    for state in ['bad',s['state']]:
     try:
      with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(a.REDIRECT+'?state='+state+'&iss=https%3A%2F%2Fdiscord.com&code='+state,timeout=3) as r:r.read()
     except urllib.error.HTTPError:pass
   threading.Thread(target=visit,daemon=True).start()
   return True
  import time
  end=time.monotonic()+8
  with patch.object(a.webbrowser,'open',launch):
   self.assertEqual(a.authorization(s,lambda:time.monotonic()<end),s["state"])

class AuthDialogs(unittest.TestCase):
 @unittest.skipUnless(a.os.name=="nt","Windows desktop")
 def test_front(self):
  import tkinter as tk
  root=tk.Tk();root.withdraw()
  self.addCleanup(root.destroy)
  for entry in (False,True,False):
   flags=[]
   def inspect():
    for child in root.winfo_children():
     if isinstance(child,tk.Toplevel):
      flags.append((child.winfo_viewable(),child.attributes("-topmost")))
      child.destroy()
   root.after(450,inspect)
   a.prompt(root,"test","auth",entry=entry)
   self.assertEqual(flags,[(1,1)])
   self.assertFalse(root.attributes("-topmost"))
 def test_no_legacy_path(self):
  import inspect
  src=inspect.getsource(a.connect)
  for word in ("askopenfilename","claim.update","askyesnocancel","引き継ぎ"):
   self.assertNotIn(word,src)
