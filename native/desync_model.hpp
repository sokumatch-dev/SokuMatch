#pragma once
#include <string>
#include <cstdint>
namespace sokurank {
// A sticky/high flag at the start of a new request is NOT a new desync.
// Sample on the game render thread; no writes to Giuroll state.
struct DesyncDetector {
    std::string id;
    bool armed=false, suspect=false;
    unsigned highs=0;
    std::uint64_t last=0, first_high=0;
    void clear_run(){highs=0;first_high=0;}
    // Returns "waiting_baseline", "armed", "suspected", or "" when inactive.
    const char* sample(const std::string& request,bool battle,bool high,std::uint64_t now){
        if(request!=id){id=request;armed=false;suspect=false;last=0;clear_run();}
        if(id.empty())return "";
        if(suspect)return "suspected";
        if(!battle){armed=false;last=0;clear_run();return "waiting_baseline";}
        if(last&&(now<last||now-last>500)){armed=false;clear_run();}
        last=now;
        if(!high){armed=true;clear_run();return "armed";}
        if(!armed)return "waiting_baseline";
        if(!highs)first_high=now;
        ++highs;
        if(highs>=3&&now-first_high>=200){suspect=true;return "suspected";}
        return "armed";
    }
};
}
