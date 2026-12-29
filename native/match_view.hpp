#pragma once
#include "ui_language.hpp"
#include "panel_model.hpp"
#include <array>
#include <algorithm>
#include <limits>
#include <cstdlib>
#include <string>
#include <vector>
namespace sokurank {
struct MatchUi {
    bool enabled=false,fresh=false,used=false,continuous=false,rearm=false,auto_search=false;
    std::wstring state,mode,mid,rematch,reason;
    bool recovered=false;
    bool ping_allowed=true;
};
struct MatchButton { Hit hit; const wchar_t* label; const char* command; };
inline bool retry_open(const std::wstring& s){return s==L"available"||s==L"invited";}
inline bool retry_cancel(const std::wstring& s){return s==L"waiting"||s==L"restart"||s==L"invited";}
inline bool next_open(const std::wstring& s){return s==L"available"||s==L"unavailable";}
inline bool route_preference_editable(const MatchUi& s){
    if(!s.enabled||!s.fresh||s.auto_search)return false;
    if(s.state==L"complete")return next_open(s.rematch);
    return !s.used&&(s.state==L"idle"||s.state==L"cancelled"||s.state==L"expired"||s.state==L"failed");
}
inline bool terminal_searchable(const MatchUi& s){
    if(!s.rearm||s.recovered||s.auto_search)return false;
    if(s.state==L"complete"||(s.state==L"disputed"&&(s.reason==L"desync_reported"||s.reason==L"game_interrupted")))return next_open(s.rematch);
    return s.state==L"cancelled"||s.state==L"expired"||s.state==L"disputed";
}
inline bool search_screen(Screen screen){return screen==Screen::Ranked||screen==Screen::Free;}
// One model for rendering, mouse hit-testing and keyboard/pad activation.
inline std::vector<MatchButton> match_buttons(const MatchUi& s,Screen screen){
    std::vector<MatchButton> out;
    if(!s.enabled||!s.fresh||(screen!=Screen::Ranked&&screen!=Screen::Free))return out;
    auto add=[&](Hit h,const wchar_t* label,const char* cmd){out.push_back({h,label,cmd});};
    const auto mode=screen==Screen::Ranked?L"ranked":L"free";
    const bool idle=s.state==L"idle"||s.state==L"cancelled"||s.state==L"expired"||s.state==L"failed";
    // Fresh start has no old match ID; terminal used sessions must match mode.
    if(idle&&!s.used){
        add(Hit::DemoPrimary,tr(L"対戦相手を検索"),screen==Screen::Ranked?"start_ranked":"start_free");
        if(s.continuous&&s.state==L"idle")add(Hit::DemoExtra,s.auto_search?tr(L"自動検索を停止"):tr(L"自動検索を有効化"),s.auto_search?"auto_off":"auto_on");
        return out;
    }
    if(s.mode!=mode&&terminal_searchable(s)){
        add(Hit::DemoPrimary,tr(L"対戦相手を検索"),screen==Screen::Ranked?"start_ranked":"start_free");
        return out;
    }
    if(s.mode!=mode||s.mid==L"-"){
        if(s.mode==mode&&s.state==L"waiting"){add(Hit::DemoAbort,tr(L"検索中止"),"cancel");if(s.auto_search)add(Hit::DemoExtra,tr(L"自動検索停止"),"auto_off");}
        return out;
    }
    if(s.state==L"waiting"){add(Hit::DemoAbort,tr(L"検索中止"),"cancel");if(s.auto_search)add(Hit::DemoExtra,tr(L"自動検索停止"),"auto_off");return out;}
    if(s.state==L"approval"){if(s.ping_allowed)add(Hit::DemoPrimary,tr(L"対戦を承認"),"accept");add(Hit::DemoSecondary,tr(L"辞退"),"decline");}
    else if(s.state==L"probing"||s.state==L"waiting_peer")add(Hit::DemoSecondary,tr(L"辞退"),"decline");
    else if(s.state==L"ready"&&!s.used)add(Hit::DemoAbort,tr(L"接続前中止"),"cancel");
    else if(s.state==L"complete"|| (s.state==L"disputed"&&(s.reason==L"desync_reported"||s.reason==L"game_interrupted"))){
        if(retry_open(s.rematch))add(Hit::DemoPrimary,s.rematch==L"invited"?tr(L"再戦を承認"):tr(L"同じ相手と再戦"),"rematch");
        else if(!s.recovered&&s.state==L"disputed"&&s.rematch==L"restart")add(Hit::DemoPrimary,tr(L"再起動して再戦"),"restart_retry");
        if(retry_cancel(s.rematch))add(Hit::DemoSecondary,tr(L"再戦取消"),"rematch_cancel");
        if(s.recovered&&next_open(s.rematch))add(Hit::DemoAbort,tr(L"復旧を終了"),"recovery_dismiss");
        else if(s.rearm&&next_open(s.rematch))add(Hit::DemoAbort,tr(L"次の相手"),"next");
        if(s.continuous&&s.state==L"complete")add(Hit::DemoExtra,s.auto_search?tr(L"自動検索を停止"):tr(L"自動検索を有効化"),s.auto_search?"auto_off":"auto_on");
    }else if(s.state==L"rearming"||s.state==L"restart_required"){
        if((s.reason==L"desync_reported"||s.reason==L"game_interrupted")&&s.rematch==L"restart"){
            if(!s.recovered)add(Hit::DemoPrimary,tr(L"再起動して再戦"),"restart_retry");
            add(Hit::DemoSecondary,tr(L"再戦取消"),"rematch_cancel");
        }
        if(s.state==L"rearming"&&s.auto_search)add(Hit::DemoExtra,tr(L"自動検索停止"),"auto_off");
    }else if(s.state==L"waiting_rematch")add(Hit::DemoAbort,tr(L"再戦取消"),"rematch_cancel");
    else if(s.rearm)add(Hit::DemoPrimary,tr(L"次の相手を検索"),"next");
    return out;
}
inline Screen active_match_screen(const MatchUi& s,Screen requested){
    if(!s.enabled||!s.fresh||(requested!=Screen::Ranked&&requested!=Screen::Free))return requested;
    if(!s.used&&(s.state==L"idle"||s.state==L"cancelled"||s.state==L"expired"||s.state==L"failed"))return requested;
    if(terminal_searchable(s))return requested;
    if(s.mode==L"ranked")return Screen::Ranked;
    if(s.mode==L"free")return Screen::Free;
    return requested;
}
struct Rect {int l,t,r,b;};
inline Rect rect_for(Hit h,Screen s){
    switch(h){
        case Hit::Ranked:return {14,48,306,86};case Hit::Free:return {14,90,306,128};
        case Hit::Ranking:return {14,132,306,170};case Hit::History:return {14,174,306,212};
        case Hit::Config:return {14,216,306,254};case Hit::Characters:return {14,258,306,296};
        case Hit::DelayDown:return {208,48,248,84};case Hit::DelayUp:return {264,48,304,84};
        case Hit::RollbackDown:return {208,88,248,124};case Hit::RollbackUp:return {264,88,304,124};
        case Hit::TargetDown:return {208,128,248,164};case Hit::TargetUp:return {264,128,304,164};
        case Hit::Auto:case Hit::DemoPrimary:return {14,174,306,208};
        case Hit::AvoidRepeat:case Hit::Stats:case Hit::DemoSecondary:return {14,212,306,246};
        case Hit::Save:return {14,254,156,286};
        case Hit::OnlineSettings:return {164,254,306,286};
        case Hit::SystemSettings:return {14,150,156,174};
        case Hit::Diagnostics:return s==Screen::Online?Rect{164,150,306,174}:Rect{14,302,156,338};
        case Hit::DiagnosticSave:return {14,254,306,286};
        case Hit::SwitchInvite:return {14,88,306,124};
        case Hit::SignOut:return {14,128,306,164};
        case Hit::SafeRestart:return {14,174,306,208};
        case Hit::DisplayOriginal:return {14,212,306,246};
        case Hit::DisplayBorderless:return {14,254,306,286};
        case Hit::PingLimit:case Hit::AuthRetry:return {14,174,306,208};
        case Hit::RouteRelay:return {14,212,306,246};
        case Hit::RouteDirect:return {14,254,306,286};
        case Hit::DashFilter:return {14,110,156,134};
        case Hit::DashRefresh:return {164,110,306,134};
        case Hit::FriendOpen:return {14,212,306,246};
        case Hit::FriendRandom:return {14,174,306,208};
        case Hit::FriendSearch:return {14,254,306,286};
        case Hit::FriendDigit0:case Hit::FriendDigit1:case Hit::FriendDigit2:case Hit::FriendDigit3:
        case Hit::FriendDigit4:case Hit::FriendDigit5:case Hit::FriendDigit6:case Hit::FriendDigit7:{
            int index=static_cast<int>(h)-static_cast<int>(Hit::FriendDigit0);
            return {16+index*36,105,48+index*36,151};
        }
        case Hit::DemoAbort:case Hit::DashPrev:return {14,254,156,286};
        case Hit::DemoExtra:case Hit::DashNext:return {164,254,306,286};
        case Hit::LanguageOpen:return {14,302,156,338};
        case Hit::LanguageJa:return {14,88,306,124};
        case Hit::LanguageEn:return {14,132,306,168};
        case Hit::LanguageZh:return {14,176,306,212};
        case Hit::Back:return (s==Screen::Ranked||s==Screen::Free||s==Screen::Config)?Rect{164,302,306,338}:Rect{14,302,306,338};
        case Hit::Original:return {14,302,306,338};
        default:return {0,0,0,0};
    }
}
inline Hit control_at(const std::vector<Hit>& hits,Screen s,int x,int y){
    for(auto h:hits){auto r=rect_for(h,s);if(x>=r.l&&x<r.r&&y>=r.t&&y<r.b)return h;}return Hit::None;
}
struct FocusNav {
    std::vector<Hit> controls;
    std::wstring context;
    int index=-1;
    Hit last_friend_digit=Hit::FriendDigit0;
    static bool is_digit(Hit h){return h>=Hit::FriendDigit0&&h<=Hit::FriendDigit7;}
    void synchronize(const std::vector<Hit>& next,const std::wstring& key){
        if(next!=controls||key!=context){
            auto old=key==context?current():Hit::None;
            if(key!=context)last_friend_digit=Hit::FriendDigit0;
            controls=next;context=key;select(old);
        }
    }
    Hit current()const{return index>=0&&index<(int)controls.size()?controls[index]:Hit::None;}
    void move(int dir){if(controls.empty())return;int n=(int)controls.size();index=index<0?(dir>0?0:n-1):(index+n+dir)%n;if(is_digit(current()))last_friend_digit=current();}
    // Follow on-screen geometry instead of the order controls were registered.
    // At the row boundary wrap to the opposite row; skip unavailable controls.
    void vertical(Screen s,int dir){
        if(controls.empty()||!dir)return;
        if(current()==Hit::None){move(dir);return;}
        auto r=rect_for(current(),s);
        const int current_y=r.t+r.b,current_x=r.l+r.r;
        int row=0;bool found=false;
        for(auto h:controls){
            auto c=rect_for(h,s);int y=c.t+c.b;
            if((dir>0?y>current_y:y<current_y)&&(!found||(dir>0?y<row:y>row))){row=y;found=true;}
        }
        if(!found){
            row=current_y;
            for(auto h:controls){auto c=rect_for(h,s);int y=c.t+c.b;if(dir>0?y<row:y>row)row=y;}
            if(row==current_y)return;
        }
        Hit best=Hit::None;int distance=std::numeric_limits<int>::max();
        for(auto h:controls){
            auto c=rect_for(h,s);if(c.t+c.b!=row)continue;
            if(s==Screen::Friend&&h==last_friend_digit){select(h);return;}
            int d=std::abs(c.l+c.r-current_x);
            if(d<distance){distance=d;best=h;}
        }
        if(best!=Hit::None)select(best);
    }
    void horizontal(Screen s,int dir){
        if(current()==Hit::None||!dir)return;
        auto r=rect_for(current(),s);
        Hit best=Hit::None;int distance=std::numeric_limits<int>::max();
        for(auto h:controls){
            auto c=rect_for(h,s);
            if(c.t!=r.t||c.b!=r.b)continue;
            if((dir<0&&c.r<=r.l)||(dir>0&&c.l>=r.r)){
                int d=dir<0?r.l-c.r:c.l-r.r;
                if(d<distance){best=h;distance=d;}
            }
        }
        if(best!=Hit::None)select(best);
    }
    bool enter_friend_digit(std::wstring& code,int digit){
        if(!is_digit(current())||digit<0||digit>9||code.size()!=8)return false;
        const int n=static_cast<int>(current())-static_cast<int>(Hit::FriendDigit0);
        code[n]=static_cast<wchar_t>(L'0'+digit);
        if(n<7)select(static_cast<Hit>(static_cast<int>(Hit::FriendDigit0)+n+1));
        return true;
    }
    void select(Hit h){auto it=std::find(controls.begin(),controls.end(),h);index=it==controls.end()?-1:(int)(it-controls.begin());if(index>=0&&is_digit(h))last_friend_digit=h;}
};
// Edge-triggered input. Require neutral sample after opening/refocus or reconnect.
struct NavEdges {
    bool neutral=false;unsigned previous=0;
    void reset(){neutral=false;previous=0;}
    unsigned feed(unsigned mask){
        if(!neutral){if(!mask)neutral=true;previous=mask;return 0;}
        const unsigned edge=mask&~previous;previous=mask;
        return edge&&(edge&(edge-1))==0&&mask==edge?edge:0;
    }
};
}
