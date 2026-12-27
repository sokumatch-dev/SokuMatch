"""Apply narrowly scoped, version-pinned settings ABI to MIT Giuroll 0.6.18."""
import hashlib,sys
from pathlib import Path
BASE="53535bdcfcbc3c7e8fef2547bf21ea7c598580e2"
BLOB="f711868d193620183dc32b21055506fbc70e4d63"
ABI=r'''
// SokuRank Phase 31: only the game window thread, outside battle.
static SR_SETTINGS_READY: std::sync::atomic::AtomicBool =
    std::sync::atomic::AtomicBool::new(false);
#[link(name="user32")]
extern "system" {
    #[link_name="GetWindowThreadProcessId"]
    fn sr_window_thread(hwnd: isize, pid: *mut u32) -> u32;
}
#[no_mangle]
pub extern "C" fn sokurank_settings_abi_v1() -> u32 { 1 }
#[no_mangle]
pub extern "C" fn sokurank_apply_settings_v1(delay:u32, rollback:u32,
    target:u32, auto_delay:u32, stats:u32) -> u32 {
    if delay>8 || rollback>15 || !(1..=3).contains(&target) || auto_delay>1 || stats>1 { return 1; }
    if !SR_SETTINGS_READY.load(std::sync::atomic::Ordering::Acquire) { return 2; }
    unsafe {
        let hwnd=*(0x89ff90 as *const isize);
        if hwnd==0 || sr_window_thread(hwnd,std::ptr::null_mut())!=GetCurrentThreadId() ||
            *(0x8a0044 as *const u8)!=2 || *(0x89a88c as *const u8)!=1 { return 3; }
        if BATTLE_STARTED || NETCODER.is_some() { return 4; }
        DEFAULT_DELAY_VALUE=delay as usize;
        LAST_DELAY_VALUE=delay as usize;
        MAX_ROLLBACK_PREFERENCE=rollback as u8;
        AUTODELAY_ROLLBACK=target as i8;
        AUTODELAY_ENABLED=auto_delay!=0;
        TOGGLE_STAT=stats!=0;
    }
    0
}
'''
def patch(raw):
    # Git for Windows can convert the checked-out LF blob to CRLF. Accept
    # only the canonical bytes after newline normalization, never a new hash.
    def blob_id(data):
        return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    if blob_id(raw)!=BLOB:
        raw=raw.replace(b"\r\n",b"\n")
    if blob_id(raw)!=BLOB:
        raise ValueError("Unrecognized upstream lib.rs")
    old=b"*lock = true;\n            true"
    if raw.count(old)!=1:raise ValueError("Unexpected init")
    return raw.replace(old,b"*lock = true;\n            SR_SETTINGS_READY.store(true, std::sync::atomic::Ordering::Release);\n            true")+ABI.encode()
if __name__=="__main__":
    p=Path(sys.argv[1])/"src/lib.rs";p.write_bytes(patch(p.read_bytes()))
