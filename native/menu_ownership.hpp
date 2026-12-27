#pragma once
#include <cstdint>

namespace sokurank {
// Exactly one process owner. No writes to global input counters.
// Opening blocks the native update until the first successful draw.
// Drain blocks the release frame, and only then hands native control back.
// Retry transient acquisition only on the active root. Manual return
// cancels the intent until the player explicitly reopens or re-enters.
class MenuRetry {
    unsigned attempts_=0;
    std::uint64_t next_=0;
    bool wanted_=false;
public:
    void begin(bool wanted){wanted_=wanted;attempts_=0;next_=0;}
    void cancel(){wanted_=false;}
    bool pending()const{return wanted_;}
    bool acquire(bool ready,bool neutral,std::uint64_t now){
        if(!pending()||!ready||!neutral||now<next_)return false;
        // Retry at low frequency after three failures; a long device
        // transition must not permanently strand the menu.
        if(attempts_<3)++attempts_;next_=now+(attempts_==3?10000:1500);return true;
    }
    void success(){attempts_=0;next_=0;}
};
enum class MenuOwner { Native, Opening, Rank, Drain };
class MenuOwnership {
    MenuOwner owner_=MenuOwner::Native;
    unsigned opening_ticks_=0;
public:
    MenuOwner owner() const { return owner_; }
    bool draws_rank() const { return owner_==MenuOwner::Opening||owner_==MenuOwner::Rank; }
    void leave() {owner_=MenuOwner::Native;opening_ticks_=0;}
    void open(bool available) {leave();if(available)owner_=MenuOwner::Opening;}
    void release() {if(draws_rank())owner_=MenuOwner::Drain;}
    void rendered(bool success) {
        if(!draws_rank())return;
        if(!success)release();
        else {owner_=MenuOwner::Rank;opening_ticks_=0;}
    }
    // input_valid=false cannot prove release; fail through to native rather
    // than trapping a player forever. A stalled renderer similarly drains.
    bool block_native(bool input_valid,bool available,bool frame_fresh,bool neutral) {
        if(!input_valid){leave();return false;}
        if(draws_rank()&&!available)release();
        if(owner_==MenuOwner::Opening&&++opening_ticks_>30)release();
        if(owner_==MenuOwner::Rank&&!frame_fresh)release();
        if(owner_==MenuOwner::Drain){
            if(neutral)leave();
            return true; // even the neutral release frame is consumed
        }
        return draws_rank();
    }
};
}
