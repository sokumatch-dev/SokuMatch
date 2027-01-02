#pragma once
// Explicit, local-only capture of the active D3D9 backbuffer. No desktop capture.
#include <windows.h>
#include <d3d9.h>
#include <string>
#include <cstdint>
inline std::wstring CaptureFilePath(const std::wstring& path){
    if(path.rfind(L"\\\\?\\",0)==0)return path;
    if(path.rfind(L"\\\\",0)==0)return L"\\\\?\\UNC\\"+path.substr(2);
    if(path.size()>=3&&path[1]==L':'&&path[2]==L'\\')return L"\\\\?\\"+path;
    return path;
}
inline bool SaveMenuBackbuffer(IDirect3DDevice9* dev,const std::wstring& path){
    IDirect3DSurface9 *bb=nullptr,*system=nullptr;
    if(!dev||FAILED(dev->GetBackBuffer(0,0,D3DBACKBUFFER_TYPE_MONO,&bb))||!bb)return false;
    D3DSURFACE_DESC d{};
    bool ok=false;
    if(SUCCEEDED(bb->GetDesc(&d))&&d.Width&&d.Height&&d.Width<=4096&&d.Height<=2160
       &&d.MultiSampleType==D3DMULTISAMPLE_NONE&&(d.Format==D3DFMT_X8R8G8B8||d.Format==D3DFMT_A8R8G8B8)
       &&SUCCEEDED(dev->CreateOffscreenPlainSurface(d.Width,d.Height,d.Format,D3DPOOL_SYSTEMMEM,&system,nullptr))&&system
       &&SUCCEEDED(dev->GetRenderTargetData(bb,system))){
        D3DLOCKED_RECT lock{};
        if(SUCCEEDED(system->LockRect(&lock,nullptr,D3DLOCK_READONLY))){
            const auto target=CaptureFilePath(path);
            const auto tmp=target+L".tmp";
            HANDLE f=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(f!=INVALID_HANDLE_VALUE){
                BITMAPFILEHEADER fh{}; BITMAPINFOHEADER ih{};
                const DWORD row=d.Width*4, pixels=row*d.Height;
                fh.bfType=0x4d42;fh.bfOffBits=sizeof(fh)+sizeof(ih);fh.bfSize=fh.bfOffBits+pixels;
                ih.biSize=sizeof(ih);ih.biWidth=static_cast<LONG>(d.Width);ih.biHeight=-static_cast<LONG>(d.Height);
                ih.biPlanes=1;ih.biBitCount=32;ih.biCompression=BI_RGB;ih.biSizeImage=pixels;
                auto write=[&](const void* p,DWORD n){DWORD done=0;return WriteFile(f,p,n,&done,nullptr)&&done==n;};
                ok=lock.Pitch>=static_cast<INT>(row)&&lock.pBits&&write(&fh,sizeof(fh))&&write(&ih,sizeof(ih));
                for(UINT y=0;ok&&y<d.Height;++y)ok=write(static_cast<const char*>(lock.pBits)+static_cast<std::size_t>(y)*lock.Pitch,row);
                if(ok)ok=FlushFileBuffers(f)!=0;
                CloseHandle(f);
                if(ok)ok=MoveFileExW(tmp.c_str(),target.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=0;
                if(!ok)DeleteFileW(tmp.c_str());
            }
            system->UnlockRect();
        }
    }
    if(system)system->Release();bb->Release();return ok;
}
