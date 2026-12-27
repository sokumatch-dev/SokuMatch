#pragma once
#include <cstdint>
namespace sokurank {
struct MonitorRect {int left,top,right,bottom;};
struct BorderlessRect {int x=0,y=0,width=0,height=0;};
// Fit a 4:3 game client into the current monitor, including negative coordinates.
inline bool fit_borderless(MonitorRect m,BorderlessRect& out){
    using I=std::int64_t;
    I w=I(m.right)-m.left,h=I(m.bottom)-m.top;
    if(w<640||h<480||w>32768||h>32768)return false;
    I scale=w/4<h/3?w/4:h/3;
    I fw=4*scale,fh=3*scale;
    out={int(I(m.left)+(w-fw)/2),int(I(m.top)+(h-fh)/2),int(fw),int(fh)};
    return true;
}
enum class DisplayDecision { Original, WaitWindowed, WaitWindow, Apply, Done };
inline DisplayDecision display_decision(bool requested,bool windowed,bool safe_window,bool attempted){
    if(!requested)return DisplayDecision::Original;
    if(attempted)return DisplayDecision::Done;
    if(!windowed)return DisplayDecision::WaitWindowed;
    return safe_window?DisplayDecision::Apply:DisplayDecision::WaitWindow;
}
}
