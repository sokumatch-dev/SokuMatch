#include "match_view.hpp"
#include "diagnostic_view.hpp"
#include "dashboard_view.hpp"
#include <cassert>
#include <cstring>
#include <iostream>
using namespace sokurank;
bool has(const std::vector<MatchButton>& b,const char* command){for(auto x:b)if(std::strcmp(x.command,command)==0)return true;return false;}
int main(){
    MatchUi s; s.enabled=s.fresh=s.continuous=true;s.state=L"idle";s.mid=L"-";s.mode=L"none";
    assert(route_preference_editable(s));
    MatchUi result=s;result.state=L"complete";result.used=true;result.mid=L"prior";result.rematch=L"available";
    assert(route_preference_editable(result));
    result.auto_search=true;assert(!route_preference_editable(result));
    result.auto_search=false;result.rematch=L"waiting";assert(!route_preference_editable(result));
    result.state=L"connected";assert(!route_preference_editable(result));
    assert(search_screen(Screen::Ranked)&&search_screen(Screen::Free)&&!search_screen(Screen::Config));
    assert(has(match_buttons(s,Screen::Ranked),"start_ranked"));
    assert(has(match_buttons(s,Screen::Free),"start_free"));
    s.state=L"waiting";s.mode=L"ranked";
    assert(has(match_buttons(s,Screen::Ranked),"cancel"));
    assert(match_buttons(s,Screen::Free).empty());
    s.state=L"approval";s.mid=L"match";
    assert(has(match_buttons(s,Screen::Ranked),"accept"));
    assert(!has(match_buttons(s,Screen::Ranked),"next"));
    assert(match_buttons(s,Screen::Free).empty());
    s.fresh=false;assert(match_buttons(s,Screen::Ranked).empty());s.fresh=true;
    s.state=L"ready";s.used=true;assert(match_buttons(s,Screen::Ranked).empty());
    s.state=L"disputed";s.reason=L"desync_reported";s.rematch=L"restart";s.rearm=true;
    auto b=match_buttons(s,Screen::Ranked);
    assert(has(b,"restart_retry")&&has(b,"rematch_cancel")&&!has(b,"next"));
    s.state=L"rearming";assert(has(match_buttons(s,Screen::Ranked),"restart_retry"));
    s.state=L"restart_required";assert(has(match_buttons(s,Screen::Ranked),"restart_retry"));
    s.state=L"disputed";s.rematch=L"available";assert(has(match_buttons(s,Screen::Ranked),"rematch")&&has(match_buttons(s,Screen::Ranked),"next"));
    s.rematch=L"waiting";assert(!has(match_buttons(s,Screen::Ranked),"next"));
    s.recovered=true;s.rearm=false;s.rematch=L"available";
    assert(has(match_buttons(s,Screen::Ranked),"rematch")&&has(match_buttons(s,Screen::Ranked),"recovery_dismiss"));
    s.rematch=L"restart";assert(!has(match_buttons(s,Screen::Ranked),"restart_retry")&&!has(match_buttons(s,Screen::Ranked),"recovery_dismiss"));
    s.recovered=false;s.rearm=true;s.rematch=L"waiting";
    s.state=L"complete";s.rematch=L"available";assert(has(match_buttons(s,Screen::Ranked),"auto_on"));
    assert(active_match_screen(s,Screen::Free)==Screen::Free&&has(match_buttons(s,Screen::Free),"start_free"));
    s.state=L"dispatched";assert(active_match_screen(s,Screen::Free)==Screen::Ranked&&!has(match_buttons(s,Screen::Free),"start_free"));
    s.state=L"cancelled";s.used=false;assert(has(match_buttons(s,Screen::Free),"start_free"));
    std::vector<Hit> controls={Hit::DemoPrimary,Hit::DemoAbort,Hit::Back};
    assert(control_at(controls,Screen::Ranked,20,175)==Hit::DemoPrimary);
    assert(control_at(controls,Screen::Ranked,180,270)==Hit::None);
    assert(control_at(controls,Screen::Ranked,155,270)==Hit::DemoAbort);
    assert(control_at(controls,Screen::Ranked,157,270)==Hit::None);
    FocusNav f;f.synchronize(controls,L"first");assert(f.current()==Hit::None);
    f.move(1);assert(f.current()==Hit::DemoPrimary);f.move(-1);assert(f.current()==Hit::Back);
    f.synchronize(controls,L"new_match");assert(f.current()==Hit::None);
    f.select(Hit::DemoSecondary);assert(f.current()==Hit::None);
    f.select(Hit::Back);f.synchronize({Hit::Diagnostics,Hit::Back},L"new_match");assert(f.current()==Hit::Back);
    f.horizontal(Screen::Ranked,-1);assert(f.current()==Hit::Diagnostics);
    f.horizontal(Screen::Ranked,1);assert(f.current()==Hit::Back);
    // Free controls are registered in action order, not visual order.
    f.synchronize({Hit::DemoPrimary,Hit::DemoExtra,Hit::FriendOpen,Hit::Diagnostics,Hit::Back},L"free");
    f.select(Hit::DemoPrimary);
    f.vertical(Screen::Free,1);assert(f.current()==Hit::FriendOpen);
    f.vertical(Screen::Free,1);assert(f.current()==Hit::DemoExtra);
    f.vertical(Screen::Free,1);assert(f.current()==Hit::Back);
    f.horizontal(Screen::Free,-1);assert(f.current()==Hit::Diagnostics);
    f.vertical(Screen::Free,-1);assert(f.current()==Hit::DemoExtra);
    f.vertical(Screen::Free,-1);assert(f.current()==Hit::FriendOpen);
    f.vertical(Screen::Free,-1);assert(f.current()==Hit::DemoPrimary);
    f.synchronize({Hit::FriendDigit0,Hit::FriendDigit1,Hit::FriendDigit2,Hit::FriendDigit3,Hit::FriendDigit4,Hit::FriendDigit5,Hit::FriendDigit6,Hit::FriendDigit7,Hit::FriendRandom,Hit::FriendSearch,Hit::Back},L"friend");
    f.select(Hit::FriendDigit0);
    f.horizontal(Screen::Friend,1);assert(f.current()==Hit::FriendDigit1);
    f.horizontal(Screen::Friend,1);assert(f.current()==Hit::FriendDigit2);
    f.horizontal(Screen::Friend,1);assert(f.current()==Hit::FriendDigit3);
    f.horizontal(Screen::Friend,-1);assert(f.current()==Hit::FriendDigit2);
    f.vertical(Screen::Friend,1);assert(f.current()==Hit::FriendRandom);
    f.vertical(Screen::Friend,-1);assert(f.current()==Hit::FriendDigit2);
    f.vertical(Screen::Friend,1);assert(f.current()==Hit::FriendRandom);
    f.vertical(Screen::Friend,1);assert(f.current()==Hit::FriendSearch);
    f.vertical(Screen::Friend,1);assert(f.current()==Hit::Back);
    f.vertical(Screen::Friend,1);assert(f.current()==Hit::FriendDigit2);
    f.select(Hit::FriendDigit7);f.horizontal(Screen::Friend,1);assert(f.current()==Hit::FriendDigit7);
    f.select(Hit::FriendDigit0);f.horizontal(Screen::Friend,-1);assert(f.current()==Hit::FriendDigit0);
    // A temporarily unavailable search button is skipped vertically.
    f.synchronize({Hit::FriendDigit0,Hit::FriendDigit1,Hit::FriendRandom,Hit::Back},L"friend");
    f.select(Hit::FriendRandom);f.vertical(Screen::Friend,1);assert(f.current()==Hit::Back);
    s.state=L"waiting"; s.mode=L"ranked";assert(active_match_screen(s,Screen::Free)==Screen::Ranked);
    Panel p;p.activate(Hit::Ranked);p.activate(Hit::Diagnostics);assert(p.screen==Screen::Diagnostics);
    p.activate(Hit::Back);assert(p.screen==Screen::Ranked);
    assert(control_at({Hit::Diagnostics,Hit::Back},Screen::Ranked,20,310)==Hit::Diagnostics);
    assert(control_at({Hit::Diagnostics,Hit::Back},Screen::Ranked,200,310)==Hit::Back);
    assert(diagnostic_metric(L"12.5",100)==L"12.5");
    assert(diagnostic_metric(L"NaN",100)==L"未測定");
    assert(diagnostic_metric(L"1.2.3.4",100)==L"未測定");
    assert(diagnostic_metric(L"101",100)==L"未測定");
    assert(std::wstring(diagnostic_issue(L"secret"))==L"");
    Panel dash;dash.activate(Hit::History);
    StatusSnapshot snapshot{{L"hist_count",L"24"},{L"hist_rank_count",L"5"},{L"hist_free_count",L"0"},{L"updated_at",L"100"}};
    assert(dash_pages(snapshot,dash)==8);
    for(int n=0;n<9;n++)dash.activate(Hit::DashNext);
    assert(dash.page==7);dash.activate(Hit::DashFilter);assert(dash.page==0&&dash_prefix(dash)==L"hist_rank"&&dash_pages(snapshot,dash)==2);
    dash.activate(Hit::DashFilter);assert(dash_count(snapshot,dash)==0);
    assert(dash_fresh(snapshot,160)&&!dash_fresh(snapshot,161));
    assert(control_at({Hit::DashFilter,Hit::DashRefresh},Screen::History,170,120)==Hit::DashRefresh);
    s.state=L"waiting";s.mode=L"ranked";s.mid=L"-";s.auto_search=true;
    assert(has(match_buttons(s,Screen::Ranked),"auto_off"));
    s.state=L"approval";s.mode=L"ranked";s.mid=L"match";s.ping_allowed=false;
    assert(!has(match_buttons(s,Screen::Ranked),"accept")&&has(match_buttons(s,Screen::Ranked),"decline"));
    s.ping_allowed=true;assert(has(match_buttons(s,Screen::Ranked),"accept"));
    assert(control_at({Hit::PingLimit},Screen::Online,20,185)==Hit::PingLimit);
    NavEdges edges;assert(edges.feed(4)==0);assert(edges.feed(4)==0);assert(edges.feed(0)==0);
    assert(edges.feed(4)==4);assert(edges.feed(4)==0);assert(edges.feed(0)==0);
    assert(edges.feed(3)==0);assert(edges.feed(2)==0);assert(edges.feed(0)==0);assert(edges.feed(2)==2);
    edges.reset();assert(edges.feed(2)==0);
    // All localized labels are presentation-only; commands and hit targets stay stable.
    Panel lang;lang.activate(Hit::Config);lang.edit.delay=4;
    assert(lang.hit(20,320)==Hit::LanguageOpen);
    lang.activate(Hit::LanguageOpen);assert(lang.screen==Screen::Language);
    assert(control_at({Hit::LanguageJa,Hit::LanguageEn,Hit::LanguageZh},Screen::Language,20,145)==Hit::LanguageEn);
    lang.activate(Hit::Back);assert(lang.screen==Screen::Config&&lang.edit.delay==4);
    assert(parse_ui_language("en\n")==UiLanguage::English);
    assert(parse_ui_language("zh-CN\n")==UiLanguage::Chinese);
    assert(parse_ui_language("bad")==UiLanguage::Japanese);
    const auto ja=match_buttons(s,Screen::Ranked);
    for(auto locale:{UiLanguage::English,UiLanguage::Chinese}){
        ui_language=locale;
        auto translated=match_buttons(s,Screen::Ranked);
        assert(translated.size()==ja.size());
        for(size_t n=0;n<ja.size();++n){
            assert(ja[n].hit==translated[n].hit&&strcmp(ja[n].command,translated[n].command)==0);
            assert(std::wstring(ja[n].label)!=translated[n].label);
        }
        for(auto& row:ui_catalog) assert(std::wstring(tr(row.ja))== (locale==UiLanguage::English?row.en:row.zh));
    }
    ui_language=UiLanguage::Japanese;
    assert(std::wstring(tr(L"戻る"))==L"戻る");
    std::cout<<"Match view / input assertions passed\n";
}
