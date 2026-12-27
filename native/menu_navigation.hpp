#pragma once
#include "game_input.hpp"
#include <cstdint>
namespace sokurank {
// Decimal keys are sampled independently of the selected stock keymap.
// Caller merges the two physical key banks and resets on focus/field loss.
class DecimalEdges {
    bool armed_=false;
    unsigned previous_=0;
public:
    void reset(){armed_=false;previous_=0;}
    int feed(unsigned mask){
        mask&=0x3ffu;
        if(!armed_){if(!mask)armed_=true;previous_=mask;return -1;}
        const unsigned edge=mask&~previous_;previous_=mask;
        if(!edge||(edge&(edge-1)))return -1;
        for(int n=0;n<10;++n)if(edge==(1u<<n))return n;
        return -1;
    }
};
enum class Navigate { None, Up, Down, Left, Right, Confirm, Cancel };
class MenuNavigation {
    bool armed_=false;
    GameInput previous_{};
    static bool repeat(int current,int prior) {
        if(!current)return false;
        if(!prior||(current<0)!=(prior<0))return true;
        const int n=current<0?-current:current;
        return current!=prior&&n>30&&n%6==0;
    }
public:
    void reset(){armed_=false;previous_={};}
    Navigate feed(const GameInput& now){
        if(!now.plausible()){reset();return Navigate::None;}
        if(!armed_){if(now.menu_neutral())armed_=true;previous_=now;return Navigate::None;}
        const auto prior=previous_;previous_=now;
        // Match stock menu semantics: A/B are independent of unrelated
        // combat buttons. Reject conflicting A+B; confirm/cancel take
        // priority over direction on the press frame.
        if(now.a&&now.b)return Navigate::None;
        if(now.b>0&&!prior.b)return Navigate::Cancel;
        if(now.a>0&&!prior.a)return Navigate::Confirm;
        if(now.a||now.b||now.change_card)return Navigate::None;
        if(repeat(now.vertical,prior.vertical))return now.vertical<0?Navigate::Up:Navigate::Down;
        if(repeat(now.horizontal,prior.horizontal))return now.horizontal<0?Navigate::Left:Navigate::Right;
        return Navigate::None;
    }
};
}
