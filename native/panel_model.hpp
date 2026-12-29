#pragma once
#include "menu_model.hpp"
#include <algorithm>
namespace sokurank {
enum class Screen { Main, Ranked, Free, Ranking, History, Config, Characters, Online, System, Diagnostics, Friend, Language };
enum class Hit { None, Ranked, Free, Ranking, History, Config, DelayDown, DelayUp,
    RollbackDown, RollbackUp, TargetDown, TargetUp, Auto, Stats, Save, Back, DemoPrimary, DemoSecondary, DemoAbort, DemoExtra, Characters, DashPrev, DashNext, Original, OnlineSettings, AuthRetry, RouteRelay, RouteDirect, SystemSettings, SwitchInvite, SignOut, SafeRestart, DisplayOriginal, DisplayBorderless, Diagnostics, DiagnosticSave, DashFilter, DashRefresh, PingLimit, AvoidRepeat, FriendOpen, FriendDigit0, FriendDigit1, FriendDigit2, FriendDigit3, FriendDigit4, FriendDigit5, FriendDigit6, FriendDigit7, FriendRandom, FriendSearch, LanguageOpen, LanguageJa, LanguageEn, LanguageZh };
struct Panel {
    Screen screen=Screen::Main;
    Screen diagnostics_from=Screen::Online;
    int page=0;int filter=0;
    NetplayPreferences saved{}, edit{};
    bool visible=true;
    bool saved_notice=false;
    bool save_error=false;
    bool save_requested=false;
    void start_session(NetplayPreferences prefs) {
        saved=edit=prefs; leave();
    }
    void leave() {
        screen=Screen::Main;diagnostics_from=Screen::Online;page=0;filter=0;visible=true;edit=saved;save_requested=false;saved_notice=false;save_error=false;
    }
    void toggle(){visible=!visible;}
    // 320x400 design coordinates: bottom notice strip is never interactive.
    static constexpr int width=320,height=400;
    Hit hit(int x,int y) const {
        if(x<0||x>=width||y<0||y>=height)return Hit::None;
        if(screen==Screen::Main && x>=14&&x<306 && y>=48 && y<300){
            static constexpr Hit rows[]={Hit::Ranked,Hit::Free,Hit::Ranking,Hit::History,Hit::Config,Hit::Characters};
            return (y-48)%42<38?rows[(y-48)/42]:Hit::None;
        }
        if(screen==Screen::Language&&x>=14&&x<306){
            if(y>=88&&y<124)return Hit::LanguageJa;
            if(y>=132&&y<168)return Hit::LanguageEn;
            if(y>=176&&y<212)return Hit::LanguageZh;
        }
        if(screen==Screen::Config){
            if(x>=14&&x<160&&y>=302&&y<338)return Hit::LanguageOpen;
            if(y>=48&&y<84)return x>=208&&x<248?Hit::DelayDown:x>=264&&x<304?Hit::DelayUp:Hit::None;
            if(y>=88&&y<124)return x>=208&&x<248?Hit::RollbackDown:x>=264&&x<304?Hit::RollbackUp:Hit::None;
            if(y>=128&&y<164)return x>=208&&x<248?Hit::TargetDown:x>=264&&x<304?Hit::TargetUp:Hit::None;
            if(x>=14&&x<306&&y>=174&&y<208)return Hit::Auto;
            if(x>=14&&x<306&&y>=212&&y<246)return Hit::Stats;
            if(x>=14&&x<306&&y>=254&&y<286)return x<160?Hit::Save:Hit::OnlineSettings;
        }
        if(screen==Screen::Online&&x>=14&&x<306){
            if(y>=150&&y<174)return x<160?Hit::SystemSettings:Hit::Diagnostics;
            if(y>=174&&y<208)return Hit::AuthRetry;
            if(y>=212&&y<246)return Hit::RouteRelay;
            if(y>=254&&y<286)return Hit::RouteDirect;
        }
        if(screen==Screen::System&&x>=14&&x<306){
            if(y>=88&&y<124)return Hit::SwitchInvite;
            if(y>=128&&y<164)return Hit::SignOut;
            if(y>=174&&y<208)return Hit::SafeRestart;
            if(y>=212&&y<246)return Hit::DisplayOriginal;
            if(y>=254&&y<286)return Hit::DisplayBorderless;
        }
        if((screen==Screen::Ranked||screen==Screen::Free)&&x>=14&&x<306){
            if(y>=174&&y<208)return Hit::DemoPrimary;
            if(y>=212&&y<246)return Hit::DemoSecondary;
            if(y>=254&&y<286)return x<160?Hit::DemoAbort:Hit::DemoExtra;
        }
        if((screen==Screen::Ranking||screen==Screen::History||screen==Screen::Characters)&&x>=14&&x<306){
            if(y>=110&&y<134)return x<160?(screen==Screen::Ranking?Hit::None:Hit::DashFilter):Hit::DashRefresh;
            if(y>=254&&y<286)return x<160?Hit::DashPrev:Hit::DashNext;
        }
        if(screen==Screen::Diagnostics&&x>=14&&x<306&&y>=254&&y<286)return Hit::DiagnosticSave;
        if(x>=14&&x<306&&y>=302&&y<338)return screen==Screen::Main?Hit::Original:((screen==Screen::Ranked||screen==Screen::Free)&&x<160?Hit::Diagnostics:Hit::Back);
        return Hit::None;
    }
    void activate(Hit h){
        if(h==Hit::None)return;
        if(h==Hit::Diagnostics&&(screen==Screen::Online||screen==Screen::Ranked||screen==Screen::Free)){diagnostics_from=screen;screen=Screen::Diagnostics;return;}
        if(h==Hit::Back){if(screen==Screen::Diagnostics){screen=diagnostics_from;return;}if(screen==Screen::Language){screen=Screen::Config;return;}if(screen==Screen::System){screen=Screen::Online;return;}if(screen==Screen::Online){screen=Screen::Config;return;}leave();return;}
        if(screen==Screen::Main){
            switch(h){
                case Hit::Ranked:screen=Screen::Ranked;break;
                case Hit::Free:screen=Screen::Free;break;
                case Hit::Ranking:screen=Screen::Ranking;break;
                case Hit::History:screen=Screen::History;break;
                case Hit::Config:screen=Screen::Config;edit=saved;break;
                case Hit::Characters:screen=Screen::Characters;break;
                default:break;
            }
            return;
        }
        if(h==Hit::DashPrev){page=std::max(0,page-1);return;}
        if(h==Hit::DashNext){page=std::min(7,page+1);return;}
        if(h==Hit::DashFilter&&(screen==Screen::History||screen==Screen::Characters)){filter=(filter+1)%(screen==Screen::History?3:2);page=0;return;}
        if(screen==Screen::Online&&h==Hit::SystemSettings){screen=Screen::System;return;}
        if(screen!=Screen::Config)return;
        if(h==Hit::LanguageOpen){screen=Screen::Language;return;}
        if(h==Hit::OnlineSettings){screen=Screen::Online;return;}
        saved_notice=false;save_error=false;
        switch(h){
            case Hit::DelayDown:edit.delay=std::max(0,edit.delay-1);break;
            case Hit::DelayUp:edit.delay=std::min(8,edit.delay+1);break;
            case Hit::RollbackDown:edit.rollback=std::max(0,edit.rollback-1);break;
            case Hit::RollbackUp:edit.rollback=std::min(15,edit.rollback+1);break;
            case Hit::TargetDown:edit.target=std::max(1,edit.target-1);break;
            case Hit::TargetUp:edit.target=std::min(3,edit.target+1);break;
            case Hit::Auto:edit.auto_delay=!edit.auto_delay;break;
            case Hit::Stats:edit.stats=!edit.stats;break;
            case Hit::Save:save_requested=edit.valid();break;
            default:break;
        }
    }
    void finish_save(bool ok){
        if(!save_requested)return;
        save_requested=false;saved_notice=ok;save_error=!ok;
        if(ok)saved=edit;
    }
};
}
