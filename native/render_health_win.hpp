#pragma once
#include <windows.h>
#include "render_health.hpp"
#include <string>
namespace sokurank {
// One bounded file per session. No disk flush or filesystem open per frame.
// Mapping lifetime is the game process; no device/COM ownership is introduced.
class RenderHealth {
    RenderRecord* record_=nullptr;
    bool tried_=false;
    std::uint32_t frame_=0;
public:
    void begin(const std::wstring& folder){
        if(!tried_){
            tried_=true;
            auto path=folder+L"\\sokurank\\render-health.bin";
            HANDLE file=CreateFileW(path.c_str(),GENERIC_READ|GENERIC_WRITE,FILE_SHARE_READ|FILE_SHARE_WRITE,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(file!=INVALID_HANDLE_VALUE){
                HANDLE map=CreateFileMappingW(file,nullptr,PAGE_READWRITE,0,sizeof(RenderRecord),nullptr);
                if(map){record_=static_cast<RenderRecord*>(MapViewOfFile(map,FILE_MAP_WRITE,0,0,sizeof(RenderRecord)));CloseHandle(map);}
                CloseHandle(file);
            }
        }
        ++frame_;
    }
    void mark(RenderStage stage,RenderMode mode,RenderDevice device,bool focused){
        if(!record_)return;
        auto seq=reinterpret_cast<volatile LONG*>(&record_->sequence);
        InterlockedIncrement(seq);
        record_->magic=render_magic;record_->pid=GetCurrentProcessId();
        record_->tick=GetTickCount();record_->frame=frame_;
        record_->stage=static_cast<std::uint32_t>(stage);
        record_->mode=static_cast<std::uint32_t>(mode);
        record_->device=static_cast<std::uint32_t>(device);
        record_->focused=focused?1:0;
        InterlockedIncrement(seq);
    }
};
}
