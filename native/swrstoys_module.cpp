// SWRSToys module ABI. SWRSToys itself owns initialization and loading Giuroll.
#include "overlay.hpp"
#include "startup_diag.hpp"
#include "connect_adapter.hpp"
#include <cstring>
#include <cwchar>
static const unsigned char stock[]={0xdf,0x35,0xd1,0xfb,0xc7,0xb5,0x83,0x31,0x7a,0xda,0xbe,0x8c,0xd9,0xf5,0x3b,0x2e};
extern "C" bool __cdecl CheckVersion(const unsigned char* hash){
    return hash&&std::memcmp(hash,stock,sizeof(stock))==0;
}
static bool enabled(const wchar_t* name){
    wchar_t v[4]{};return GetEnvironmentVariableW(name,v,4)==1&&v[0]==L'1';
}
extern "C" bool __cdecl Initialize(HMODULE,HMODULE){
    if(!enabled(L"SOKURANK_EXPERIMENTAL")||!enabled(L"SOKURANK_SWRSTOYS"))return false;
    wchar_t game[32768]{},path[32768]{},actual[32768]{};
    DWORD size=GetModuleFileNameW(nullptr,game,32768),n=GetEnvironmentVariableW(L"SOKURANK_GIUROLL_PATH",path,32768);
    if(!size||size>=32768||!n||n>=32768)return false;
    auto dir=std::wstring(game,size);dir=dir.substr(0,dir.find_last_of(L"\\/"));
    const auto bundled=dir+L"\\modules\\SokuRankGiuroll\\giuroll.dll";
    if(enabled(L"SOKURANK_DIRECT")){
        wchar_t logdir[32768]{};DWORD len=GetEnvironmentVariableW(L"SOKURANK_SESSION_DIR",logdir,32768);
        if(!len||len>=32768)return false;
        auto prefix=dir+L"\\modules\\SokuRankSession-";
        std::wstring expected(path,n);auto tail=expected.substr(prefix.size()<expected.size()?prefix.size():expected.size());
        if(expected.size()!=prefix.size()+32+12||_wcsnicmp(expected.c_str(),prefix.c_str(),prefix.size())||_wcsicmp(tail.substr(32).c_str(),L"\\giuroll.dll"))return false;
        for(wchar_t c:tail.substr(0,32))if(!((c>=L'0'&&c<=L'9')||(c>=L'a'&&c<=L'f')))return false;
        dir.assign(logdir,len);
    }else if(_wcsicmp(path,bundled.c_str())!=0){StartupFailure(dir,"swrstoys_giuroll_path");return false;}
    // Do not load or initialize Giuroll twice. SWRSToys has already loaded it.
    GiurollTrace(dir,"swrstoys_checking_module");
    auto gr=GetModuleHandleW(path);
    if(!gr||GetModuleHandleW(L"giuroll.dll")!=gr){StartupFailure(dir,"swrstoys_giuroll_missing_or_conflict");return false;}
    DWORD actual_size=GetModuleFileNameW(gr,actual,32768);
    if(!actual_size||actual_size>=32768||_wcsicmp(actual,path)){StartupFailure(dir,"swrstoys_giuroll_path");return false;}
    using Version=const char*(__cdecl*)();
    auto version=reinterpret_cast<Version>(GetProcAddress(gr,"getVersionString"));
    if(!version){StartupFailure(dir,"giuroll_abi");return false;}
    auto v=version();if(!v||std::strcmp(v,"0.6.18")){StartupFailure(dir,"giuroll_version");return false;}
    // The loader owns Initialize; this only establishes module residency and ABI/version.
    GiurollTrace(dir,"swrstoys_loaded_abi_verified");
    if(!ConfigureSharedOverlay(dir)){StartupFailure(dir,"overlay_setup");return false;}
    SetGiurollDesyncQuery(reinterpret_cast<GiurollDesyncQuery>(GetProcAddress(gr,"is_likely_desynced")));
        SetGiurollSettingsModule(gr);
    if(!InstallConnectAdapter(dir)){StartupFailure(dir,"connect_adapter_conflict");return true;} // keep loaded if a competing mod captured a partial hook
    // No DLL load, device work or thread creation under the loader lock.
    auto status=dir+L"\\sokurank\\loader-status.txt";
    HANDLE h=CreateFileW(status.c_str(),GENERIC_WRITE,FILE_SHARE_READ,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h!=INVALID_HANDLE_VALUE){const char msg[]="giuroll=0.6.18\ninitialized=1\n";DWORD written=0;WriteFile(h,msg,sizeof(msg)-1,&written,nullptr);CloseHandle(h);}
    return true; // never allow unloading after installing a game hook
}
