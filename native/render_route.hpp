#pragma once
#include <cstdint>
namespace sokurank {
enum class RenderRoute { none, end_scene, present, native_menu };
class RenderRouteTracker {
    bool end_seen_=false;
    RenderRoute route_=RenderRoute::none;
    std::uint64_t tick_=0;
public:
    void reset(){end_seen_=false;invalidate();}
    void invalidate(){route_=RenderRoute::none;tick_=0;}
    void saw_end(){end_seen_=true;}
    bool begin_present(){const bool fallback=!end_seen_;end_seen_=false;return fallback;}
    void ready(RenderRoute route,std::uint64_t now){route_=route;tick_=now;}
    RenderRoute route() const{return route_;}
    bool fresh(std::uint64_t now) const{return route_!=RenderRoute::none&&now>=tick_&&now-tick_<=500;}
};
}

namespace sokurank {
class NativeMenuFallback {
    unsigned missing_=0;
    bool active_=false;
public:
    void reset(){missing_=0;active_=false;}
    bool active() const{return active_;}
    bool candidate(bool primary_fresh){
        if(active_)return true;
        if(primary_fresh){missing_=0;return false;}
        if(missing_<30)++missing_;
        return missing_>=30;
    }
    void verified(){active_=true;}
    void failed(){reset();}
};
}
