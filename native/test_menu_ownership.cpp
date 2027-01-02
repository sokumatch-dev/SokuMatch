#include "menu_ownership.hpp"
#include "connect_model.hpp"
#include "render_health.hpp"
#include "render_route.hpp"
#include "menu_navigation.hpp"
#include "match_view.hpp"
#include <cassert>
#include <iostream>
using namespace sokurank;
int main(){
    // OIOverlay's cached EndScene skips our vtable callback. Present must
    // choose the fallback only for frames without the normal callback.
    NativeMenuFallback native;
    for(int i=0;i<29;++i)assert(!native.candidate(false));
    assert(native.candidate(false));assert(!native.active());native.verified();
    assert(native.active()&&native.candidate(true));native.failed();assert(!native.active());
    for(int i=0;i<29;++i)assert(!native.candidate(false));
    assert(!native.candidate(true));assert(!native.candidate(false));native.reset();
    RenderRouteTracker route;
    assert(!route.fresh(1)&&route.begin_present());
    route.ready(RenderRoute::present,10);
    assert(route.fresh(510)&&!route.fresh(511)&&route.begin_present());
    route.saw_end();route.ready(RenderRoute::end_scene,20);
    assert(!route.begin_present());assert(route.begin_present());
    route.invalidate();assert(!route.fresh(21));
    route.saw_end();route.reset();assert(route.begin_present()&&!route.fresh(22));

    // Stock CMenuConnect root is independent of a stale submenu byte.
    // Depth 2 includes a root that was pushed above another title menu.
    for(unsigned depth: {1u,2u,3u}) {
        MenuLayout stock{};stock.vt=0x859300;stock.choice=0;
        for(unsigned sub=0;sub<256;++sub){
            stock.subchoice=static_cast<std::uint8_t>(sub);
            assert(active_connect_root(2,depth,true,stock.vt,stock.choice));
        }
        for(unsigned choice=1;choice<256;++choice)
            assert(!active_connect_root(2,depth,true,stock.vt,choice));
    }
    assert(!active_connect_root(2,0,true,0x859300,0));
    assert(!active_connect_root(2,1,false,0x859300,0));
    assert(!active_connect_root(1,1,true,0x859300,0));
    assert(!active_connect_root(2,1,true,0x859301,0));
    MenuOwnership owner;MenuNavigation nav;int native_updates=0;
    auto frame=[&](bool neutral,bool fresh=true,bool available=true,bool valid=true){
        bool blocked=owner.block_native(valid,available,fresh,neutral);
        if(!blocked)++native_updates;
        return blocked;
    };
    assert(!frame(true)); // native normal
    owner.open(true);assert(owner.draws_rank());
    assert(frame(false,false)); // held title confirmation is not passed through
    owner.rendered(true);assert(owner.owner()==MenuOwner::Rank);
    assert(frame(false));assert(frame(true));assert(native_updates==1);
    owner.release();assert(!owner.draws_rank());assert(frame(false));
    assert(frame(true));assert(owner.owner()==MenuOwner::Native);assert(!frame(false));
    assert(native_updates==2);
    owner.open(true);owner.rendered(false);assert(frame(true));assert(!frame(true));
    owner.open(true);owner.rendered(true);assert(frame(false,false));assert(owner.owner()==MenuOwner::Drain);
    assert(frame(true));assert(!frame(true));
    owner.open(true);assert(!frame(false,true,true,false));assert(!owner.draws_rank());
    owner.open(false);assert(!frame(true)); // unavailable
    assert(drawable_mode(RenderMode::windowed)&&drawable_mode(RenderMode::exclusive)&&!drawable_mode(RenderMode::unknown));
    owner.open(drawable_mode(RenderMode::exclusive));owner.rendered(true);assert(frame(true));
    assert(frame(true,true,drawable_mode(RenderMode::windowed))); // mode switch retains rendering
    assert(frame(true,true,drawable_mode(RenderMode::unknown))); // lost device drains
    assert(!frame(true));
    owner.open(true);for(int i=0;i<31;++i)assert(frame(false,false));assert(owner.owner()==MenuOwner::Drain);
    assert(frame(true));assert(!frame(true));
    owner.open(true);owner.rendered(true);owner.leave();assert(!owner.draws_rank()&&!frame(false)); // battle/submenu
    GameInput g{};g.a=1;assert(nav.feed(g)==Navigate::None);
    g={};assert(nav.feed(g)==Navigate::None);
    g.vertical=1;assert(nav.feed(g)==Navigate::Down);
    g.vertical=2;assert(nav.feed(g)==Navigate::None);
    g.vertical=42;assert(nav.feed(g)==Navigate::Down);
    assert(nav.feed(g)==Navigate::None);
    g={};nav.feed(g);g.horizontal=-1;assert(nav.feed(g)==Navigate::Left);
    g={};nav.feed(g);g.a=g.b=1;assert(nav.feed(g)==Navigate::None);
    g={};nav.feed(g);g.b=1;assert(nav.feed(g)==Navigate::Cancel);g.b=2;assert(nav.feed(g)==Navigate::None);
    nav.reset();g={};g.a=1;assert(nav.feed(g)==Navigate::None);
    g={};nav.feed(g);g.a=1;assert(nav.feed(g)==Navigate::Confirm);
    g={};nav.feed(g);g.c=-1;assert(!g.plausible()&&nav.feed(g)==Navigate::None);
    // Acquisition must survive a late device, reject a held action on
    // retries, back off failures and never reopen after explicit return.
    MenuRetry retry;retry.begin(true);
    assert(!retry.acquire(false,true,10));
    assert(!retry.acquire(true,false,20));
    assert(retry.acquire(true,true,30));
    assert(!retry.acquire(true,true,1529));
    assert(retry.acquire(true,true,1530));
    assert(retry.acquire(true,true,3030));
    assert(!retry.acquire(true,true,5000));
    assert(retry.acquire(true,true,13030));
    assert(!retry.acquire(true,true,23029));
    retry.success();assert(retry.acquire(true,true,23030));
    retry.cancel();assert(!retry.acquire(true,true,9000));
    nav.reset();g={};g.c=1;assert(nav.feed(g)==Navigate::None);
    g.a=1;g.vertical=1;assert(nav.feed(g)==Navigate::Confirm);
    g={};g.d=1;assert(nav.feed(g)==Navigate::None);
    g.b=1;assert(nav.feed(g)==Navigate::Cancel);
    g={};g.c=12;assert(g.menu_neutral()&&!g.neutral());
    Panel p;assert(p.hit(20,320)==Hit::Original);
    assert(control_at({Hit::Original},Screen::Main,20,320)==Hit::Original);
    // Visible background windowed rendering; no minimized or lost-device drawing.
    assert(menu_drawable(RenderMode::windowed,true,false));
    assert(menu_drawable(RenderMode::windowed,true,true));
    assert(!menu_drawable(RenderMode::windowed,false,false));
    assert(!menu_drawable(RenderMode::exclusive,true,false));
    assert(menu_drawable(RenderMode::exclusive,true,true));
    assert(!menu_drawable(RenderMode::unknown,true,true));
    DecimalEdges digits;
    assert(digits.feed(1u<<9)==-1); // held on focus/entry
    assert(digits.feed(0)==-1);
    assert(digits.feed(1u)==0);
    assert(digits.feed(1u)==-1); // held (including both banks for same digit)
    assert(digits.feed(1u|(1u<<2))==2); // overlapping next digit
    assert(digits.feed(0)==-1);
    assert(digits.feed((1u<<3)|(1u<<4))==-1); // ambiguous chord
    digits.reset();
    assert(digits.feed(1u<<5)==-1); // focus lost/re-entered field
    assert(digits.feed(0)==-1);
    assert(digits.feed(1u<<5)==5);
    FocusNav room;std::wstring code=L"99999999";
    std::vector<Hit> room_controls;
    for(int n=0;n<8;++n)room_controls.push_back(static_cast<Hit>(static_cast<int>(Hit::FriendDigit0)+n));
    room_controls.push_back(Hit::FriendSearch);
    room.synchronize(room_controls,L"room");room.select(Hit::FriendDigit0);
    for(int n=0;n<8;++n)assert(room.enter_friend_digit(code,n));
    assert(code==L"01234567"&&room.current()==Hit::FriendDigit7);
    assert(room.enter_friend_digit(code,0)&&code==L"01234560"&&room.current()==Hit::FriendDigit7);
    room.select(Hit::FriendSearch);assert(!room.enter_friend_digit(code,9));
    assert(code==L"01234560");
    std::cout<<"Exclusive menu ownership, background drawing and decimal input pass\n";
}
