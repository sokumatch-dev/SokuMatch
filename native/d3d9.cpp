// Experimental private-copy loader. Not a general-purpose injector.
// Build x86 only. Windows real-game behavior is not yet validated.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <string>
#include <cstring>
#include "overlay.hpp"
#include "startup_diag.hpp"
#include "connect_adapter.hpp"
static HMODULE self_module;
static INIT_ONCE once = INIT_ONCE_STATIC_INIT;
static HMODULE real_d3d;
static bool ready = false, active = false;
static std::wstring session_dir;
static std::wstring module_dir() {
    wchar_t path[32768];
    DWORD n=GetModuleFileNameW(self_module,path,32768);
    if(!n || n>=32768) return {};
    std::wstring s(path,n);
    return s.substr(0,s.find_last_of(L"\\/"));
}
static BOOL CALLBACK setup(PINIT_ONCE, PVOID, PVOID*) {
    auto dir=module_dir();
    wchar_t session[32768]{};DWORD sn=GetEnvironmentVariableW(L"SOKURANK_SESSION_DIR",session,32768);
    if(sn&&sn<32768)dir.assign(session,sn);session_dir=dir;
    wchar_t sys[32768];
    UINT n=GetSystemDirectoryW(sys,32768);
    if(!n || n>=32768){StartupFailure(dir,"system_directory");return TRUE;}
    real_d3d=LoadLibraryW((std::wstring(sys)+L"\\d3d9.dll").c_str());
    if(!real_d3d){StartupFailure(dir,"system_d3d9_load");return TRUE;}
    wchar_t allowed[4]={};
    if(GetEnvironmentVariableW(L"SOKURANK_EXPERIMENTAL",allowed,4)!=1 || allowed[0]!=L'1') return TRUE;
    active=true;
    if(dir.empty()) return TRUE;
    // Load only the fixed package path, not an arbitrary DLL argument.
    GiurollTrace(dir,"standalone_loading");
    HMODULE gr=LoadLibraryW((dir+L"\\sokurank\\giuroll.dll").c_str());
    if(!gr){StartupFailure(dir,"giuroll_load");return TRUE;}
    GiurollTrace(dir,"standalone_dll_loaded");
    using Check=bool(__cdecl*)(const unsigned char*);
    using Init=bool(__cdecl*)(HMODULE);
    using Version=const char*(__cdecl*)();
    auto check=reinterpret_cast<Check>(GetProcAddress(gr,"CheckVersion"));
    auto init=reinterpret_cast<Init>(GetProcAddress(gr,"InitializeByLoader"));
    auto version=reinterpret_cast<Version>(GetProcAddress(gr,"getVersionString"));
    // Launcher has already verified the actual EXE MD5. This checks the bundled ABI.
    const unsigned char stock[]={0xdf,0x35,0xd1,0xfb,0xc7,0xb5,0x83,0x31,0x7a,0xda,0xbe,0x8c,0xd9,0xf5,0x3b,0x2e};
    if(!check || !init || !version || !check(stock)){StartupFailure(dir,"giuroll_abi");return TRUE;}
    const char* ver=version();
    if(!ver || std::strcmp(ver,"0.6.18")!=0){StartupFailure(dir,"giuroll_version");return TRUE;}
    GiurollTrace(dir,"standalone_initializing");
    ready=init(gr);
    GiurollTrace(dir,ready?"standalone_init_returned_true":"standalone_init_returned_false");
    if(!ready)StartupFailure(dir,"giuroll_initialize");
    if(ready){
        // ABI verified against the pinned 0.6.18 export; optional, no guessed offsets.
        SetGiurollDesyncQuery(reinterpret_cast<GiurollDesyncQuery>(GetProcAddress(gr,"is_likely_desynced")));
        SetGiurollSettingsModule(gr);
        const auto status=dir+L"\\sokurank\\loader-status.txt";
        HANDLE h=CreateFileW(status.c_str(),GENERIC_WRITE,FILE_SHARE_READ,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
        if(h!=INVALID_HANDLE_VALUE){
            const char msg[]="giuroll=0.6.18\ninitialized=1\n";
            DWORD n=0;
            WriteFile(h,msg,sizeof(msg)-1,&n,nullptr);CloseHandle(h);
        }
    }
    return TRUE;
}
extern "C" IDirect3D9* WINAPI SokuDirect3DCreate9(UINT sdk) {
    InitOnceExecuteOnce(&once,setup,nullptr,nullptr);
    if(active&&!ready) {
        MessageBoxW(nullptr,L"SokuRank: Giuroll initialization failed. Game cannot start with SokuRank.",L"SokuRank",MB_OK|MB_ICONERROR|MB_TOPMOST|MB_SETFOREGROUND|MB_TASKMODAL);
        return nullptr;
    }
    using Fn=IDirect3D9*(WINAPI*)(UINT);
    auto f=reinterpret_cast<Fn>(GetProcAddress(real_d3d,"Direct3DCreate9"));
    IDirect3D9* api=f?f(sdk):nullptr;
    if(api&&active){bool overlay=InstallMenuOverlay(api,session_dir);bool adapter=InstallConnectAdapter(session_dir);if(!overlay||!adapter)StartupFailure(session_dir,"overlay_or_input_hook");}
    else if(active) StartupFailure(session_dir,"d3d9_create");
    return api;
}
BOOL WINAPI DllMain(HINSTANCE instance,DWORD reason,LPVOID) {
    if(reason==DLL_PROCESS_ATTACH) {self_module=instance;DisableThreadLibraryCalls(instance);}
    return TRUE;
}
