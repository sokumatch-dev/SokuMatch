import unittest
from unittest.mock import patch
from sokurank import front_dialog as d
class Front448(unittest.TestCase):
    def test_all_dialog_types_foreground_only(self):
        for k in ("showinfo","showwarning","showerror","askyesno","askyesnocancel"):
            f=d.flags(k)
            self.assertEqual(f&0x50000,0x50000)
            self.assertTrue(f&d.MB_TASKMODAL)
        self.assertTrue(d.flags("askyesno","no")&0x100)
        self.assertTrue(d.flags("askyesnocancel","cancel")&0x200)
    def test_confirm_preserves_cancel_default(self):
        with patch.object(d.os,"name","nt"),patch.object(d,"_native",return_value=False) as m:
            self.assertFalse(d.messagebox.askyesno("title","text",default="no"))
            m.assert_called_once_with("askyesno","title","text","no")
if __name__=="__main__":unittest.main()
