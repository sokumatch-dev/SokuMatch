#pragma once
#include <windows.h>
#include <string>
#include <cstring>
inline void StartupFailure(const std::wstring& dir,const char* code){
    if(dir.empty())return;
    auto path=dir+L"\\sokurank\\startup-error.txt";
    HANDLE h=CreateFileW(path.c_str(),GENERIC_WRITE,FILE_SHARE_READ,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h!=INVALID_HANDLE_VALUE){DWORD n=0;WriteFile(h,code,static_cast<DWORD>(std::strlen(code)),&n,nullptr);CloseHandle(h);}
}

// A fixed, local stage marker, never calls additional Giuroll functions.
inline void GiurollTrace(const std::wstring& dir,const char* stage){
    if(dir.empty())return;
    auto path=dir+L"\\sokurank\\giuroll-trace.txt";
    HANDLE h=CreateFileW(path.c_str(),GENERIC_WRITE,FILE_SHARE_READ,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h!=INVALID_HANDLE_VALUE){DWORD n=0;WriteFile(h,stage,static_cast<DWORD>(std::strlen(stage)),&n,nullptr);CloseHandle(h);}
}
