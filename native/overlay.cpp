// SokuRank original rendering/UI integration for stock Soku 1.10a.
// Scene/menu addresses derived from MIT InGameHostlist SokuMan.hpp.
// See docs/INGAMEHOSTLIST_LICENSE.txt. No upstream server code reused.
#include "overlay.hpp"
#include "version_text.hpp"
#include "panel_model.hpp"
#include "match_view.hpp"
#include "diagnostic_view.hpp"
#include "dashboard_view.hpp"
#include "connect_adapter.hpp"
#include "desync_model.hpp"
#include "display_model.hpp"
#include "menu_ownership.hpp"
#include "menu_navigation.hpp"
#include "menu_capture.hpp"
#include "status_snapshot.hpp"
#include "render_health_win.hpp"
#include "render_route.hpp"
#include "ranked_choice_input.hpp"
#include <cstdint>
#include <cstring>
#include <string>
#include <algorithm>
#include <ctime>
#include <sstream>
#include <random>

namespace {
using namespace sokurank;
std::wstring folder;
std::wstring friend_digits=L"00000000";
void random_friend_code(){try{std::random_device rng;std::uniform_int_distribution<int> d(0,9);do{for(auto& ch:friend_digits)ch=static_cast<wchar_t>(L'0'+d(rng));}while(friend_digits==L"00000000");}catch(...){friend_digits=L"00000000";}}
Panel panel;
FocusNav focus;
MenuNavigation keys;
DecimalEdges decimal_keys;
MenuOwnership ownership;
MenuRetry retry;
RankedChoiceInput ranked_choice_input;
std::uint64_t input_valid_frames=0,input_invalid_frames=0,menu_acquires=0;
std::uint64_t unavailable_frames=0,unfocused_frames=0,held_frames=0;
std::uint64_t unavailable_hooks=0,unavailable_end_slot=0,unavailable_window=0,unavailable_mode=0,end_scene_calls=0,f8_edges=0,f9_edges=0;
const char* menu_gate="not_observed";
std::uint64_t present_calls=0,present_fallback_calls=0,present_probe_failures=0;
RenderRouteTracker render_route;
NativeMenuFallback native_fallback;
std::uint64_t native_render_calls=0,native_probe_failures=0,native_draw_calls=0,native_capture_calls=0;
bool native_capture_pending=false;
bool in_present_fallback=false,fallback_scene_open=false;
bool shared_mode=false, hooks_ready=false, rank_preferred=true, last_toggle=false, last_f8=false;
bool had_focus=false, first_root_frame=false, last_input_f9=false;
std::uint64_t native_blocks=0,native_releases=0;
ULONGLONG last_panel_render=0;
std::uint64_t menu_frames=0,menu_failures=0,menu_actions=0,menu_returns=0;
ULONGLONG last_menu_note=0;
bool menu_observed=false,display_attempted=false;
std::string display_note;
int display_request=-1;
bool display_pending=false,display_owned=false,live_applied=false;
HWND display_owner=nullptr;
LONG original_style=0,original_ex=0,owned_style=0,owned_ex=0;
RECT original_rect{},owned_rect{};
using SettingsApply=unsigned(__cdecl*)(unsigned,unsigned,unsigned,unsigned,unsigned);
SettingsApply live_settings=nullptr;
bool was_menu=false, was_f8=false, was_f9=false, battle_hud=false;
using CreateFn=HRESULT (WINAPI*)(IDirect3D9*,UINT,D3DDEVTYPE,HWND,DWORD,D3DPRESENT_PARAMETERS*,IDirect3DDevice9**);
using EndFn=HRESULT (WINAPI*)(IDirect3DDevice9*);
using PresentFn=HRESULT (WINAPI*)(IDirect3DDevice9*,const RECT*,const RECT*,HWND,const RGNDATA*);
CreateFn real_create=nullptr;
EndFn real_end=nullptr;
PresentFn real_present=nullptr;
void** present_slot=nullptr;
IDirect3DDevice9* overlay_device=nullptr;
void** create_slot=nullptr;
void** end_slot=nullptr;
const char* attach_state="not_attempted";
ULONGLONG attach_note_tick=0;
unsigned attach_attempts=0;
HWND game_hwnd=nullptr;
RenderHealth render_health;
RenderMode render_mode=RenderMode::unknown;
GiurollDesyncQuery desync_query=nullptr;
DesyncDetector desync_detector;

// ReadProcessMemory on self: if an object is not readable during transition,
// the additional UI disappears instead of dereferencing an invalid pointer.
template<class T> bool get(std::uintptr_t addr,T& out) {
    SIZE_T n=0;
    return addr>0x10000 && ReadProcessMemory(GetCurrentProcess(),reinterpret_cast<void*>(addr),&out,sizeof(out),&n) && n==sizeof(out);
}
bool in_network_menu() {
    // Share the verified root predicate with native input and dispatch.
    return ObservedMenuRoot()||CurrentMenuRoot();
}
bool note(const wchar_t* name,const char* value) {
    const auto path=CaptureFilePath(folder+L"\\sokurank\\"+name);
    HANDLE f=CreateFileW(path.c_str(),GENERIC_WRITE,FILE_SHARE_READ,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(f==INVALID_HANDLE_VALUE)return false;
    DWORD n=0;auto size=static_cast<DWORD>(std::strlen(value));bool ok=WriteFile(f,value,size,&n,nullptr)&&n==size;CloseHandle(f);return ok;
}
void menu_note(bool force=false){
    auto tick=GetTickCount64();
    if(!force&&last_menu_note&&tick-last_menu_note<1000)return;
    last_menu_note=tick;
    const auto body="schema=1\nframes="+std::to_string(menu_frames)+"\nfailures="+std::to_string(menu_failures)+"\nactions="+std::to_string(menu_actions)+"\nreturns="+std::to_string(menu_returns)+"\n";
    note(L"menu-check.txt",body.c_str());
    const char* owner=ownership.owner()==MenuOwner::Rank?"rank":ownership.owner()==MenuOwner::Opening?"opening":ownership.owner()==MenuOwner::Drain?"drain":"native";
    const auto state=std::string("schema=1\nowner=")+owner+"\nblocked_native_updates="+std::to_string(native_blocks)+"\nreleased_frames="+std::to_string(native_releases)+"\n";
    note(L"menu-input-status.txt",state.c_str());
    const auto input_state=std::string("source=stock_selected_keymap\nvalid_frames=")+std::to_string(input_valid_frames)+"\ninvalid_frames="+std::to_string(input_invalid_frames)+"\nacquisitions="+std::to_string(menu_acquires)+"\nunavailable_frames="+std::to_string(unavailable_frames)+"\nunfocused_frames="+std::to_string(unfocused_frames)+"\nheld_frames="+std::to_string(held_frames)+"\n";
    const auto detail=input_state+"gate="+menu_gate+"\nunavailable_hooks="+std::to_string(unavailable_hooks)+"\nunavailable_end_slot="+std::to_string(unavailable_end_slot)+"\nunavailable_window="+std::to_string(unavailable_window)+"\nunavailable_mode="+std::to_string(unavailable_mode)+"\nend_scene_calls="+std::to_string(end_scene_calls)+"\nf8_edges="+std::to_string(f8_edges)+"\nf9_edges="+std::to_string(f9_edges)+"\n";
    const char* route=render_route.route()==RenderRoute::end_scene?"end_scene":render_route.route()==RenderRoute::present?"present":render_route.route()==RenderRoute::native_menu?"native_menu":"none";
    const auto routes=detail+"route="+route+"\npresent_calls="+std::to_string(present_calls)+"\npresent_fallback_calls="+std::to_string(present_fallback_calls)+"\npresent_probe_failures="+std::to_string(present_probe_failures)+"\nnative_render_calls="+std::to_string(native_render_calls)+"\nnative_probe_failures="+std::to_string(native_probe_failures)+"\nnative_draw_calls="+std::to_string(native_draw_calls)+"\nnative_capture_calls="+std::to_string(native_capture_calls)+"\n";
    note(L"menu-acquisition-status.txt",routes.c_str());
}
bool language_save_error=false;
std::wstring language_directory(){
    wchar_t path[32768]{};
    const auto n=GetEnvironmentVariableW(L"LOCALAPPDATA",path,32768);
    if(!n||n>=32768)return {};
    return std::wstring(path)+L"\\SokuMatch";
}
void load_language(){
    ui_language=UiLanguage::Japanese;
    auto dir=language_directory();if(dir.empty())return;
    auto path=dir+L"\\overlay-language.txt";
    HANDLE h=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return;
    char value[16]{};DWORD n=0;
    bool ok=ReadFile(h,value,sizeof(value),&n,nullptr)&&n<sizeof(value);
    CloseHandle(h);
    if(ok)ui_language=parse_ui_language(std::string_view(value,n));
}
bool save_language(UiLanguage lang){
    auto dir=language_directory();if(dir.empty())return false;
    if(!CreateDirectoryW(dir.c_str(),nullptr)&&GetLastError()!=ERROR_ALREADY_EXISTS)return false;
    auto path=dir+L"\\overlay-language.txt";
    auto tmp=path+L"."+std::to_wstring(GetCurrentProcessId())+L".tmp";
    HANDLE h=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return false;
    auto value=ui_language_code(lang);auto size=static_cast<DWORD>(std::strlen(value));DWORD n=0;
    bool ok=WriteFile(h,value,size,&n,nullptr)&&n==size&&FlushFileBuffers(h);
    CloseHandle(h);
    if(ok)ok=MoveFileExW(tmp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=0;
    if(!ok)DeleteFileW(tmp.c_str());
    if(ok)ui_language=lang;
    return ok;
}
void load_prefs(){
    load_language();
    auto p=folder+L"\\sokurank\\giuroll.ini";
    auto read=[&](const wchar_t* k,int d){return static_cast<int>(GetPrivateProfileIntW(L"Netplay",k,d,p.c_str()));};
    auto flag=[&](const wchar_t* k){wchar_t v[12]{};GetPrivateProfileStringW(L"Netplay",k,L"yes",v,12,p.c_str());return _wcsicmp(v,L"yes")==0;};
    NetplayPreferences prefs;
    prefs.delay=read(L"default_delay",2);prefs.rollback=read(L"max_rollback_preference",2);
    prefs.target=read(L"auto_delay_rollback",1);prefs.auto_delay=flag(L"enable_auto_delay");prefs.stats=false;
    panel.start_session(prefs.valid()?prefs:NetplayPreferences{});
}
bool save_pending(){
    if(!panel.edit.valid())return false;
    const auto& s=panel.edit;
    const std::string content="schema=1\ndelay="+std::to_string(s.delay)+"\nrollback="+std::to_string(s.rollback)
        +"\ntarget="+std::to_string(s.target)+"\nauto="+(s.auto_delay?"1":"0")+"\nstats="+(s.stats?"1":"0")+"\n";
    const auto tmp=folder+L"\\sokurank\\pending-network.tmp";
    const auto path=folder+L"\\sokurank\\pending-network.txt";
    HANDLE h=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return false;
    DWORD n=0;
    bool ok=WriteFile(h,content.data(),static_cast<DWORD>(content.size()),&n,nullptr)&&n==content.size()&&FlushFileBuffers(h);
    CloseHandle(h);
    if(ok)ok=MoveFileExW(tmp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=0;
    if(!ok)DeleteFileW(tmp.c_str());
    return ok;
}

void fill(HDC dc,int l,int t,int r,int b,COLORREF c){
    RECT rc{l,t,r,b};HBRUSH brush=CreateSolidBrush(c);if(brush){FillRect(dc,&rc,brush);DeleteObject(brush);}
}
void label(HDC dc,int l,int t,int r,int b,const wchar_t* text,COLORREF c=RGB(239,231,211),UINT align=DT_LEFT){
    RECT rc{l,t,r,b},shadow{l+1,t+1,r+1,b+1};
    const auto flags=align|DT_SINGLELINE|DT_VCENTER|DT_NOPREFIX|DT_END_ELLIPSIS;
    HFONT fitted=nullptr;HGDIOBJ prior=nullptr;
    SIZE extent{};LOGFONTW lf{};
    if(ui_language!=UiLanguage::Japanese&&GetTextExtentPoint32W(dc,text,static_cast<int>(wcslen(text)),&extent)&&extent.cx>r-l&&
        GetObjectW(GetCurrentObject(dc,OBJ_FONT),sizeof(lf),&lf)&&lf.lfHeight< -10){
        lf.lfHeight=-(std::max)(10,static_cast<int>(-lf.lfHeight*(r-l)/extent.cx));
        fitted=CreateFontIndirectW(&lf);if(fitted)prior=SelectObject(dc,fitted);
    }
    SetTextColor(dc,RGB(10,14,17));DrawTextW(dc,text,-1,&shadow,flags);
    SetTextColor(dc,c);DrawTextW(dc,text,-1,&rc,flags);
    if(prior)SelectObject(dc,prior);if(fitted)DeleteObject(fitted);
}
void button(HDC dc,int y,const wchar_t* title){
    fill(dc,14,y+2,306,y+36,RGB(49,53,54));
    fill(dc,14,y+36,306,y+37,RGB(91,84,69));
    label(dc,27,y,295,y+38,title);
}
void step(HDC dc,int y,const wchar_t* key,int number){
    label(dc,14,y,176,y+36,key);
    fill(dc,208,y,248,y+36,RGB(49,53,54));fill(dc,264,y,304,y+36,RGB(49,53,54));
    label(dc,208,y,248,y+36,L"-",RGB(239,231,211),DT_CENTER);
    label(dc,264,y,304,y+36,L"+",RGB(239,231,211),DT_CENTER);
    auto value=std::to_wstring(number);label(dc,178,y,208,y+36,value.c_str(),RGB(223,195,137),DT_CENTER);
}
// Explicit LOCAL DEMO bridge only. No game connection command is accepted.
struct DemoStatus {
    std::wstring state=L"offline",mode=L"none";
    int rating=1500,opponent=1500,wins=0,losses=0,delta=0;
};
DemoStatus demo;
ULONGLONG status_tick=0;
void refresh_demo(){
    ULONGLONG now=GetTickCount64();
    if(status_tick&&now-status_tick<200)return;
    status_tick=now;
    auto path=folder+L"\\sokurank\\match-demo-status.ini";
    auto str=[&](const wchar_t* k,const wchar_t* d){wchar_t value[32]{};GetPrivateProfileStringW(L"Demo",k,d,value,32,path.c_str());return std::wstring(value);};
    auto num=[&](const wchar_t* k,int d){return static_cast<int>(GetPrivateProfileIntW(L"Demo",k,d,path.c_str()));};
    auto state=str(L"state",L"offline");
    if(state!=L"idle"&&state!=L"offered"&&state!=L"ready"&&state!=L"playing"&&state!=L"complete"&&state!=L"cancelled"&&state!=L"expired"&&state!=L"disputed"&&state!=L"maintenance")state=L"offline";
    demo.state=state;demo.mode=str(L"mode",L"none");demo.rating=num(L"rating",1500);demo.opponent=num(L"opponent_rating",1500);
    demo.wins=num(L"wins",0);demo.losses=num(L"losses",0);demo.delta=num(L"delta",0);
}
bool send_demo(const char* command){
    const auto dir=folder+L"\\sokurank\\";
    auto path=dir+L"match-demo-request.txt", processing=dir+L"match-demo-processing.txt",tmp=dir+L"match-demo-request.tmp";
    if(GetFileAttributesW(path.c_str())!=INVALID_FILE_ATTRIBUTES||GetFileAttributesW(processing.c_str())!=INVALID_FILE_ATTRIBUTES)return false;
    HANDLE h=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return false;
    DWORD n=0;bool ok=WriteFile(h,command,static_cast<DWORD>(std::strlen(command)),&n,nullptr)&&n==std::strlen(command)&&FlushFileBuffers(h);
    CloseHandle(h);if(ok)ok=MoveFileExW(tmp.c_str(),path.c_str(),MOVEFILE_WRITE_THROUGH)!=0;
    if(!ok)DeleteFileW(tmp.c_str());return ok;
}
void demo_action(Hit hit){
    if(panel.screen!=Screen::Ranked&&panel.screen!=Screen::Free)return;
    const bool active=demo.state==L"offered"||demo.state==L"ready"||demo.state==L"playing";
    if(demo.state==L"offline")return;
    if((hit==Hit::DemoAbort||hit==Hit::DemoExtra)&&active){send_demo("abort");return;}
    const std::wstring mode=panel.screen==Screen::Ranked?L"ranked":L"free";
    if(active&&demo.mode!=mode)return;
    if(hit==Hit::DemoPrimary){
        if(!active)send_demo(panel.screen==Screen::Ranked?"start_ranked":"start_free");
        else if(demo.state==L"offered")send_demo("accept");
        else if(demo.state==L"playing")send_demo("win");
    }
    if(hit==Hit::DemoSecondary){
        if(demo.state==L"offered")send_demo("decline");
        else if(demo.state==L"playing")send_demo("loss");
    }
}

struct IntegrationStatus {
    bool friend_capable=false,ranked_test_environment=false;
    bool ranked_choice_pending=false,ranked_choice_ready=false,ranked_return_pending=false;
    std::wstring ranked_choice_ticket,ranked_choice_index,ranked_choice_own,ranked_choice_peer,ranked_choice_remaining,ranked_set_own,ranked_set_peer,ranked_return_remaining;
    std::wstring friend_room,queue_ranked,queue_free;
    std::wstring rank_rating,rank_wins,rank_losses,rank_rate,settled_game,settled_result,settled_own,settled_peer,settled_delta,settled_rating,search_duration,delivery_pending;
    bool enabled=false,used=false,peer_accepted=false,continuous=false,auto_search=false,rearm_available=false,recovered=false;
    std::wstring avoid_repeat,auth_state,auth_profile,force_relay,notice,dashboard_status,auto_remaining,ping_limit,ping_policy,rank_window,detector,recovery,remaining,search_elapsed,approval_remaining,state,mode,mid,opponent,role,ping,jitter,loss,message,result,score_own,score_peer,rating_before,rating_after,rating_delta,rematch,route,transport,rec_delay,rec_rollback,quality,coordinator,updated_at,live_rtt,live_loss,recovery_count,last_issue,terminal_reason,candidate_count,result_confirmation_count,result_review_remaining,opponent_rating;
} integration;
bool integration_read_ok=false;
bool read_snapshot(const std::wstring& path,const std::wstring& section,StatusSnapshot& snapshot){
    HANDLE h=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return false;
    LARGE_INTEGER size{};bool valid=GetFileSizeEx(h,&size)&&size.QuadPart>=4&&size.QuadPart<=65536;
    std::vector<unsigned char> bytes(valid?static_cast<size_t>(size.QuadPart):0);
    DWORD n=0;bool ok=valid&&ReadFile(h,bytes.data(),static_cast<DWORD>(bytes.size()),&n,nullptr)&&n==bytes.size();
    CloseHandle(h);return ok&&parse_status_snapshot(bytes,section,snapshot);
}
void refresh_integration(){
    static ULONGLONG last=0;auto now=GetTickCount64();
    if(last&&now-last<200)return;last=now;
    auto path=folder+L"\\sokurank\\integration-status.ini";
    // Once online is selected, never fall back to demo on a transient missing file.
    integration.enabled=integration.enabled||GetFileAttributesW(path.c_str())!=INVALID_FILE_ATTRIBUTES;
    if(!integration.enabled)return;
    StatusSnapshot snapshot;
    bool ok=read_snapshot(path,L"Integration",snapshot);
    static bool logged=false;
    if(!logged||ok!=integration_read_ok){logged=true;note(L"integration-read-status.txt",ok?"snapshot_ok\n":"snapshot_unavailable\n");}
    integration_read_ok=ok;
    if(!ok)return;
    auto read=[&](const wchar_t* k){auto i=snapshot.find(k);return i==snapshot.end()?std::wstring(L"-"):i->second;};
    integration.friend_capable=read(L"friend_capable")==L"1";integration.friend_room=read(L"friend_room");integration.avoid_repeat=read(L"avoid_repeat");integration.auth_state=read(L"auth_state");integration.auth_profile=read(L"auth_profile");integration.force_relay=read(L"force_relay");
    integration.ranked_test_environment=read(L"ranked_test_environment")==L"1";
    integration.ranked_choice_pending=read(L"ranked_choice_pending")==L"1";
    integration.ranked_choice_ready=read(L"ranked_choice_ready")==L"1";
    integration.ranked_return_pending=read(L"ranked_return_pending")==L"1";
    integration.ranked_choice_ticket=read(L"ranked_choice_ticket");integration.ranked_choice_index=read(L"ranked_choice_index");
    integration.ranked_choice_own=read(L"ranked_choice_own");integration.ranked_choice_peer=read(L"ranked_choice_peer");
    integration.ranked_choice_remaining=read(L"ranked_choice_remaining");integration.ranked_return_remaining=read(L"ranked_return_remaining");
    integration.ranked_set_own=read(L"ranked_set_own");integration.ranked_set_peer=read(L"ranked_set_peer");
    integration.queue_ranked=read(L"queue_ranked");integration.queue_free=read(L"queue_free");
    integration.rank_rating=read(L"rank_rating");integration.rank_wins=read(L"rank_wins");integration.rank_losses=read(L"rank_losses");integration.rank_rate=read(L"rank_rate");
    integration.settled_game=read(L"settled_game");integration.settled_result=read(L"settled_result");integration.settled_own=read(L"settled_own");integration.settled_peer=read(L"settled_peer");integration.settled_delta=read(L"settled_delta");integration.settled_rating=read(L"settled_rating");integration.search_duration=read(L"search_duration");integration.delivery_pending=read(L"delivery_pending");
    integration.state=read(L"state");integration.mode=read(L"mode");integration.mid=read(L"match_id");
    integration.opponent=read(L"opponent");integration.role=read(L"role");integration.ping=read(L"ping");
    integration.jitter=read(L"jitter");integration.loss=read(L"loss");integration.message=read(L"message");integration.notice=read(L"notice");integration.dashboard_status=read(L"dashboard_status");integration.auto_remaining=read(L"auto_remaining");integration.ping_limit=read(L"ping_limit");integration.ping_policy=read(L"ping_policy");integration.rank_window=read(L"rank_window");
    integration.result=read(L"result");integration.score_own=read(L"score_own");integration.score_peer=read(L"score_peer");
    integration.rating_before=read(L"rating_before");integration.rating_after=read(L"rating_after");integration.rating_delta=read(L"rating_delta");integration.rematch=read(L"rematch");
    integration.route=read(L"route");integration.transport=read(L"transport");integration.rec_delay=read(L"recommended_delay");integration.rec_rollback=read(L"recommended_rollback");integration.quality=read(L"quality");
    integration.continuous=read(L"continuous")==L"1";integration.auto_search=read(L"auto_search")==L"1";
    integration.detector=read(L"desync_detector");integration.recovery=read(L"recovery_stage");integration.remaining=read(L"rematch_remaining");integration.search_elapsed=read(L"search_elapsed");integration.approval_remaining=read(L"approval_remaining");integration.coordinator=read(L"coordinator");integration.updated_at=read(L"updated_at");integration.live_rtt=read(L"live_rtt");integration.live_loss=read(L"live_loss");integration.recovery_count=read(L"recovery_count");integration.last_issue=read(L"last_issue");integration.terminal_reason=read(L"terminal_reason");integration.rearm_available=read(L"rearm_available")==L"1";integration.recovered=read(L"recovered")==L"1";
    integration.candidate_count=read(L"candidate_count");integration.result_confirmation_count=read(L"result_confirmation_count");integration.result_review_remaining=read(L"result_review_remaining");integration.opponent_rating=read(L"opponent_rating");
    integration.used=read(L"used")==L"1";integration.peer_accepted=read(L"peer_accepted")==L"1";
}
bool send_integration(const char* action,const std::wstring& mid){
    if(std::strcmp(action,"start_friend")==0){
        if(mid.size()!=8||mid==L"00000000"||mid.find_first_not_of(L"0123456789")!=std::wstring::npos)return false;
    }else if(mid!=L"-"){
        if(mid.size()!=32)return false;
        for(auto c:mid)if(!((c>=L'0'&&c<=L'9')||(c>=L'a'&&c<=L'f')))return false;
    }
    std::string ascii_mid;ascii_mid.reserve(mid.size());
    for(wchar_t c:mid)ascii_mid.push_back(static_cast<char>(c)); // validated ASCII above
    std::string data=std::string(action)+"\n"+ascii_mid+"\n";
    const auto dir=folder+L"\\sokurank\\";
    const bool leaving=std::strcmp(action,"leave_search")==0;
    const auto marker=dir+L"leave-search-request.txt";
    auto path=leaving?marker:dir+L"integration-request.txt",tmp=dir+L"integration-request.tmp";
    if(GetFileAttributesW(marker.c_str())!=INVALID_FILE_ATTRIBUTES)return leaving;
    if(GetFileAttributesW((dir+L"integration-request.txt").c_str())!=INVALID_FILE_ATTRIBUTES||GetFileAttributesW((dir+L"integration-processing.txt").c_str())!=INVALID_FILE_ATTRIBUTES)return false;
    HANDLE h=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return false;
    DWORD n=0;bool ok=WriteFile(h,data.data(),static_cast<DWORD>(data.size()),&n,nullptr)&&n==data.size()&&FlushFileBuffers(h);
    CloseHandle(h);if(ok)ok=MoveFileExW(tmp.c_str(),path.c_str(),MOVEFILE_WRITE_THROUGH)!=0;
    if(!ok)DeleteFileW(tmp.c_str());return ok;
}
bool status_fresh(){
    try{auto age=std::time(nullptr)-std::stoll(integration.updated_at);return integration_read_ok&&age>=-2&&age<=10&&integration.coordinator==L"ready";}catch(...){return false;}
}
std::wstring queue_count(const std::wstring& value){
    return queue_count_text(value,status_fresh());
}
MatchUi view(){
    const auto& i=integration;
    return {i.enabled,status_fresh(),i.used,i.continuous,i.rearm_available,i.auto_search,i.state,i.mode,i.mid,i.rematch,i.terminal_reason,i.recovered,i.ping_policy==L"ok"||i.ping_policy==L"unlimited"};
}
bool friend_available(){const auto& i=integration;return i.friend_capable&&status_fresh()&&!i.used&&(i.state==L"idle"||i.state==L"cancelled"||i.state==L"expired"||i.state==L"failed");}
bool ping_policy_editable(){
    return status_fresh()&&integration.auth_state==L"authenticated"&&!integration.used&&
        (integration.state==L"idle"||integration.state==L"cancelled"||integration.state==L"expired"||integration.state==L"failed");
}
bool leave_search_pending=false;
void flush_leave_search(){
    if(leave_search_pending&&send_integration("leave_search",L"-"))leave_search_pending=false;
}
void leave_search(){
    if(integration.enabled){leave_search_pending=true;flush_leave_search();}
}
bool route_editable(){
    return !leave_search_pending&&integration.auth_state==L"authenticated"&&route_preference_editable(view());
}
void integration_action(Hit hit){
    if(panel.screen==Screen::Online){
        if(hit==Hit::PingLimit&&ping_policy_editable())send_integration("ping_limit_next",L"-");
        if(hit==Hit::AuthRetry&&integration_read_ok&&integration.auth_state==L"retry_available")send_integration("auth_retry",L"-");
        if(route_editable()){
            if(hit==Hit::RouteRelay)send_integration("route_relay",L"-");
            if(hit==Hit::RouteDirect)send_integration("route_direct",L"-");
        }
        return;
    }
    if(panel.screen==Screen::Main&&(hit==Hit::Ranking||hit==Hit::History||hit==Hit::Characters)){if(status_fresh())send_integration("dashboard",L"-");return;}
    for(const auto& b:match_buttons(view(),panel.screen)){
        if(b.hit!=hit)continue;
        std::string cmd=b.command;
        send_integration(b.command,(cmd=="start_ranked"||cmd=="start_free")?L"-":integration.mid);return;
    }
}
const StatusSnapshot& dashboard_snapshot(){
    static StatusSnapshot d;static ULONGLONG last=0;static UiLanguage previous=UiLanguage::Japanese;
    auto now=GetTickCount64();
    if(previous!=ui_language||!last||now-last>=250){
        previous=ui_language;last=now;StatusSnapshot next;
        const auto file=ui_language==UiLanguage::English?L"dashboard-status.en.ini":ui_language==UiLanguage::Chinese?L"dashboard-status.zh-CN.ini":L"dashboard-status.ini";
        if(read_snapshot(folder+L"\\sokurank\\"+file,L"Dashboard",next))d=std::move(next);
        else d.clear();
    }
    return d;
}
int pair_mode=0;
struct PairRow { std::wstring title,detail; };
const wchar_t* stat_modes[]={L"自分 総合",L"相性 総合",L"自分 ランク",L"相性 ランク",L"自分 フリー",L"相性 フリー"};
std::wstring stat_total;
std::wstring score_text(long long w,long long l){
    if(!w&&!l)return tr(L"0戦  0勝 0敗  --");
    auto pct=(1000*w+(w+l)/2)/(w+l);
    return std::to_wstring(w+l)+tr(L"戦 ")+std::to_wstring(w)+tr(L"勝 ")+std::to_wstring(l)+tr(L"敗 ")+std::to_wstring(pct/10)+L"."+std::to_wstring(pct%10)+L"%";
}
void calculate_stats(const std::string& data,int mode,std::vector<PairRow>& rows){
    const wchar_t* chars[]={tr(L"霊夢"),tr(L"魔理沙"),tr(L"咲夜"),tr(L"アリス"),tr(L"パチュリー"),tr(L"妖夢"),tr(L"レミリア"),tr(L"幽々子"),tr(L"紫"),tr(L"萃香"),tr(L"鈴仙"),tr(L"文"),tr(L"小町"),tr(L"衣玖"),tr(L"天子"),tr(L"早苗"),tr(L"チルノ"),tr(L"美鈴"),tr(L"空"),tr(L"諏訪子")};
    std::istringstream in(data);
    long long wins[20]{},losses[20]{},tw=0,tl=0;
    int a,b,rw,rl,fw,fl;
    while(in>>a>>b>>rw>>rl>>fw>>fl){
        if(a<0||a>=20||b<0||b>=20||rw<0||rl<0||fw<0||fl<0)continue;
        long long w=(mode<4?rw:0LL)+(mode<2||mode>=4?fw:0LL);
        long long l=(mode<4?rl:0LL)+(mode<2||mode>=4?fl:0LL);
        if(!w&&!l)continue;
        tw+=w;tl+=l;wins[a]+=w;losses[a]+=l;
        if(mode%2)rows.push_back({std::wstring(chars[a])+L" vs "+chars[b],score_text(w,l)});
    }
    if(!(mode%2))for(int i=0;i<20;i++){
        if(wins[i]+losses[i])rows.push_back({chars[i],score_text(wins[i],losses[i])});
    }
    stat_total=score_text(tw,tl);
}
const std::vector<PairRow>& pair_rows(){
    static std::vector<PairRow> rows;
    static int mode=-1; static UiLanguage last_lang=UiLanguage::Japanese;
    static ULONGLONG last=0;
    auto now=GetTickCount64();
    if(last_lang==ui_language && mode==pair_mode && last && now-last<500)return rows;
    last=now;last_lang=ui_language;mode=pair_mode;rows.clear();stat_total=tr(L"集計待ち");
    auto path=folder+L"\\sokurank\\matchups42.txt";
    HANDLE f=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(f==INVALID_HANDLE_VALUE)return rows;
    std::string data(32768,' ');DWORD n=0;
    BOOL ok=ReadFile(f,data.data(),32768,&n,nullptr);CloseHandle(f);
    if(!ok||n>=32768)return rows;
    data.resize(n);
    calculate_stats(data,mode,rows);
    return rows;
}
bool showing_pairs(){return panel.screen==Screen::Characters && pair_mode>=0;}
int dashboard_pages(){
    if(showing_pairs())return (std::max)(1,(static_cast<int>(pair_rows().size())+2)/3);
    return dash_pages(dashboard_snapshot(),panel);
}
std::wstring system_value(const wchar_t* k){
    static StatusSnapshot d;static ULONGLONG last=0;
    auto now=GetTickCount64();if(!last||now-last>=200){
        last=now;StatusSnapshot snapshot;
        if(read_snapshot(folder+L"\\sokurank\\system-status.ini",L"System",snapshot))d=std::move(snapshot);else d.clear();
    }
    auto i=d.find(k);return i==d.end()?L"-":i->second;
}
bool maintenance_available(){
    auto sys=system_value(L"state");if(sys==L"closing"||sys==L"dialog"||sys==L"-")return false;
    if(integration.enabled){
        const bool idle=(integration.state==L"idle"||integration.state==L"cancelled"||integration.state==L"expired")&&integration.mid==L"-"&&!integration.used;
        const bool settled=(integration.state==L"complete"||integration.state==L"cancelled"||integration.state==L"expired")&&integration.mid!=L"-"&&(integration.rematch==L"available"||integration.rematch==L"unavailable");
        return integration_read_ok&&(integration.auth_state==L"retry_available"||(status_fresh()&&!integration.auto_search&&(idle||settled)));
    }
    return demo.state==L"idle"||demo.state==L"complete"||demo.state==L"cancelled"||demo.state==L"expired"||demo.state==L"disputed";
}
void maintenance_action(Hit h){
    if(!maintenance_available())return;
    const char* cmd=nullptr;
    switch(h){
        case Hit::SwitchInvite:return;
        case Hit::SignOut:if(integration.enabled)cmd="maintenance_logout";break;
        case Hit::SafeRestart:cmd="maintenance_restart";break;
        case Hit::DisplayOriginal:
        case Hit::DisplayBorderless:
            if(h==Hit::DisplayBorderless&&system_value(L"windowresizer")==L"1")return;
            display_request=h==Hit::DisplayBorderless?1:0;display_pending=true;display_attempted=false;return;
        default:break;
    }
    if(cmd){if(integration.enabled)send_integration(cmd,L"-");else send_demo(cmd);}
}
// Close only our own game window, only while this in-game system page owns
// the network root. Never TerminateProcess, never close from a battle.
void maintenance_close(){
    if(system_value(L"state")!=L"closing"||!in_network_menu()||!ownership.draws_rank()||!game_hwnd||GetForegroundWindow()!=game_hwnd)return;
    DWORD pid=0;GetWindowThreadProcessId(game_hwnd,&pid);
    if(pid!=GetCurrentProcessId()||GetAncestor(game_hwnd,GA_ROOT)!=game_hwnd)return;
    auto path=folder+L"\\sokurank\\maintenance-approved.txt";
    HANDLE h=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return;
    char data[32]{};DWORD n=0;bool ok=ReadFile(h,data,sizeof(data),&n,nullptr)&&n==9&&std::memcmp(data,"SRMAINT1\n",9)==0;
    CloseHandle(h);
    if(!ok||!DeleteFileW(path.c_str()))return;
    if(PostMessageW(game_hwnd,WM_CLOSE,0,0))note(L"maintenance-posted.txt","SRMAINT1\n");
}
std::vector<Hit> controls(){
    using H=Hit;
    switch(panel.screen){
        case Screen::Main:return {H::Ranked,H::Free,H::Ranking,H::History,H::Config,H::Characters,H::Original};
        case Screen::Config:{
            std::vector<Hit> c{H::DelayUp,H::RollbackUp,H::TargetUp,H::Auto};
            if(ping_policy_editable())c.push_back(H::AvoidRepeat);
            c.insert(c.end(),{H::Save,H::OnlineSettings,H::LanguageOpen,H::Back});return c;
        }
        case Screen::Online:{
            std::vector<Hit> out{H::SystemSettings,H::Diagnostics};
            if(integration_read_ok&&integration.auth_state==L"retry_available")out.push_back(H::AuthRetry);
            else if(ping_policy_editable())out.push_back(H::PingLimit);
            if(route_editable()){out.push_back(H::RouteRelay);out.push_back(H::RouteDirect);}
            out.push_back(H::Back);return out;
        }
        case Screen::Language:return {H::LanguageJa,H::LanguageEn,H::LanguageZh,H::Back};
        case Screen::Diagnostics:return {H::DiagnosticSave,H::Back};
        case Screen::Friend:{
            std::vector<Hit> out{H::FriendDigit0,H::FriendDigit1,H::FriendDigit2,H::FriendDigit3,H::FriendDigit4,H::FriendDigit5,H::FriendDigit6,H::FriendDigit7,H::FriendRandom};
            if(friend_available()&&friend_digits!=L"00000000")out.push_back(H::FriendSearch);
            out.push_back(H::Back);return out;
        }
        case Screen::System:{
            std::vector<Hit> out;
            if(maintenance_available()){
                if(integration.enabled)out.push_back(H::SignOut);
                out.push_back(H::SafeRestart);out.push_back(H::DisplayOriginal);
                if(system_value(L"windowresizer")!=L"1")out.push_back(H::DisplayBorderless);
            }
            out.push_back(H::Back);return out;
        }
        case Screen::Ranking:case Screen::History:case Screen::Characters:
            if(integration.enabled||panel.screen==Screen::Characters){
                auto pages=dashboard_pages();panel.page=std::clamp(panel.page,0,pages-1);
                std::vector<Hit> hits;if(panel.screen!=Screen::Ranking)hits.push_back(H::DashFilter);if(status_fresh())hits.push_back(H::DashRefresh);if(panel.page>0)hits.push_back(H::DashPrev);if(panel.page+1<pages)hits.push_back(H::DashNext);hits.push_back(H::Back);return hits;
            }
            return {H::Back};
        default:break;
    }
    std::vector<Hit> out;
    if(integration.enabled){
        for(auto b:match_buttons(view(),panel.screen))out.push_back(b.hit);
        if(panel.screen==Screen::Free&&friend_available())out.push_back(H::FriendOpen);
    }else if(demo.state!=L"offline"&&demo.state!=L"maintenance"){
        bool active=demo.state==L"offered"||demo.state==L"ready"||demo.state==L"playing";
        bool other=active&&demo.mode!=(panel.screen==Screen::Ranked?L"ranked":L"free");
        if(!active||(!other&&(demo.state==L"offered"||demo.state==L"playing")))out.push_back(H::DemoPrimary);
        if(!other&&(demo.state==L"offered"||demo.state==L"playing"))out.push_back(H::DemoSecondary);
        if(active)out.push_back(H::DemoAbort);
    }
    out.push_back(H::Diagnostics);out.push_back(H::Back);return out;
}
void activate_control(Hit hit){
    if(hit==Hit::None)return;
    if(leave_search_pending&&hit!=Hit::Back)return;
    if(search_screen(panel.screen)&&(hit==Hit::Back||hit==Hit::Diagnostics))leave_search();
    if(hit==Hit::FriendOpen&&panel.screen==Screen::Free&&friend_available()){random_friend_code();panel.screen=Screen::Friend;return;}
    if(panel.screen==Screen::Friend){
        if(hit==Hit::Back){panel.screen=Screen::Free;return;}
        if(hit==Hit::FriendRandom){random_friend_code();return;}
        if(hit==Hit::FriendSearch){if(friend_available()&&send_integration("start_friend",friend_digits))panel.screen=Screen::Free;return;}
        int n=static_cast<int>(hit)-static_cast<int>(Hit::FriendDigit0);
        if(n>=0&&n<8)friend_digits[n]=static_cast<wchar_t>(L'0'+(friend_digits[n]-L'0'+1)%10);
        return;
    }
    if(hit==Hit::LanguageOpen){language_save_error=false;panel.activate(hit);return;}
    if(panel.screen==Screen::Language&&hit!=Hit::Back){
        if(hit==Hit::LanguageJa||hit==Hit::LanguageEn||hit==Hit::LanguageZh){
            auto lang=hit==Hit::LanguageJa?UiLanguage::Japanese:hit==Hit::LanguageEn?UiLanguage::English:UiLanguage::Chinese;
            language_save_error=!save_language(lang);
        }
        return;
    }
    if(hit==Hit::AvoidRepeat){
        if(ping_policy_editable())send_integration("avoid_repeat_toggle",L"-");
        return;
    }
    if(hit==Hit::Characters)pair_mode=0;
    if(panel.screen==Screen::Characters && hit==Hit::DashFilter){
        pair_mode=(pair_mode+1)%6;
        panel.page=0;return;
    }
    if(showing_pairs() && (hit==Hit::DashPrev||hit==Hit::DashNext)){
        panel.page=std::clamp(panel.page+(hit==Hit::DashPrev?-1:1),0,dashboard_pages()-1);return;
    }
    if(hit==Hit::DashRefresh&&(panel.screen==Screen::Ranking||panel.screen==Screen::History||panel.screen==Screen::Characters)){
        if(status_fresh())send_integration("dashboard",L"-");return;
    }
    if(hit==Hit::DiagnosticSave&&panel.screen==Screen::Diagnostics){
        auto dir=folder+L"\\sokurank\\";
        auto path=dir+L"diagnostic-export-request.txt";
        if(GetFileAttributesW(path.c_str())==INVALID_FILE_ATTRIBUTES){
            if(note(L"diagnostic-export-request.tmp","SRDIAG1\n"))
                MoveFileExW((dir+L"diagnostic-export-request.tmp").c_str(),path.c_str(),MOVEFILE_WRITE_THROUGH);
        }
        return;
    }
    if(panel.screen==Screen::System)maintenance_action(hit);
    else if(integration.enabled)integration_action(hit);else demo_action(hit);
    panel.activate(hit);
    if(hit==Hit::Ranked||hit==Hit::Free)panel.screen=active_match_screen(view(),panel.screen);
    if(panel.save_requested){
        bool saved=save_pending();live_applied=false;
        if(saved){
            const auto& v=panel.edit;
            if(!live_settings)note(L"giuroll-settings-api.txt","unavailable");
            else if(!in_network_menu()||!maintenance_available())note(L"giuroll-settings-api.txt","deferred");
            else {
                auto rc=live_settings(v.delay,v.rollback,v.target,v.auto_delay?1:0,v.stats?1:0);
                live_applied=rc==0;
                note(L"giuroll-settings-api.txt",live_applied?"applied": "rejected");
            }
        }
        panel.finish_save(saved);
    }
}
void paint_match_button(HDC dc,const MatchButton& b){
    auto r=rect_for(b.hit,panel.screen);
    const auto color=b.hit==Hit::DemoPrimary?RGB(54,80,68):RGB(49,53,54);
    fill(dc,r.l,r.t,r.r,r.b,color);
    label(dc,r.l+5,r.t,r.r-5,r.b,b.label,RGB(251,239,210),DT_CENTER);
}
std::wstring match_status(){
    auto& i=integration;
    if(!integration_read_ok)return tr(L"通信情報を再読込中…");
    if(i.message==L"ranked_temporarily_closed")return tr(L"ランクマッチは一時閉鎖中");
    if(i.message==L"ranked_set_finished_return")return tr(L"セット終了・メニューへ戻ってください");
    if(i.state==L"disputed"&&i.terminal_reason==L"peer_result_missing")return tr(L"結果報告不足・レート変動なし");
    if(i.message==L"maintenance")return tr(L"メンテナンス中・新規対戦停止");
    if(i.message==L"version_mismatch")return tr(L"バージョン不一致・再起動して更新");
    if(i.auth_state==L"retry_available")return tr(L"認証失敗：通信設定から再試行");
    if(i.auth_state==L"authenticating")return tr(L"オンライン認証中");
    if(i.state==L"maintenance")return tr(L"設定・再起動の確認中");
    if(i.coordinator==L"unavailable")return tr(L"サーバー接続失敗・再起動");
    if(i.coordinator==L"connecting")return tr(L"サーバーに接続中");
    if(i.coordinator==L"reconnecting")return tr(L"再接続中…");
    if(i.state==L"checking_rematch")return tr(L"対戦状態を確認中…");
    if(!status_fresh())return tr(L"通信状態を確認中・操作停止");
    if(i.mode!= (panel.screen==Screen::Ranked?L"ranked":L"free")&&i.mode!=L"none"&&i.state!=L"idle"&&i.used)return tr(L"別の対戦モードが進行中");
    if(i.notice==L"action_rejected"&&(i.state==L"idle"||i.state==L"waiting"||i.state==L"approval"||i.state==L"probing"))return diagnostic_issue(i.notice);
    if(i.state==L"idle")return tr(L"対戦相手を検索できます");
    if(i.state==L"waiting")return tr(L"対戦相手を検索中…");
    if(i.state==L"probing"&&i.message==L"relay_reconnecting")return tr(L"リレー接続を確認中…");
    if(i.state==L"probing"&&i.message==L"probe_retry")return tr(L"通信品質を再測定中…");
    if(i.state==L"probing")return tr(L"通信品質を測定中…");
    if(i.state==L"approval"&&i.ping_policy==L"over")return tr(L"許容Ping超過・辞退してください");
    if(i.state==L"approval"&&(i.ping_policy==L"unmeasured"||i.ping_policy==L"invalid"))return tr(L"Ping未確認／設定異常・承認不可");
    if(i.state==L"approval")return tr(L"推奨 D")+i.rec_delay+L"F / RB"+i.rec_rollback+L"F";
    if(i.state==L"waiting_peer")return tr(L"相手の承認を待機中");
    if(i.state==L"ready"&&i.message==L"relay_reconnecting")return tr(L"リレー復帰待ち・接続保留");
    if(i.state==L"ready")return tr(L"承認済み・接続準備中");
    if(i.state==L"host_auto_wait")return tr(L"ホスト待受を確認中");
    if(i.state==L"host_confirm")return tr(L"ランチャーで待受確認");
    if(i.state==L"dispatching")return tr(L"ゲームに接続指示中");
    if((i.state==L"connected"||i.state==L"dispatched")&&i.message==L"observation_gap")return tr(L"結果未検知・ネット対戦メニューへ戻る");
    if(i.state==L"dispatched"&&i.message==L"awaiting_peer_candidate")return tr(L"結果送信済み・相手の報告待ち");
    if(i.state==L"connected"){
        if(i.message==L"awaiting_native_return")return tr(L"対戦終了後、ネット対戦メニューへ戻ってください");
        if(i.message==L"reviewing_result")return tr(L"結果確認中  ")+i.result_review_remaining+tr(L"秒");
        if(i.message==L"awaiting_result_confirmation")return tr(L"双方の最終確認待ち");
        if(i.message==L"checking_desync_before_result")return tr(L"同期ズレを確認中");
        if(i.message==L"awaiting_peer_candidate")return tr(L"相手の勝敗報告を待機中");
        return tr(L"対戦開始を確認");
    }
    if(i.state==L"dispatched")return tr(L"接続指示済み・対戦開始待ち");
    if(i.state==L"disputed"&&i.terminal_reason==L"result_confirmation_timeout")return tr(L"結果確認期限切れ・変動なし");
    if(i.recovered&&i.state==L"disputed")return tr(L"前回対戦の復旧・結果保留");
    if((i.state==L"disputed"||i.state==L"cancelled")&&i.terminal_reason==L"server_restart")return tr(L"サーバー再起動・レート変動なし");
    if(i.state==L"disputed"&&i.terminal_reason==L"game_interrupted")return tr(L"対戦中断・レート変動なし");
    if(i.state==L"disputed")return i.terminal_reason==L"desync_reported"?tr(L"同期ズレ・レート変動なし"):tr(L"対戦結果は要確認");
    if(i.state==L"rearming")return tr(L"ネットワーク画面へ戻る");
    if(i.state==L"restart_required")return tr(L"再起動が必要・再戦または設定へ");
    if(i.state==L"checking_rematch")return i.message==L"connecting_coordinator"?tr(L"LANサーバーに接続中"):tr(L"再戦予約を確認中");
    if(i.state==L"waiting_rematch")return tr(L"相手の復帰を待機中");
    if(i.message==L"connection_failed_retry_relay")return tr(L"接続失敗・次回リレーで検索");
    if(i.message==L"connection_failed_retry")return tr(L"接続失敗・再検索できます");
    if(i.state==L"cancelled")return tr(L"対戦中止");
    if(i.state==L"expired")return tr(L"対戦期限切れ");
    if(i.state==L"failed"&&*diagnostic_issue(i.message))return diagnostic_issue(i.message);
    if(i.state==L"failed")return i.message==L"coordinator_unavailable"?tr(L"サーバー接続失敗・再起動"):tr(L"接続処理に失敗");
    if(i.state==L"complete"){if(i.auto_search&&(i.rematch==L"available"||i.rematch==L"unavailable"))return tr(L"自動再検索まで ")+i.auto_remaining+tr(L"秒");return tr(L"対戦結果を確認");}
    return tr(L"状態を確認中");
}
void draw_panel(HDC dc){
    const auto pale=RGB(192,189,174);
    // Original SokuRank palette: muted ink, parchment lettering, and a
    // subdued jade selection marker. No extracted or recreated game artwork.
    for(int y=0;y<Panel::height;y+=15)fill(dc,0,y,Panel::width,std::min(y+15,Panel::height),RGB(27+y/42,32+y/37,38+y/44));
    fill(dc,4,4,316,6,RGB(156,130,85));fill(dc,4,6,6,Panel::height-6,RGB(103,89,66));
    fill(dc,314,6,316,Panel::height-6,RGB(103,89,66));fill(dc,4,Panel::height-6,316,Panel::height-4,RGB(156,130,85));
    fill(dc,14,40,306,41,RGB(156,130,85));
    label(dc,18,8,210,37,tr(L"ネット対戦"),RGB(246,222,169));
    label(dc,210,6,302,25,L"SokuMatch",RGB(192,189,174),DT_RIGHT);
    // Both native entry paths use the version generated from the packaged Python version.
    LOGFONTW small_font{};
    HFONT version_font=nullptr;
    HGDIOBJ previous_font=nullptr;
    if(GetObjectW(GetCurrentObject(dc,OBJ_FONT),sizeof(small_font),&small_font)){
        small_font.lfHeight=-10;small_font.lfWeight=FW_NORMAL;
        version_font=CreateFontIndirectW(&small_font);
        if(version_font)previous_font=SelectObject(dc,version_font);
    }
    label(dc,210,25,302,39,SOKUMATCH_VERSION_TEXT,RGB(192,189,174),DT_RIGHT);
    if(previous_font)SelectObject(dc,previous_font);
    if(version_font)DeleteObject(version_font);
    if(panel.screen==Screen::Main){
        if(integration.enabled){
            auto ranked=tr(L"ランクマッチ  待機 ")+queue_count(integration.queue_ranked);
            auto free=tr(L"フリーマッチ  待機 ")+queue_count(integration.queue_free);
            button(dc,48,ranked.c_str());button(dc,90,free.c_str());
        }else{button(dc,48,tr(L"ランクマッチ"));button(dc,90,tr(L"フリーマッチ"));}
        button(dc,132,tr(L"ランキング"));
        button(dc,174,tr(L"対戦履歴"));button(dc,216,tr(L"通信設定"));
        button(dc,258,tr(L"キャラクター別戦績"));
        button(dc,300,tr(L"通常のネット対戦"));
    } else if(panel.screen==Screen::Friend){
        label(dc,14,48,306,76,tr(L"フレンド対戦"),RGB(223,195,137));
        label(dc,14,76,306,103,tr(L"同じ8桁を相手と入力"),pale);
        for(int n=0;n<8;n++){
            auto h=static_cast<Hit>(static_cast<int>(Hit::FriendDigit0)+n);auto r=rect_for(h,panel.screen);
            fill(dc,r.l,r.t,r.r,r.b,RGB(49,53,54));std::wstring digit(1,friend_digits[n]);label(dc,r.l,r.t,r.r,r.b,digit.c_str(),pale,DT_CENTER);
        }
        paint_match_button(dc,{Hit::FriendRandom,tr(L"番号を生成"),""});
        label(dc,14,212,306,246,tr(L"A: 数字変更 / 数字キー・テンキー入力"),pale);
        if(friend_available()&&friend_digits!=L"00000000")paint_match_button(dc,{Hit::FriendSearch,tr(L"この番号で検索"),""});
        else label(dc,14,254,306,286,tr(L"番号または接続状態を確認"),pale);
        fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));
    } else if(panel.screen==Screen::Config){
        const auto& s=panel.edit;
        step(dc,48,tr(L"ディレイ (F)"),s.delay);
        step(dc,88,tr(L"最大ロールバック (F)"),s.rollback);
        step(dc,128,tr(L"自動調整目標 (F)"),s.target);
        button(dc,174,s.auto_delay?tr(L"自動ディレイ ON"):tr(L"自動ディレイ OFF"));
        button(dc,212,integration.avoid_repeat==L"1"?tr(L"連続マッチング拒否 ON"):integration.avoid_repeat==L"0"?tr(L"連続マッチング拒否 OFF"):tr(L"連続マッチング拒否（未接続）"));
        fill(dc,14,254,156,286,RGB(62,78,61));label(dc,18,254,152,286,tr(L"保存"),RGB(255,255,255),DT_CENTER);
        fill(dc,164,254,306,286,RGB(49,53,54));label(dc,168,254,302,286,tr(L"認証・経路"),pale,DT_CENTER);
        if(panel.saved_notice)label(dc,14,286,306,302,live_applied?tr(L"即時反映・保存要求済み"):tr(L"保存要求済み・次回起動で反映"),RGB(118,228,176));
        else if(panel.save_error)label(dc,14,286,306,302,tr(L"保存できませんでした"),RGB(255,135,135));
        fill(dc,14,302,156,338,RGB(49,53,54));label(dc,18,302,152,338,tr(L"表示言語"),pale,DT_CENTER);
        fill(dc,164,302,306,338,RGB(49,53,54));label(dc,168,302,302,338,tr(L"戻る"),pale,DT_CENTER);
    } else if(panel.screen==Screen::Language){
        label(dc,14,48,306,76,tr(L"言語を選択"),RGB(223,195,137));
        const UiLanguage langs[]={UiLanguage::Japanese,UiLanguage::English,UiLanguage::Chinese};
        const Hit hits[]={Hit::LanguageJa,Hit::LanguageEn,Hit::LanguageZh};
        for(int n=0;n<3;n++){
            auto r=rect_for(hits[n],panel.screen);
            fill(dc,r.l,r.t,r.r,r.b,langs[n]==ui_language?RGB(62,78,61):RGB(49,53,54));
            // Select a language-specific font so all three choices remain legible.
            HFONT f=CreateFontW(-15,0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,ANTIALIASED_QUALITY,DEFAULT_PITCH,langs[n]==UiLanguage::Chinese?L"Microsoft YaHei":langs[n]==UiLanguage::Japanese?L"Meiryo":L"Segoe UI");
            auto prev=f?SelectObject(dc,f):nullptr;
            label(dc,r.l+8,r.t,r.r-8,r.b,ui_language_name(langs[n]),pale,DT_CENTER);
            if(prev)SelectObject(dc,prev);if(f)DeleteObject(f);
        }
        label(dc,14,226,306,250,tr(L"現在の言語"),pale);
        label(dc,14,250,306,274,ui_language_name(ui_language),pale);
        if(language_save_error)label(dc,14,274,306,300,tr(L"保存できません。再試行してください"),RGB(255,135,135));
        fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));
    } else if(panel.screen==Screen::Online){
        label(dc,14,48,306,76,tr(L"認証・接続経路"),RGB(223,195,137));
        auto profile=tr(L"公開名: ")+integration.auth_profile;
        label(dc,14,76,306,100,profile.c_str(),pale);
        const auto& a=integration.auth_state;
        auto status=integration.message==L"version_mismatch"?tr(L"バージョン不一致・更新が必要"):!integration.enabled?tr(L"オフライン（デモ）"):a==L"retry_available"?tr(L"認証失敗・再試行できます"):a==L"authenticating"?tr(L"認証中"):a==L"reconnecting"?tr(L"サーバー再接続中"):a==L"authenticated"&&status_fresh()?tr(L"認証済み"):a==L"restart_required"?tr(L"通信復旧には再起動が必要"):tr(L"通信確認中／未認証");
        label(dc,14,100,306,126,status,pale);
        label(dc,14,126,306,150,integration.force_relay==L"1"?tr(L"設定: リレー強制"):integration.force_relay==L"0"?tr(L"設定: P2P許可・リレー切替"):tr(L"経路設定なし"),pale);
        fill(dc,14,150,156,174,RGB(49,53,54));label(dc,18,150,152,174,tr(L"アカウント設定"),pale,DT_CENTER);
        fill(dc,164,150,306,174,RGB(49,53,54));label(dc,168,150,302,174,tr(L"通信診断"),pale,DT_CENTER);
        if(a==L"retry_available"&&integration_read_ok)button(dc,174,tr(L"認証を再試行"));
        else if(ping_policy_editable()){
            auto limit=integration.ping_policy==L"invalid"?std::wstring(tr(L"許容Ping: 設定修復")):integration.ping_limit==L"0"?std::wstring(tr(L"許容Ping: 制限なし")):tr(L"許容Ping: ")+integration.ping_limit+L"ms";
            button(dc,174,limit.c_str()); 
        }
        if(route_editable()){
            button(dc,212,tr(L"リレー強制"));
            fill(dc,14,254,306,286,RGB(49,53,54));label(dc,25,254,295,286,tr(L"P2P許可（相手にIP共有）"));
        }
        fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));
    } else if(panel.screen==Screen::Diagnostics){
        auto& i=integration;
        label(dc,14,48,306,76,tr(L"通信・起動診断"),RGB(223,195,137));
        label(dc,14,76,306,100,!i.enabled?tr(L"未接続（デモ）"):!status_fresh()?tr(L"通信情報未確認・数値非表示"):tr(L"サーバー接続済み"),pale);
        if(status_fresh()){
            auto route=std::wstring(tr(L"経路: "))+diagnostic_route(i.route);
            auto ping=tr(L"測定 Ping(ms) ")+diagnostic_metric(i.ping,60000)+tr(L" / 損失% ")+diagnostic_metric(i.loss,100);
            auto live=tr(L"稼働 RTT(ms) ")+diagnostic_metric(i.live_rtt,60000)+tr(L" / 損失% ")+diagnostic_metric(i.live_loss,100);
            auto retry=tr(L"ジッター ")+diagnostic_metric(i.jitter,60000)+tr(L" / 復旧 ")+diagnostic_metric(i.recovery_count,100000);
            label(dc,14,100,306,124,route.c_str(),pale);
            label(dc,14,124,306,148,ping.c_str(),pale);
            label(dc,14,148,306,172,live.c_str(),pale);
            label(dc,14,172,306,196,retry.c_str(),pale);
            auto issue=diagnostic_issue(i.terminal_reason);
            if(!*issue)issue=diagnostic_issue(i.message);
            if(!*issue)issue=diagnostic_issue(i.last_issue);
            label(dc,14,196,306,220,*issue?issue:tr(L"異常通知なし／未分類"),pale);
        }else{
            auto state=std::wstring(tr(L"サーバー: "))+diagnostic_coordinator(integration_read_ok?i.coordinator:L"");
            label(dc,14,100,306,124,state.c_str(),pale);
        }
        static StatusSnapshot d;static ULONGLONG last_diag=0;
        auto dir=folder+L"\\sokurank\\";
        auto now=GetTickCount64();
        if(!last_diag||now-last_diag>=250){last_diag=now;StatusSnapshot next;if(read_snapshot(dir+L"diagnostic-export-status.ini",L"Diagnostic",next))d=std::move(next);else d.clear();}
        auto state=d[L"status"];
        label(dc,14,220,306,248,GetFileAttributesW((dir+L"diagnostic-export-request.txt").c_str())!=INVALID_FILE_ATTRIBUTES?tr(L"保存処理中…"):state==L"saved"?tr(L"保存済み：セッションログ"):state==L"failed"?tr(L"保存失敗・再試行できます"):tr(L"IP・招待情報を含めず保存"),pale);
        fill(dc,14,254,306,286,RGB(49,53,54));label(dc,18,254,302,286,tr(L"共有用診断を保存"),pale,DT_CENTER);
        fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));
    } else if(panel.screen==Screen::System){
        label(dc,14,48,306,72,tr(L"アカウント・画面設定"),RGB(223,195,137));
        const auto mode=system_value(L"mode");const bool conflict=system_value(L"windowresizer")==L"1";
        label(dc,14,72,306,88,conflict?tr(L"既存WindowResizerを優先"):mode==L"borderless"?tr(L"画面: ボーダーレス"):tr(L"画面: 天則標準"),pale);
        if(maintenance_available()){
            label(dc,14,88,306,120,tr(L"Discord アカウント"),pale);
            if(integration.enabled)button(dc,128,tr(L"ログアウト（デモへ）"));
            button(dc,174,tr(L"保存済み設定で再起動"));
            button(dc,212,tr(L"天則標準の画面"));
            if(!conflict){fill(dc,14,254,306,286,RGB(49,53,54));label(dc,25,254,295,286,tr(L"ボーダーレス（即時）"));}
            auto state=system_value(L"state");
            if(state==L"cancelled")label(dc,14,286,306,302,tr(L"操作をキャンセルしました"),pale);
            else if(display_pending)label(dc,14,286,306,302,tr(L"安全なウィンドウ状態を待機中"),pale);
            else if(display_note=="display_conflict"||display_note=="borderless_restore_failed")label(dc,14,286,306,302,tr(L"画面変更を中止・既存MODを優先"),pale);
            else if(state==L"error"||state==L"blocked")label(dc,14,286,306,302,tr(L"設定適用できませんでした"),pale);
        }else{
            auto state=system_value(L"state");
            label(dc,14,112,306,148,state==L"closing"?tr(L"再起動を準備中…"):state==L"dialog"?tr(L"確認ダイアログを操作してください"):tr(L"対戦・検索終了後に操作できます"),pale);
        }
        fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));
    } else if((panel.screen==Screen::Ranking||panel.screen==Screen::History||panel.screen==Screen::Characters)&&
        (integration.enabled||panel.screen==Screen::Characters)){
        const auto& d=dashboard_snapshot();
        const auto title=integration.ranked_test_environment?tr(L"限定テスト戦績"):panel.screen==Screen::Ranking?tr(L"ランキング"):panel.screen==Screen::History?tr(L"対戦履歴"):tr(L"キャラクター別戦績");
        label(dc,14,44,306,64,title,RGB(223,195,137));
        auto summary=dash_get(d,L"summary");
        auto detail=dash_get(d,L"summary_detail");
        if(showing_pairs()&&!summary.empty()){
            pair_rows();
            summary=pair_mode<2?tr(L"総合戦績（ランク＋フリー）"):pair_mode<4?tr(L"ランク戦績（全キャラ）"):tr(L"フリー戦績（全キャラ）");
            detail=stat_total;
        }
        label(dc,14,64,306,82,summary.c_str(),pale);
        label(dc,14,82,306,100,detail.c_str(),pale);
        if(panel.screen!=Screen::Ranking){
            const wchar_t* f=panel.screen==Screen::History?(panel.filter==0?tr(L"全対戦"):panel.filter==1?tr(L"ランク"):tr(L"フリー")):tr(stat_modes[pair_mode]);
            fill(dc,14,110,156,134,RGB(49,53,54));label(dc,18,110,152,134,f,pale,DT_CENTER);
        }
        if(status_fresh()){fill(dc,164,110,306,134,RGB(49,53,54));label(dc,168,110,302,134,tr(L"更新"),pale,DT_CENTER);}
        auto prefix=dash_prefix(panel);
        if(summary.empty())label(dc,14,150,306,180,tr(L"戦績データ未取得"),pale);
        else if(showing_pairs()){
            const auto& rows=pair_rows();
            if(rows.empty())label(dc,14,150,306,180,tr(L"確定した対戦はありません"),pale);
            for(int j=0;j<3;++j){
                auto i=static_cast<size_t>(panel.page*3+j);if(i>=rows.size())break;
                int y=136+j*39;fill(dc,14,y,306,y+38,RGB(40,45,49));
                label(dc,18,y,302,y+19,rows[i].title.c_str());
                label(dc,18,y+19,302,y+38,rows[i].detail.c_str(),pale);
            }
        }
        else if(!dash_count(d,panel))label(dc,14,150,306,180,tr(L"対象データなし"),pale);
        else for(int j=0;j<dash_page_size;j++){
            auto key=prefix+std::to_wstring(panel.page*dash_page_size+j);
            auto value=dash_get(d,key),extra=dash_get(d,key+L"_detail");
            if(!value.empty()){
                int y=136+j*39;fill(dc,14,y,306,y+38,RGB(40,45,49));
                label(dc,18,y,302,y+19,value.c_str());
                label(dc,18,y+19,302,y+38,extra.c_str(),pale);
            }
        }
        if(panel.page>0){fill(dc,14,254,156,286,RGB(49,53,54));label(dc,18,254,152,286,tr(L"前へ"),pale,DT_CENTER);}
        if(panel.page+1<dashboard_pages()){fill(dc,164,254,306,286,RGB(49,53,54));label(dc,168,254,302,286,tr(L"次へ"),pale,DT_CENTER);}
        auto page=tr(L"ページ ")+std::to_wstring(panel.page+1)+L" / "+std::to_wstring(dashboard_pages());
        if(!summary.empty()&&(!dash_fresh(d,std::time(nullptr))||!status_fresh()||integration.dashboard_status==L"failed"))page+=tr(L"  保存情報");
        label(dc,14,286,306,302,page.c_str(),pale,DT_CENTER);
        fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));
    } else if(integration.enabled&&(panel.screen==Screen::Ranked||panel.screen==Screen::Free)){
        auto& i=integration;
        const auto pale=RGB(192,189,174);
        auto title=panel.screen==Screen::Ranked?std::wstring(tr(i.ranked_test_environment?L"限定テスト・ランク":L"ランクマッチ")):i.friend_room.size()==8&&i.state!=L"idle"?tr(L"フレンド対戦 ")+i.friend_room:std::wstring(tr(L"フリーマッチ"));
        label(dc,14,48,306,76,title.c_str(),RGB(223,195,137));
        const bool same=i.mode==(panel.screen==Screen::Ranked?L"ranked":L"free");
        if(same&&(i.state==L"complete"||i.state==L"rearming")&&i.result!=L"-"){
            auto peer=tr(L"相手: ")+i.opponent;label(dc,14,76,306,100,peer.c_str(),pale);
            auto result=(i.result==L"win"?std::wstring(tr(L"勝利")):std::wstring(tr(L"敗北")))+L"  "+i.score_own+L" - "+i.score_peer;
            label(dc,14,100,306,128,result.c_str(),i.result==L"win"?RGB(118,228,176):RGB(255,175,160));
            auto delta=i.rating_delta;if(delta!=L"-"&&!delta.empty()&&delta[0]!=L'-'&&delta!=L"0")delta=L"+"+delta;
            auto rating=i.mode==L"free"?std::wstring(tr(L"フリー対戦  レート変動なし")):tr(L"レート ")+i.rating_before+L" → "+i.rating_after+L" ("+delta+L")";
            label(dc,14,128,306,151,rating.c_str(),pale);
        }else if(same&&i.mid!=L"-"&&i.state==L"connected"&&i.candidate_count==L"2"){
            label(dc,14,76,306,100,tr(L"結果確認中"),pale);
            auto score=tr(L"暫定スコア  ")+i.score_own+L" - "+i.score_peer;
            label(dc,14,100,306,128,score.c_str(),RGB(233,210,143));
            auto pending=tr(L"結果報告 2/2  最終確認 ")+i.result_confirmation_count+L"/2";
            label(dc,14,128,306,151,pending.c_str(),pale);
        }else if(same&&i.mid!=L"-"&&status_fresh()&&(i.state==L"connected"||i.state==L"dispatched")&&i.settled_game!=L"-"&&(i.settled_result==L"win"||i.settled_result==L"loss")){
            auto result=tr(L"前戦 #")+i.settled_game+tr(L" 確定 ")+(i.settled_result==L"win"?tr(L"勝利"):tr(L"敗北"));
            label(dc,14,76,306,100,result.c_str(),RGB(118,228,176));
            auto score=i.settled_own+L" - "+i.settled_peer;label(dc,14,100,306,125,score.c_str(),pale);
            auto delta=i.settled_delta;if(!delta.empty()&&delta!=L"-"&&delta!=L"0"&&delta[0]!=L'-')delta=L"+"+delta;
            auto rate=i.mode==L"ranked"?L"R "+i.settled_rating+L" ("+delta+L")":std::wstring(tr(L"レート変動なし"));
            label(dc,14,125,306,151,rate.c_str(),pale);
        }else if(same&&i.mid!=L"-"&&status_fresh()){
            auto quality=i.quality==L"good"?tr(L"良好"):i.quality==L"caution"?tr(L"注意"):i.quality==L"too_high"?tr(L"不安定"):tr(L"測定中");
            const bool offered=i.state==L"probing"||i.state==L"approval"||i.state==L"waiting_peer";
            auto line=std::wstring(offered?tr(L"マッチング成立 / 回線: "):tr(L"回線品質: "))+quality;
            label(dc,14,76,306,100,line.c_str(),offered?RGB(118,228,176):pale);
            auto route=i.route==L"relay"?tr(L"リレー"):i.route==L"direct"?L"P2P":L"LAN";
            auto ping=std::wstring(route)+L"  Ping "+i.ping+tr(L"ms / 損失 ")+i.loss+L"%";
            label(dc,14,100,306,125,ping.c_str(),pale);
            auto extra=(i.rematch==L"waiting"||i.rematch==L"invited"||i.rematch==L"restart")?tr(L"再戦受付 残り ")+i.remaining+tr(L"秒"):tr(L"ジッター ")+i.jitter+L"ms";
            if(i.state==L"approval"||i.state==L"waiting_peer"||i.state==L"probing")extra+=tr(L" / 残り ")+i.approval_remaining+tr(L"秒");
            label(dc,14,125,306,151,extra.c_str(),pale);
        }else if(i.state==L"waiting"&&same){
            auto elapsed=tr(L"検索中  ")+(i.search_duration==L"-"?i.search_elapsed+tr(L"秒"):i.search_duration);label(dc,14,76,306,100,elapsed.c_str(),pale);
            auto counts=i.friend_room.size()==8?std::wstring(tr(L"フレンド待機人数は非公開")):tr(L"公開待機: ")+queue_count(panel.screen==Screen::Ranked?i.queue_ranked:i.queue_free);
            label(dc,14,100,306,125,counts.c_str(),pale);
            if(panel.screen==Screen::Ranked&&status_fresh()&&i.rank_rating!=L"-"){
                auto stats=L"R"+i.rank_rating+L" "+i.rank_wins+tr(L"勝 ")+i.rank_losses+tr(L"敗 / ")+i.rank_rate;
                label(dc,14,125,306,151,stats.c_str(),pale);
            }
        }else if(i.state==L"idle"||i.state==L"cancelled"||i.state==L"expired"||(!same&&terminal_searchable(view()))){
            auto counts=tr(L"公開待機: ")+queue_count(panel.screen==Screen::Ranked?i.queue_ranked:i.queue_free);
            label(dc,14,86,306,112,counts.c_str(),pale);
            if(panel.screen==Screen::Ranked&&status_fresh()&&i.rank_rating!=L"-"){
                auto stats=L"R"+i.rank_rating+L" "+i.rank_wins+tr(L"勝 ")+i.rank_losses+tr(L"敗 / ")+i.rank_rate;
                label(dc,14,112,306,148,stats.c_str(),pale);
            }

        }else if(!same&&i.mode!=L"none"&&i.state!=L"idle"){
            label(dc,14,86,306,124,tr(L"現在の対戦モードを確認してください"),pale);
        }
        auto status=!same&&terminal_searchable(view())?std::wstring(tr(L"次の対戦を検索できます")):match_status();
        if(i.rematch==L"waiting"&&same&&status_fresh())status=tr(L"相手の再戦承認待ち");
        else if(i.rematch==L"restart"&&same&&status_fresh()&&i.state!=L"restart_required"&&i.state!=L"rearming")status=tr(L"双方承認済み・再戦準備");
        if(same&&i.delivery_pending==L"1")status=tr(L"結果送信中・通信復旧待ち");
        label(dc,14,151,306,172,status.c_str(),i.terminal_reason==L"desync_reported"?RGB(255,190,110):pale);
        for(const auto& b:match_buttons(view(),panel.screen))paint_match_button(dc,b);
        if(panel.screen==Screen::Free&&friend_available())paint_match_button(dc,{Hit::FriendOpen,tr(L"フレンド対戦（番号）"),""});
        if(panel.screen==Screen::Ranked||panel.screen==Screen::Free){
            fill(dc,14,302,156,338,RGB(49,53,54));label(dc,18,302,152,338,tr(L"通信診断"),pale,DT_CENTER);
            fill(dc,164,302,306,338,RGB(49,53,54));label(dc,168,302,302,338,tr(L"戻る"),pale,DT_CENTER);
        }else{fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));}
    } else {
        const wchar_t* title=tr(L"対戦履歴");
        if(panel.screen==Screen::Ranked)title=tr(L"ランクマッチ（模擬）");
        if(panel.screen==Screen::Free)title=tr(L"フリーマッチ（模擬）");
        if(panel.screen==Screen::Ranking)title=tr(L"ランキング（模擬）");
        label(dc,14,48,306,82,title,RGB(223,195,137));
        if(demo.state==L"offline"){
            label(dc,14,115,306,150,tr(L"模擬対戦を利用できません"),pale);
        }else{
            std::wstring rating=tr(L"模擬レート: ")+std::to_wstring(demo.rating);
            label(dc,14,86,306,110,rating.c_str(),pale);
            if(panel.screen==Screen::Ranked||panel.screen==Screen::Free){
                const bool active=demo.state==L"offered"||demo.state==L"ready"||demo.state==L"playing";
                if(active){
                    auto opponent=tr(L"模擬対戦相手: ")+std::to_wstring(demo.opponent);
                    label(dc,14,110,306,134,opponent.c_str(),pale);
                }
                const bool other_mode=active&&demo.mode!=(panel.screen==Screen::Ranked?L"ranked":L"free");
                if(other_mode){
                    label(dc,14,138,306,162,tr(L"別の模擬対戦が進行中"),pale);
                }else if(demo.state==L"offered"){
                    label(dc,14,138,306,162,tr(L"模擬対戦が成立"),RGB(118,228,176));
                    button(dc,174,tr(L"模擬対戦を承認"));button(dc,212,tr(L"辞退"));
                }else if(demo.state==L"playing"){
                    label(dc,14,138,306,162,tr(L"実際のゲーム接続は行いません"),pale);
                    button(dc,174,tr(L"模擬勝利 2-1"));button(dc,212,tr(L"模擬敗北 1-2"));
                }else if(!active){
                    auto delta=tr(L"模擬レート変動: ")+std::to_wstring(demo.delta);
                    label(dc,14,138,306,162,delta.c_str(),pale);
                    button(dc,174,tr(L"模擬対戦開始"));
                }
                if(active){fill(dc,14,254,156,286,RGB(49,53,54));label(dc,18,254,152,286,tr(L"模擬中止"),pale,DT_CENTER);}
            }else{
                auto record=L"Ranked demo: "+std::to_wstring(demo.wins)+L"W / "+std::to_wstring(demo.losses)+L"L";
                label(dc,14,125,306,160,record.c_str(),pale);
                label(dc,14,170,306,210,tr(L"実戦のランキングではありません"),pale);
            }
        }
        if(panel.screen==Screen::Ranked||panel.screen==Screen::Free){
            fill(dc,14,302,156,338,RGB(49,53,54));label(dc,18,302,152,338,tr(L"通信診断"),pale,DT_CENTER);
            fill(dc,164,302,306,338,RGB(49,53,54));label(dc,168,302,302,338,tr(L"戻る"),pale,DT_CENTER);
        }else{fill(dc,14,302,306,338,RGB(49,53,54));label(dc,25,302,295,338,tr(L"戻る"));}
    }
}
struct Quad {float x,y,z,rhw,u,v;};
bool in_network_battle(){
    if(reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr))!=0x400000)return false;
    std::uint32_t scene=0,comm=0;
    return get(0x8a0044,scene)&&get(0x898690,comm)&&((scene==13&&comm==4)||(scene==14&&comm==5));
}
// The native signal is request-scoped and never reused across rearm.
void sample_desync(){
    static ULONGLONG last=0;
    static std::string published_id,published_state;
    const auto now=GetTickCount64();
    if(last&&now-last<100)return;
    last=now;
    const auto id=ActiveConnectRequest();
    const bool battle=!id.empty()&&in_network_battle();
    const char* state=desync_detector.sample(id,battle,desync_query&&battle?desync_query():false,now);
    if(id.empty()){published_id.clear();published_state.clear();return;}
    if(!desync_query)state="unavailable";
    // Do not erase a latched event. Atomic write, retry publication on failure.
    if(id==published_id&&state==published_state)return;
    const auto path=folder+L"\\sokurank\\desync-"+std::wstring(id.begin(),id.end())+L".txt";
    const auto tmp=path+L".tmp";
    const auto body=std::string("SRDESYNC1\n")+id+"\n"+state+"\n";
    HANDLE f=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(f==INVALID_HANDLE_VALUE)return;
    DWORD n=0;bool ok=WriteFile(f,body.data(),static_cast<DWORD>(body.size()),&n,nullptr)&&n==body.size();
    CloseHandle(f);
    if(ok)ok=MoveFileExW(tmp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=0;
    if(ok){published_id=id;published_state=state;}else DeleteFileW(tmp.c_str());
}
// Rendered trial-only actions, bound to the native dispatch and coordinator's
// exact match/round. This never writes game memory or performs a native replay.
RankedChoiceContext ranked_current_choice(){
    auto& i=integration;
    if(!i.enabled||!i.ranked_test_environment||!i.used||!status_fresh()||i.mode!=L"ranked"||i.state!=L"connected"||
        i.ranked_return_pending||i.recovery==L"reporting"||i.terminal_reason==L"desync_reported")return {};
    const auto id=ActiveConnectRequest();
    if(id.empty()||std::wstring(id.begin(),id.end())!=i.ranked_choice_ticket)return {};
    if(i.ranked_choice_pending==i.ranked_choice_ready||i.ranked_choice_remaining.empty()||
        i.ranked_choice_remaining.size()>2||i.ranked_choice_remaining.find_first_not_of(L"0123456789")!=std::wstring::npos||
        i.ranked_choice_remaining==L"0")return {};
    if(i.ranked_choice_pending&&i.message!=L"ranked_choice_wait")return {};
    if(i.ranked_choice_ready&&i.message!=L"ranked_choice_ready")return {};
    RankedChoiceContext ctx{i.mid,i.ranked_choice_ticket,i.ranked_choice_index,i.ranked_choice_pending&&i.ranked_choice_own==L"none",true};
    return ctx.valid()?ctx:RankedChoiceContext{};
}
std::wstring ranked_score_prefix(){
    const auto& i=integration;
    const auto score=[](const std::wstring& n){return n==L"0"||n==L"1"||n==L"2";};
    return score(i.ranked_set_own)&&score(i.ranked_set_peer)?i.ranked_set_own+L" - "+i.ranked_set_peer+L" | ":L"";
}
void draw_hud(HDC dc){
    fill(dc,0,0,320,48,RGB(20,31,48));
    auto& i=integration;
    std::wstring first=(i.route==L"direct"?L"P2P":i.route==L"relay"?L"RELAY":L"LAN")+std::wstring(L"  RTT ")+i.live_rtt+L" ms  Loss "+i.live_loss+L"%";
    std::wstring second=tr(L"復旧回数: ")+i.recovery_count+L"  "+i.transport;
    try{if(std::time(nullptr)-std::stoll(i.updated_at)>10)second=tr(L"状態更新が停止");}catch(...){second=tr(L"状態取得不可");}
    if(i.coordinator!=L"ready")second=tr(L"サーバー: ")+i.coordinator;
    if(i.transport==L"recovering")second=tr(L"リレー再接続中");
    else if(i.transport==L"peer_unreachable")second=tr(L"相手への通信を確認中");
    else if(i.transport==L"unavailable")second=tr(L"リレー応答待ち");
    else if(i.route==L"relay"&&i.last_issue==L"direct_timeout")second=tr(L"P2P停止・リレーへ切替");
    if(i.recovery==L"reporting"||i.terminal_reason==L"desync_reported"){
        fill(dc,0,0,320,48,RGB(85,42,23));
        first=i.recovery==L"reporting"?tr(L"同期ズレ疑い・確認中"):tr(L"同期ズレ・結果保留");
        second=tr(L"ネットワーク画面へ戻る / ランチャー");
    }
    if(i.message==L"ranked_choice_wait"&&status_fresh()){
        first=tr(L"再戦の選択待ち");
        second=tr(L"ランチャーで選択してください");
    }
    if(i.message==L"ranked_choice_ready"&&status_fresh()){
        first=tr(L"双方が再戦に同意");
        second=tr(L"ゲーム側で再戦を選択");
    }
    if(i.message==L"ranked_set_finished_return"&&status_fresh()){
        first=tr(L"セット終了");
        second=tr(L"メニューへ戻ってください");
    }
    if(i.ranked_test_environment&&status_fresh()&&i.mode==L"ranked"){
        const auto ctx=ranked_current_choice();
        if(ctx.valid()){
            first=ranked_score_prefix()+tr(i.ranked_choice_ready?L"ゲーム側で再戦を選択":ctx.can_continue?L"再戦の選択待ち":L"相手の再戦承認待ち");
            if(i.ranked_choice_remaining.size()<=2)first+=L" "+i.ranked_choice_remaining+L"s";
            second=ctx.can_continue?tr(L"Ctrl+Shift+F6:再戦 / F7:終了"):tr(L"Ctrl+Shift+F7:終了");
        }else if(i.ranked_return_pending){
            first=ranked_score_prefix()+tr(L"セット終了");
            second=tr(L"メニューへ戻ってください");
        }
    }
    label(dc,6,0,314,24,first.c_str());label(dc,6,24,314,48,second.c_str(),RGB(167,203,230));
}
void draw_announcement(HDC dc){
    static std::wstring announcement;
    static ULONGLONG notice_read=0,changed_at=0;
    const auto now=GetTickCount64();
    if(!notice_read||now-notice_read>=3000){
        notice_read=now;
        StatusSnapshot announcements;
        if(read_snapshot(folder+L"\\sokurank\\announcement.ini",L"Announcement",announcements)){
            auto it=announcements.find(L"text");
            if(it!=announcements.end()&&it->second.size()<=320&&it->second!=announcement){
                announcement=it->second;changed_at=now;
            }
        }
    }
    fill(dc,14,372,306,373,RGB(156,130,85));
    fill(dc,14,374,306,393,RGB(36,41,45));
    label(dc,16,374,82,393,tr(L"お知らせ"),RGB(246,222,169));
    constexpr int left=85,right=304,top=374,bottom=393;
    if(announcement.empty()){
        label(dc,left,top,right,bottom,tr(L"現在お知らせはありません"),RGB(192,189,174));
        return;
    }
    SIZE extent{};
    if(!GetTextExtentPoint32W(dc,announcement.data(),static_cast<int>(announcement.size()),&extent)
       ||extent.cx<=right-left){
        label(dc,left,top,right,bottom,announcement.c_str(),RGB(246,222,169));
        return;
    }
    // Smooth pixel scrolling with a clipped lane, a fixed label and an initial reading pause.
    const int gap=36,cycle=extent.cx+gap;
    const auto elapsed=now-changed_at;
    const int offset=elapsed<1800?0:static_cast<int>(((elapsed-1800)/35)%cycle);
    RECT clip{left,top,right,bottom};
    const int baseline=top+std::max(0,(bottom-top-static_cast<int>(extent.cy))/2);
    for(int x=left-offset;x<right;x+=cycle){
        SetTextColor(dc,RGB(10,14,17));
        ExtTextOutW(dc,x+1,baseline+1,ETO_CLIPPED,&clip,announcement.data(),static_cast<UINT>(announcement.size()),nullptr);
        SetTextColor(dc,RGB(246,222,169));
        ExtTextOutW(dc,x,baseline,ETO_CLIPPED,&clip,announcement.data(),static_cast<UINT>(announcement.size()),nullptr);
    }
}
bool render(IDirect3DDevice9* dev,float x,float y,float w,float h,bool hud=false){
    // GDI generates a text bitmap, then a texture is rendered on the game's device.
    BITMAPINFO bi{};bi.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);bi.bmiHeader.biWidth=320;const int bh=hud?48:Panel::height;const int th=hud?64:512;bi.bmiHeader.biHeight=-bh;
    bi.bmiHeader.biPlanes=1;bi.bmiHeader.biBitCount=32;bi.bmiHeader.biCompression=BI_RGB;
    void* bits=nullptr;HDC dc=CreateCompatibleDC(nullptr);
    if(!dc)return false;
    HBITMAP bmp=CreateDIBSection(dc,&bi,DIB_RGB_COLORS,&bits,nullptr,0);
    if(!bmp||!bits){if(bmp)DeleteObject(bmp);DeleteDC(dc);return false;}
    auto old=SelectObject(dc,bmp);
    HFONT font=CreateFontW(-15,0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,ANTIALIASED_QUALITY,DEFAULT_PITCH,ui_language==UiLanguage::Chinese?L"Microsoft YaHei":ui_language==UiLanguage::English?L"Segoe UI":L"Yu Mincho");
    HGDIOBJ oldfont=font?SelectObject(dc,font):nullptr;
    SetBkMode(dc,TRANSPARENT);if(hud)draw_hud(dc);else{
        draw_panel(dc);
        auto hit=focus.current();
        if(hit!=Hit::None){
            auto r=rect_for(hit,panel.screen);
            if(panel.screen==Screen::Config&&(hit==Hit::DelayUp||hit==Hit::RollbackUp||hit==Hit::TargetUp))r.l=14;
            const auto accent=RGB(145,203,159);
            fill(dc,r.l,r.t,r.l+3,r.b,accent);
            fill(dc,r.l,r.t,r.r,r.t+1,RGB(93,142,112));
            fill(dc,r.l,r.b-1,r.r,r.b,RGB(93,142,112));
            if(panel.screen==Screen::Main){
                POINT wedge[]={{19,(r.t+r.b)/2-5},{24,(r.t+r.b)/2},{19,(r.t+r.b)/2+5}};
                HBRUSH b=CreateSolidBrush(accent);HPEN p=CreatePen(PS_SOLID,1,accent);
                if(b&&p){auto prevb=SelectObject(dc,b);auto prevp=SelectObject(dc,p);Polygon(dc,wedge,3);SelectObject(dc,prevp);SelectObject(dc,prevb);}
                if(b)DeleteObject(b);if(p)DeleteObject(p);
            }
        }
        // The operation guide stays visible; a separate strip is shared by every SokuMatch screen.
        label(dc,14,338,306,354,panel.screen==Screen::Main?tr(L"上下：選択  A：決定  B：通常へ"):tr(L"方向：選択  A：決定  B：戻る"),RGB(192,189,174));
        label(dc,14,354,306,372,tr(L"F8：追加ウィンドウ表示切替"),RGB(192,189,174));
        draw_announcement(dc);
    }GdiFlush();
    bool rendered=false;
    IDirect3DTexture9* tex=nullptr;
    if(SUCCEEDED(dev->CreateTexture(512,th,1,0,D3DFMT_X8R8G8B8,D3DPOOL_MANAGED,&tex,nullptr))){
        D3DLOCKED_RECT lr{};
        if(SUCCEEDED(tex->LockRect(0,&lr,nullptr,0))){
            for(int j=0;j<bh;j++)std::memcpy(static_cast<char*>(lr.pBits)+j*lr.Pitch,static_cast<char*>(bits)+j*320*4,320*4);
            tex->UnlockRect(0);
            IDirect3DStateBlock9* state=nullptr;
            if(SUCCEEDED(dev->CreateStateBlock(D3DSBT_ALL,&state))){
                if(SUCCEEDED(state->Capture())){
                    dev->SetVertexShader(nullptr);dev->SetPixelShader(nullptr);dev->SetFVF(D3DFVF_XYZRHW|D3DFVF_TEX1);
                    dev->SetRenderState(D3DRS_ZENABLE,FALSE);dev->SetRenderState(D3DRS_ZWRITEENABLE,FALSE);
                    dev->SetRenderState(D3DRS_ALPHABLENDENABLE,FALSE);dev->SetRenderState(D3DRS_ALPHATESTENABLE,FALSE);
                    dev->SetRenderState(D3DRS_CULLMODE,D3DCULL_NONE);dev->SetRenderState(D3DRS_SCISSORTESTENABLE,FALSE);
                    dev->SetRenderState(D3DRS_LIGHTING,FALSE);dev->SetRenderState(D3DRS_FOGENABLE,FALSE);
                    dev->SetRenderState(D3DRS_COLORWRITEENABLE,0xF);
                    dev->SetTexture(0,tex);dev->SetTextureStageState(0,D3DTSS_COLOROP,D3DTOP_SELECTARG1);
                    dev->SetTextureStageState(0,D3DTSS_COLORARG1,D3DTA_TEXTURE);
                    dev->SetTextureStageState(0,D3DTSS_ALPHAOP,D3DTOP_SELECTARG1);
                    dev->SetTextureStageState(0,D3DTSS_ALPHAARG1,D3DTA_TEXTURE);
                    dev->SetTextureStageState(1,D3DTSS_COLOROP,D3DTOP_DISABLE);
                    dev->SetSamplerState(0,D3DSAMP_MINFILTER,D3DTEXF_POINT);dev->SetSamplerState(0,D3DSAMP_MAGFILTER,D3DTEXF_POINT);
                    dev->SetSamplerState(0,D3DSAMP_ADDRESSU,D3DTADDRESS_CLAMP);dev->SetSamplerState(0,D3DSAMP_ADDRESSV,D3DTADDRESS_CLAMP);
                    const float u=320.0f/512.0f,v=static_cast<float>(bh)/th;
                    Quad q[4]={{x-.5f,y-.5f,0,1,0,0},{x+w-.5f,y-.5f,0,1,u,0},{x-.5f,y+h-.5f,0,1,0,v},{x+w-.5f,y+h-.5f,0,1,u,v}};
                    rendered=SUCCEEDED(dev->DrawPrimitiveUP(D3DPT_TRIANGLESTRIP,2,q,sizeof(Quad)));rendered=SUCCEEDED(state->Apply())&&rendered;
                }
                state->Release();
            }
        }
        tex->Release();
    }
    if(oldfont)SelectObject(dc,oldfont);
    if(font)DeleteObject(font);
    SelectObject(dc,old);DeleteObject(bmp);DeleteDC(dc);return rendered;
}
RenderMode query_render_mode(IDirect3DDevice9* dev){
    IDirect3DSwapChain9* chain=nullptr;
    if(FAILED(dev->GetSwapChain(0,&chain))||!chain)return RenderMode::unknown;
    D3DPRESENT_PARAMETERS p{};
    const bool ok=SUCCEEDED(chain->GetPresentParameters(&p));
    chain->Release();return !ok?RenderMode::unknown:p.Windowed?RenderMode::windowed:RenderMode::exclusive;
}
bool is_windowed(IDirect3DDevice9* dev){
    return query_render_mode(dev)==RenderMode::windowed;
}
bool menu_focused(){
    return game_hwnd&&GetForegroundWindow()==GetAncestor(game_hwnd,GA_ROOT);
}
bool menu_window_visible(){
    if(!game_hwnd||!IsWindow(game_hwnd))return false;
    auto root=GetAncestor(game_hwnd,GA_ROOT);
    return root&&IsWindowVisible(game_hwnd)&&!IsIconic(root);
}
HRESULT WINAPI end_scene(IDirect3DDevice9* dev);
HRESULT WINAPI present_frame(IDirect3DDevice9* dev,const RECT* src,const RECT* dst,HWND window,const RGNDATA* dirty);
bool slot_owned(void** slot,void* callback){
    void* current=nullptr;
    return slot&&get(reinterpret_cast<std::uintptr_t>(slot),current)&&current==callback;
}
void select_overlay_device(IDirect3DDevice9* dev){
    if(dev!=overlay_device){ranked_choice_input.reset();overlay_device=dev;render_route.reset();native_fallback.reset();native_capture_pending=false;render_mode=RenderMode::unknown;last_panel_render=0;}
}
bool menu_available(bool record=false){
    const bool hooks=hooks_ready&&MenuHooksIntact();
    // A non-null old vtable slot is not proof that our callback still owns it.
    const bool slot=render_route.route()==RenderRoute::native_menu?native_fallback.active():slot_owned(end_slot,reinterpret_cast<void*>(end_scene));
    const bool callback=render_route.fresh(GetTickCount64())&&
        (render_route.route()!=RenderRoute::present||slot_owned(present_slot,reinterpret_cast<void*>(present_frame)));
    const bool visible=menu_window_visible();
    const bool drawable=menu_drawable(render_mode,visible,menu_focused());
    if(record){
        if(!hooks)++unavailable_hooks;
        if(!slot)++unavailable_end_slot;
        if(!visible)++unavailable_window;
        if(!drawable_mode(render_mode))++unavailable_mode;
        menu_gate=!hooks?"menu_hook":!slot?"end_scene_slot":!visible?"window_not_visible":!callback?"render_callback":!drawable?"render_mode":"ready";
    }
    return hooks&&slot&&callback&&drawable;
}
bool valid_game_window(HWND candidate){
    DWORD pid=0;return candidate&&IsWindow(candidate)&&GetWindowThreadProcessId(candidate,&pid)&&pid==GetCurrentProcessId();
}
HWND presentation_window(IDirect3DDevice9* dev,HWND fallback){
    IDirect3DSwapChain9* chain=nullptr;
    if(SUCCEEDED(dev->GetSwapChain(0,&chain))&&chain){
        D3DPRESENT_PARAMETERS p{};
        const bool ok=SUCCEEDED(chain->GetPresentParameters(&p));
        chain->Release();
        if(ok&&valid_game_window(p.hDeviceWindow))return p.hDeviceWindow;
    }
    if(valid_game_window(fallback))return fallback;
    D3DDEVICE_CREATION_PARAMETERS cp{};
    return SUCCEEDED(dev->GetCreationParameters(&cp))&&valid_game_window(cp.hFocusWindow)?cp.hFocusWindow:nullptr;
}
// Stock SokuLib SoundManager ABI; only play a system SE on the menu update
// thread, never while a live battle is running. No sound assets distributed.
void menu_sound(int id){
    if(!in_network_menu()||!menu_focused()||id<0x27||id>0x29)return;
    auto ptr=reinterpret_cast<void*>(0x43e1e0);
    MEMORY_BASIC_INFORMATION m{};
    if(!VirtualQuery(ptr,&m,sizeof(m))||m.State!=MEM_COMMIT||m.AllocationBase!=GetModuleHandleW(nullptr)||(m.Protect&(PAGE_GUARD|PAGE_NOACCESS)))return;
    auto p=m.Protect&0xff;
    if(p!=PAGE_EXECUTE&&p!=PAGE_EXECUTE_READ&&p!=PAGE_EXECUTE_READWRITE&&p!=PAGE_EXECUTE_WRITECOPY)return;
    reinterpret_cast<void(__cdecl*)(int)>(ptr)(id);
}
void request_native(){
    if(search_screen(panel.screen))leave_search();
    rank_preferred=false;retry.cancel();ownership.release();keys.reset();++menu_returns;
}
void navigate(Navigate edge){
    if(edge==Navigate::Up||edge==Navigate::Down){
        auto before=focus.current();int dir=edge==Navigate::Up?-1:1;
        if(panel.screen==Screen::Ranked||panel.screen==Screen::Free||panel.screen==Screen::Friend)focus.vertical(panel.screen,dir);
        else focus.move(dir);
        if(before!=focus.current())menu_sound(0x27);
    }
    else if(edge==Navigate::Left||edge==Navigate::Right){
        auto h=focus.current();bool down=edge==Navigate::Left;
        if(panel.screen==Screen::Config){
            if(h==Hit::DelayUp||h==Hit::RollbackUp||h==Hit::TargetUp){
                activate_control(down?(h==Hit::DelayUp?Hit::DelayDown:h==Hit::RollbackUp?Hit::RollbackDown:Hit::TargetDown):h);
                menu_sound(0x27);return;
            }
        }
        focus.horizontal(panel.screen,down?-1:1);if(h!=focus.current())menu_sound(0x27);
    }else if(edge==Navigate::Confirm){
        if(focus.current()==Hit::None)return;
        menu_sound(0x28);
        if(focus.current()==Hit::Original)request_native();
        else activate_control(focus.current());
    }else if(edge==Navigate::Cancel){menu_sound(0x29);if(panel.screen!=Screen::Main)activate_control(Hit::Back);else request_native();}
}
bool draw_rank_panel(IDirect3DDevice9* dev){
        D3DVIEWPORT9 vp{};
        bool rendered=false;
        if(SUCCEEDED(dev->GetViewport(&vp))&&vp.X==0&&vp.Y==0&&vp.Width>0&&vp.Height>0){
            // One centered 4:3 logical canvas. Standard original network
            // menu render is not invoked while the rank renderer owns it.
            const float scale=std::min(vp.Width/640.0f,vp.Height/480.0f);
            const float w=Panel::width*1.15f*scale,h=Panel::height*1.15f*scale;
            const float x=(vp.Width-w)*0.5f,y=(vp.Height-h)*0.5f;
            refresh_demo();refresh_integration();maintenance_close();
            static std::wstring shown_result;
            const bool terminal=integration.state==L"complete"||integration.state==L"disputed"||(integration.used&&(integration.state==L"cancelled"||integration.state==L"expired"))||integration.state==L"rearming"||integration.state==L"restart_required"||integration.state==L"waiting_rematch";
            auto result_key=integration.mid+L"|"+integration.state;
            if(status_fresh()&&terminal&&integration.mid!=L"-"&&(integration.mode==L"ranked"||integration.mode==L"free")&&(panel.screen==Screen::Main||panel.screen==Screen::Ranked||panel.screen==Screen::Free)&&(result_key!=shown_result||!was_menu)){
                shown_result=result_key;panel.screen=integration.mode==L"ranked"?Screen::Ranked:Screen::Free;
            }
            auto list=controls();
            auto context=std::to_wstring(static_cast<int>(panel.screen));
            if(panel.screen==Screen::Ranked||panel.screen==Screen::Free)context+=L"|"+(integration.enabled?integration.mid+L"|"+integration.state+L"|"+integration.mode+L"|"+integration.rematch:demo.state);
            const bool changed=context!=focus.context||list!=focus.controls;
            focus.synchronize(list,context);
            if(changed){keys.reset();if(focus.current()==Hit::None)focus.move(1);}
            rendered=render(dev,x,y,w,h);
        }
        ownership.rendered(rendered);
        if(rendered){
            last_panel_render=GetTickCount64();++menu_frames;retry.success();
            if(!menu_observed)menu_observed=note(L"menu-status.txt","network menu observed\n");
        }else{last_panel_render=0;++menu_failures;keys.reset();}
        menu_note();
        return rendered;
}
HRESULT call_original_end(IDirect3DDevice9* dev){
    if(in_present_fallback)fallback_scene_open=false;
    return real_end(dev);
}
HRESULT WINAPI end_scene(IDirect3DDevice9* dev){
    if(dev!=overlay_device)return real_end(dev);
    if(!in_present_fallback){++end_scene_calls;render_route.saw_end();}
    if(native_fallback.active()&&in_network_menu())return call_original_end(dev);
    flush_leave_search();
    // Do not call overlay drawing or capture on a lost device. Let the game's original Reset path run.
    render_health.begin(folder);
    const bool foreground=game_hwnd&&IsWindow(game_hwnd)&&menu_focused();
    auto state=RenderDevice::unknown;
    auto mark=[&](RenderStage phase){render_health.mark(phase,render_mode,state,foreground);};
    mark(RenderStage::cooperative);
    const HRESULT cooperative=dev->TestCooperativeLevel();
    state=cooperative==D3D_OK?RenderDevice::ready:cooperative==D3DERR_DEVICELOST?RenderDevice::lost:cooperative==D3DERR_DEVICENOTRESET?RenderDevice::not_reset:RenderDevice::unavailable;
    static HRESULT last_device=S_FALSE;
    if(last_device!=cooperative){last_device=cooperative;note(L"device-status.txt",cooperative==D3D_OK?"ready":cooperative==D3DERR_DEVICENOTRESET?"not_reset":"lost_or_unavailable");}
    if(cooperative!=D3D_OK){
        ranked_choice_input.reset();
        render_route.invalidate();render_mode=RenderMode::unknown;last_panel_render=0;ownership.rendered(false);keys.reset();
        was_f8=(GetAsyncKeyState(VK_F8)&0x8000)!=0;was_f9=(GetAsyncKeyState(VK_F9)&0x8000)!=0;
        mark(RenderStage::original);const auto result=call_original_end(dev);mark(RenderStage::complete);return result;
    }
    mark(RenderStage::mode);
    // Keep drawing on the live windowed device even when another application
    // owns focus. Do not force foreground or draw a lost/minimized device.
    const bool visible=menu_window_visible();
    render_mode=visible?query_render_mode(dev):RenderMode::unknown;
    const bool drawable_now=menu_drawable(render_mode,visible,foreground);
    if(drawable_now)render_route.ready(in_present_fallback?RenderRoute::present:RenderRoute::end_scene,GetTickCount64());
    else render_route.invalidate();
    mark(RenderStage::overlay);
    sample_desync();
    const bool here=drawable_now&&in_network_menu()&&game_hwnd&&IsWindow(game_hwnd);
    const bool focused=here&&menu_focused();
    const bool f8=(GetAsyncKeyState(VK_F8)&0x8000)!=0;
    const bool f9=(GetAsyncKeyState(VK_F9)&0x8000)!=0;
    if(here&&ownership.draws_rank()&&menu_available()){
        draw_rank_panel(dev);
    }else if(ownership.draws_rank()){
        last_panel_render=0;
        // Transition is resolved by the next game-process frame. Do not
        // let a failed renderer retain exclusive ownership indefinitely.
        ownership.rendered(false);keys.reset();
    }
    bool ranked_hud_drawn=false;
    if(!here&&drawable_now&&game_hwnd&&IsWindow(game_hwnd)&&in_network_battle()&&GetForegroundWindow()==GetAncestor(game_hwnd,GA_ROOT)){
        if(f8&&!was_f8)battle_hud=!battle_hud;
        refresh_integration();
        const bool recovery=integration.recovery==L"reporting"||integration.terminal_reason==L"desync_reported";
        const bool ranked_prompt=status_fresh()&&(integration.message==L"ranked_choice_wait"||integration.message==L"ranked_choice_ready"||integration.message==L"ranked_set_finished_return");
        if(battle_hud||recovery||ranked_prompt){
            D3DVIEWPORT9 vp{};
            if(integration.enabled&&(recovery||integration.state==L"connected"||integration.state==L"dispatched")&&SUCCEEDED(dev->GetViewport(&vp))&&vp.X==0&&vp.Y==0&&vp.Width&&vp.Height){
                float w=vp.Width*320.0f/640.0f,h=vp.Height*48.0f/480.0f;
                ranked_hud_drawn=render(dev,vp.Width-w-8.0f*vp.Width/640.0f,vp.Height*85.0f/480.0f,w,h,true)&&ranked_prompt;
            }
        }
    }
    mark(RenderStage::original);
    const auto result=call_original_end(dev);
    if(FAILED(result)){render_route.invalidate();last_panel_render=0;ownership.rendered(false);}
    const bool choice_visible=SUCCEEDED(result)&&ranked_hud_drawn&&menu_focused()&&in_network_battle();
    const auto choice_context=choice_visible?ranked_current_choice():RankedChoiceContext{};
    if(choice_context.valid()){
        const bool modifiers=(GetAsyncKeyState(VK_CONTROL)&0x8000)&&(GetAsyncKeyState(VK_SHIFT)&0x8000)&&!(GetAsyncKeyState(VK_MENU)&0x8000);
        const auto action=ranked_choice_input.sample(choice_context,choice_visible,modifiers,(GetAsyncKeyState(VK_F6)&0x8000)!=0,(GetAsyncKeyState(VK_F7)&0x8000)!=0,GetTickCount64());
        const auto command=ranked_choice_command(action,choice_context);
        if(!command.empty())send_integration(command.c_str(),choice_context.match);
    }else ranked_choice_input.reset();
    // Manual F9 only; capture the game backbuffer after EndScene, before
    // Present. Never capture the desktop, background windows, or battles.
    if(SUCCEEDED(result)&&focused&&f9&&!was_f9&&menu_focused()&&query_render_mode(dev)==RenderMode::windowed){
        mark(RenderStage::capture);
        const bool ok=SaveMenuBackbuffer(dev,folder+L"\\sokurank\\menu-capture.bmp");
        note(L"menu-capture-status.txt",ok?"saved\n":"unavailable\n");
    }
    was_menu=here;was_f8=f8;was_f9=f9;
    mark(RenderStage::complete);
    return result;
}
bool swap_slot(void** slot,void* replacement,void* prior){
    DWORD old=0;if(!VirtualProtect(slot,sizeof(void*),PAGE_READWRITE,&old))return false;
    const bool ok=prior && InterlockedCompareExchangePointer(reinterpret_cast<PVOID volatile*>(slot),replacement,prior)==prior;
    DWORD ignored=0;VirtualProtect(slot,sizeof(void*),old,&ignored);
    return ok;
}
bool same_runtime_method(void* a,void* b){
    MEMORY_BASIC_INFORMATION x{},y{};
    auto executable=[](const MEMORY_BASIC_INFORMATION& m){
        const auto p=m.Protect&0xff;
        return m.State==MEM_COMMIT&&m.Type==MEM_IMAGE&&!(m.Protect&(PAGE_GUARD|PAGE_NOACCESS))&&
            (p==PAGE_EXECUTE||p==PAGE_EXECUTE_READ||p==PAGE_EXECUTE_READWRITE||p==PAGE_EXECUTE_WRITECOPY);
    };
    return a&&b&&VirtualQuery(a,&x,sizeof(x))&&VirtualQuery(b,&y,sizeof(y))&&
        executable(x)&&executable(y)&&x.AllocationBase==y.AllocationBase;
}
void attach_present(void** table){
    if(!shared_mode||!table||!real_end)return;
    void* prior=nullptr;auto slot=table+17;
    if(!get(reinterpret_cast<std::uintptr_t>(slot),prior)||!prior)return;
    if(prior==reinterpret_cast<void*>(present_frame)){if(real_present)present_slot=slot;return;}
    // Do not replace a competing detour, or accept unrelated renderers.
    if((real_present&&prior!=reinterpret_cast<void*>(real_present))||
        !same_runtime_method(prior,reinterpret_cast<void*>(real_end)))return;
    auto previous=real_present;real_present=reinterpret_cast<PresentFn>(prior);
    if(swap_slot(slot,reinterpret_cast<void*>(present_frame),prior)){
        present_slot=slot;note(L"present-status.txt","installed\n");
    }else real_present=previous;
}
bool default_backbuffer(IDirect3DDevice9* dev){
    IDirect3DSurface9 *rt=nullptr,*bb=nullptr;
    const bool ok=SUCCEEDED(dev->GetRenderTarget(0,&rt))&&rt&&
        SUCCEEDED(dev->GetBackBuffer(0,0,D3DBACKBUFFER_TYPE_MONO,&bb))&&bb&&rt==bb;
    if(rt)rt->Release();if(bb)bb->Release();return ok;
}
bool probe_native_scene(IDirect3DDevice9* dev){
    IDirect3DStateBlock9* state=nullptr;
    if(FAILED(dev->CreateStateBlock(D3DSBT_ALL,&state))||!state)return false;
    if(FAILED(state->Capture())){state->Release();return false;}
    struct Vertex{float x,y,z,rhw;};
    const Vertex q[3]={{0,0,0,1},{0,0,0,1},{0,0,0,1}};
    // A degenerate primitive has no pixels. Also disable writes and depth/stencil.
    bool ok=SUCCEEDED(dev->SetVertexShader(nullptr))&&SUCCEEDED(dev->SetPixelShader(nullptr))&&
        SUCCEEDED(dev->SetFVF(D3DFVF_XYZRHW))&&SUCCEEDED(dev->SetRenderState(D3DRS_COLORWRITEENABLE,0))&&
        SUCCEEDED(dev->SetRenderState(D3DRS_ZENABLE,D3DZB_FALSE))&&SUCCEEDED(dev->SetRenderState(D3DRS_ZWRITEENABLE,FALSE))&&
        SUCCEEDED(dev->SetRenderState(D3DRS_STENCILENABLE,FALSE))&&
        SUCCEEDED(dev->DrawPrimitiveUP(D3DPT_TRIANGLELIST,1,q,sizeof(Vertex)));
    const bool restored=SUCCEEDED(state->Apply());state->Release();return ok&&restored;
}
HRESULT WINAPI present_frame(IDirect3DDevice9* dev,const RECT* src,const RECT* dst,HWND window,const RGNDATA* dirty){
    if(dev!=overlay_device)return real_present(dev,src,dst,window,dirty);
    ++present_calls;
    if(native_fallback.active()&&in_network_menu()){render_route.begin_present();return real_present(dev,src,dst,window,dirty);}
    const bool fallback=render_route.begin_present();
    // Normal EndScene already rendered this frame. Use an independent,
    // balanced scene only if a cached game call bypassed our EndScene.
    if(fallback){
        const bool relevant=in_network_menu()||in_network_battle();
        if(relevant&&slot_owned(end_slot,reinterpret_cast<void*>(end_scene))&&
           slot_owned(present_slot,reinterpret_cast<void*>(present_frame))&&
           (!window||window==game_hwnd)&&!src&&!dst&&!dirty&&
           dev->TestCooperativeLevel()==D3D_OK&&
           menu_drawable(query_render_mode(dev),menu_window_visible(),menu_focused())&&default_backbuffer(dev)&&
           SUCCEEDED(dev->BeginScene())){
            in_present_fallback=true;fallback_scene_open=true;++present_fallback_calls;
            // end_scene performs exactly one real EndScene and optional F9 capture.
            // This invokes our own wrapper directly, not OIOverlay's call-site hook.
            HRESULT hr=E_FAIL;
            try{hr=end_scene(dev);}catch(...){
                // A C++ failure before the original EndScene must still close
                // our scene. Never issue a second EndScene after it was called.
                if(fallback_scene_open)call_original_end(dev);
                last_panel_render=0;ownership.rendered(false);keys.reset();
            }
            in_present_fallback=false;fallback_scene_open=false;
            if(FAILED(hr)){++present_probe_failures;render_route.invalidate();}
        }else{
            if(relevant)++present_probe_failures;
            render_route.invalidate();
            if(ownership.draws_rank()){last_panel_render=0;ownership.rendered(false);keys.reset();}
        }
    }
    const auto hr=real_present(dev,src,dst,window,dirty);
    if(FAILED(hr)){render_route.invalidate();last_panel_render=0;ownership.rendered(false);}
    return hr;
}
HRESULT WINAPI create_device(IDirect3D9* api,UINT a,D3DDEVTYPE t,HWND hwnd,DWORD flags,D3DPRESENT_PARAMETERS* p,IDirect3DDevice9** out){
    HRESULT hr=real_create(api,a,t,hwnd,flags,p,out);
    if(SUCCEEDED(hr)&&p&&out&&*out){
        select_overlay_device(*out);
        game_hwnd=p->hDeviceWindow?p->hDeviceWindow:hwnd;render_mode=RenderMode::unknown;
        auto slot=*reinterpret_cast<void***>(*out)+42;
        if(!end_slot){
            void* prior=*slot;real_end=reinterpret_cast<EndFn>(prior);
            if(prior!=reinterpret_cast<void*>(end_scene)&&swap_slot(slot,reinterpret_cast<void*>(end_scene),prior)){
                end_slot=slot;note(L"overlay-status.txt","EndScene installed\n");
            }
        }
    }else{render_mode=RenderMode::unknown;}
    return hr;
}
}
bool InstallMenuOverlay(IDirect3D9* api,const std::wstring& dir){
    if(!api||dir.empty()||create_slot)return false;
    folder=dir;load_prefs();
    auto slot=*reinterpret_cast<void***>(api)+16;void* prior=*slot;
    if(prior==reinterpret_cast<void*>(create_device))return false;
    real_create=reinterpret_cast<CreateFn>(prior);
    if(!swap_slot(slot,reinterpret_cast<void*>(create_device),prior))return false;
    create_slot=slot;
    note(L"overlay-status.txt","CreateDevice installed\n");return true;
}

void SetGiurollDesyncQuery(GiurollDesyncQuery query){desync_query=query;}
void SetGiurollSettingsModule(HMODULE mod){
    using Abi=unsigned(__cdecl*)();
    auto abi=reinterpret_cast<Abi>(GetProcAddress(mod,"sokurank_settings_abi_v1"));
    live_settings=abi&&abi()==1?reinterpret_cast<SettingsApply>(GetProcAddress(mod,"sokurank_apply_settings_v1")):nullptr;
}

bool ConfigureSharedOverlay(const std::wstring& dir){
    if(dir.empty()||create_slot||shared_mode)return false;
    folder=dir;shared_mode=true;return true;
}
void AttachSharedDevice(){
    if(!shared_mode&&!create_slot)return;
    ++attach_attempts;
    auto report=[](const char* state){
        auto now=GetTickCount64();
        if(std::strcmp(state,attach_state)||!attach_note_tick||now-attach_note_tick>=1000){
            attach_state=state;attach_note_tick=now;
            auto msg=std::string("schema=1\nstate=")+state+"\nattempts="+std::to_string(attach_attempts)+"\n";
            note(L"overlay-discovery.txt",msg.c_str());
        }
    };
    IDirect3DDevice9* dev=nullptr; HWND hwnd=nullptr;void** table=nullptr;void* prior=nullptr;
    if(!get(0x8a0e30,dev)||!dev){report("device_pointer");return;}
    if(!get(reinterpret_cast<std::uintptr_t>(dev),table)||!table
        ||!get(reinterpret_cast<std::uintptr_t>(table+42),prior)||!prior){report("end_scene_pointer");return;}
    // Use the device's creation/focus window if the fixed HWND is stale.
    // Restrict to the actual game process.
    get(0x89ff90,hwnd);
    hwnd=presentation_window(dev,hwnd);
    if(!hwnd){report("window_pointer");return;}
    select_overlay_device(dev);
    if(prior==reinterpret_cast<void*>(end_scene)){
        if(real_end){end_slot=table+42;game_hwnd=hwnd;attach_present(table);report("attached");}
        else report("hook_original_missing");
        return;
    }
    // If a device was recreated, a new vtable using the same original may
    // be hooked. Never replace a competing unknown method after attachment.
    if(end_slot&&real_end&&prior!=reinterpret_cast<void*>(real_end)){report("hook_conflict");return;}
    if(dev->TestCooperativeLevel()!=D3D_OK){report("device_unready");return;}
    if(!drawable_mode(query_render_mode(dev))){report("mode_unknown");return;}
    load_prefs();game_hwnd=hwnd;render_mode=RenderMode::unknown;
    auto previous=real_end;real_end=reinterpret_cast<EndFn>(prior);
    if(swap_slot(table+42,reinterpret_cast<void*>(end_scene),prior)){
        end_slot=table+42;attach_present(table);report("attached");
        note(L"overlay-status.txt",shared_mode?"SWRSToys shared EndScene installed\n":"Device EndScene installed\n");
    }else{real_end=previous;report("swap_failed");}
}
void ConfirmMenuHooksInstalled(){hooks_ready=true;}
void BeginMenuRoot(bool new_session){
    ranked_choice_input.reset();native_fallback.reset();native_capture_pending=false;
    if(render_route.route()==RenderRoute::native_menu)render_route.invalidate();
    if(new_session)rank_preferred=true;
    panel.leave();keys.reset();decimal_keys.reset();focus.synchronize({},L"");
    last_panel_render=0;had_focus=false;last_toggle=false;
    last_f8=(GetAsyncKeyState(VK_F8)&0x8000)!=0;
    last_input_f9=(GetAsyncKeyState(VK_F9)&0x8000)!=0;
    ownership.leave();retry.begin(rank_preferred);first_root_frame=true;
    menu_note(true);
}
void LeaveMenuRoot(){
    native_fallback.reset();native_capture_pending=false;
    if(render_route.route()==RenderRoute::native_menu)render_route.invalidate();
    ownership.leave();retry.cancel();first_root_frame=false;keys.reset();decimal_keys.reset();last_panel_render=0;had_focus=false;
    last_toggle=false;
}
bool SuppressNativeMenuRender(){return render_route.route()!=RenderRoute::native_menu&&ownership.draws_rank()&&menu_available();}
bool DrawNativeMenuFallback(){
    if(!shared_mode||!hooks_ready||!MenuHooksIntact()||!in_network_menu())return false;
    ++native_render_calls;
    const auto now=GetTickCount64();
    if(!native_fallback.candidate(render_route.route()!=RenderRoute::native_menu&&render_route.fresh(now)))return false;
    IDirect3DDevice9* dev=nullptr;
    const auto fail=[](){++native_probe_failures;native_fallback.failed();render_route.invalidate();last_panel_render=0;ownership.rendered(false);keys.reset();return false;};
    if(!get(0x8a0e30,dev)||!dev||dev!=overlay_device||!menu_window_visible()||dev->TestCooperativeLevel()!=D3D_OK)return fail();
    render_mode=query_render_mode(dev);
    if(!menu_drawable(render_mode,menu_window_visible(),menu_focused())||!default_backbuffer(dev))return fail();
    // Verify the actual in-scene callback, not just device presence.
    if(!native_fallback.active()||!ownership.draws_rank()){
        if(!probe_native_scene(dev))return fail();
    }
    native_fallback.verified();render_route.ready(RenderRoute::native_menu,now);
    if(!ownership.draws_rank())return false;
    try{
        if(!draw_rank_panel(dev))return fail();
        ++native_draw_calls;was_menu=true;return true;
    }catch(...){return fail();}
}
void CaptureNativeMenuFallback(){
    if(!native_capture_pending||!native_fallback.active())return;
    native_capture_pending=false;
    if(!MenuHooksIntact()||!in_network_menu()||!menu_focused()||!menu_window_visible()||!overlay_device||
       overlay_device->TestCooperativeLevel()!=D3D_OK||query_render_mode(overlay_device)!=RenderMode::windowed)return;
    IDirect3DDevice9* current=nullptr;
    if(!get(0x8a0e30,current)||current!=overlay_device||!default_backbuffer(current))return;
    ++native_capture_calls;
    const bool ok=SaveMenuBackbuffer(current,folder+L"\\sokurank\\menu-capture.bmp");
    note(L"menu-capture-status.txt",ok?"saved\n":"unavailable\n");
}
bool ProcessMenuInput(const sokurank::GameInput& input,bool valid){
    if(!in_network_menu()){LeaveMenuRoot();return false;}
    const bool focused=menu_focused(),available=menu_available(true);
    const bool f8=(GetAsyncKeyState(VK_F8)&0x8000)!=0;
    if(f8&&!last_f8&&focused)++f8_edges;
    const bool f9=(GetAsyncKeyState(VK_F9)&0x8000)!=0;
    if(f9&&!last_input_f9&&focused){++f9_edges;if(native_fallback.active())native_capture_pending=true;}
    if(!focused)native_capture_pending=false;
    last_input_f9=f9;
    if(valid)++input_valid_frames;else ++input_invalid_frames;
    unsigned digit_mask=0;
    if(focused&&ownership.owner()==MenuOwner::Rank&&panel.screen==Screen::Friend&&FocusNav::is_digit(focus.current())){
        for(int n=0;n<10;++n)
            if((GetAsyncKeyState('0'+n)&0x8000)||(GetAsyncKeyState(VK_NUMPAD0+n)&0x8000))digit_mask|=1u<<n;
    }
    const bool card=valid&&input.change_card>0;
    const bool toggle=focused&&had_focus&&((!digit_mask&&valid&&card&&!last_toggle&&input.change_card==1)||(f8&&!last_f8));
    last_toggle=card;last_f8=f8;
    if(!focused||!had_focus){keys.reset();decimal_keys.reset();}
    had_focus=focused;
    if(toggle&&ownership.owner()!=MenuOwner::Drain){
        if(ownership.draws_rank()){menu_sound(0x29);request_native();}
        else{
            rank_preferred=true;retry.begin(true);panel.leave();focus.synchronize({},L"");keys.reset();last_panel_render=0;
            if(available&&valid&&retry.acquire(true,true,GetTickCount64())){ownership.open(true);++menu_acquires;menu_sound(0x28);}
        }
    }
    // Device/window/active input can become available AFTER first root
    // entry. Open on a neutral frame even in a visible background window.
    const bool safe_open=(first_root_frame&&focused)||(input.menu_neutral()&&!f8);
    first_root_frame=false;
    if(!available)++unavailable_frames;
    if(!focused)++unfocused_frames;
    if(valid&&!safe_open)++held_frames;
    if(ownership.owner()==MenuOwner::Native&&retry.acquire(available&&valid,safe_open,GetTickCount64())){
        panel.leave();focus.synchronize({},L"");keys.reset();last_panel_render=0;
        ownership.open(true);++menu_acquires;
    }
    const auto before=ownership.owner();
    const bool fresh=last_panel_render&&GetTickCount64()-last_panel_render<=250;
    // In the verified root keep an already drawn background panel even
    // if Windows temporarily stops supplying the selected input manager.
    // Native actions and menu navigation remain disabled until focus returns.
    const bool background_owned=!focused&&available&&fresh&&ownership.owner()==MenuOwner::Rank;
    const bool block=ownership.block_native(valid||background_owned,available,fresh,input.menu_neutral()&&!f8&&focused);
    if(!block){keys.reset();decimal_keys.reset();if(before!=MenuOwner::Native)++native_releases;menu_note();return false;}
    ++native_blocks;
    if(ownership.owner()==MenuOwner::Rank&&focused&&fresh&&!toggle){
        bool typed=false;
        if(panel.screen==Screen::Friend&&FocusNav::is_digit(focus.current())){
            const int digit=decimal_keys.feed(digit_mask);
            if(digit>=0&&focus.enter_friend_digit(friend_digits,digit)){
                typed=true;keys.reset();++menu_actions;menu_sound(0x27);menu_note(true);
            }
        }else decimal_keys.reset();
        if(digit_mask)keys.reset();
        if(!typed&&!digit_mask){
            const auto edge=keys.feed(input);
            if(edge!=Navigate::None){++menu_actions;navigate(edge);menu_note(true);}
        }
    }else{keys.reset();decimal_keys.reset();}
    if(before==MenuOwner::Drain&&ownership.owner()==MenuOwner::Native)++native_releases;
    menu_note();
    return true;
}

void ApplyDisplayPreference(){
    if(folder.empty())return;
    if(display_request<0){
        wchar_t mode[24]{};
        display_request=GetEnvironmentVariableW(L"SOKURANK_DISPLAY_MODE",mode,24)==10&&!wcscmp(mode,L"borderless")?1:0;
    }
    if(display_attempted||(!display_request&&!display_pending&&!display_owned))return;
    // Never interfere with a registered WindowResizer or an active match.
    if(display_pending&&!maintenance_available())return;
    wchar_t lock[4]{};
    if(GetEnvironmentVariableW(L"SOKURANK_DISPLAY_LOCK",lock,4)==1&&lock[0]==L'1'&&display_request){display_pending=false;display_attempted=true;return;}
    auto report=[](const char* value){
        if(display_note!=value){display_note=value;note(L"display-status.txt",value);}
    };
    if(!in_network_menu())return;
    IDirect3DDevice9* dev=nullptr;HWND hwnd=nullptr;
    if(!get(0x8a0e30,dev)||!dev||!get(0x89ff90,hwnd)||!hwnd||!IsWindow(hwnd)){report("waiting_window");return;}
    DWORD pid=0;DWORD tid=GetWindowThreadProcessId(hwnd,&pid);
    if(pid!=GetCurrentProcessId()||tid!=GetCurrentThreadId()||GetAncestor(hwnd,GA_ROOT)!=hwnd||GetForegroundWindow()!=hwnd||IsIconic(hwnd)||IsZoomed(hwnd)){
        report("waiting_window");return;
    }
    // Never modify the mode of an exclusive fullscreen D3D swap chain.
    void** table=nullptr;void* method=nullptr;MEMORY_BASIC_INFORMATION mbi{};
    if(!get(reinterpret_cast<std::uintptr_t>(dev),table)||!table
       ||!get(reinterpret_cast<std::uintptr_t>(table+14),method)||!method
       ||!VirtualQuery(method,&mbi,sizeof(mbi))||mbi.State!=MEM_COMMIT||(mbi.Protect&(PAGE_GUARD|PAGE_NOACCESS))){
        report("waiting_window");return;
    }
    auto protection=mbi.Protect&0xff;
    if(protection!=PAGE_EXECUTE&&protection!=PAGE_EXECUTE_READ&&protection!=PAGE_EXECUTE_READWRITE&&protection!=PAGE_EXECUTE_WRITECOPY){report("waiting_window");return;}
    if(!is_windowed(dev)){report("waiting_windowed");return;}
    if(dev->TestCooperativeLevel()!=D3D_OK){report("waiting_device");return;}
    auto persist=[&](){
        if(display_pending&&!note(L"display-preference.txt",display_request?"borderless\n":"original\n")){display_attempted=false;return;}
        display_pending=false;display_attempted=true;
    };
    if(display_owned){
        RECT current{};
        if(hwnd!=display_owner||GetWindowLongW(hwnd,GWL_STYLE)!=owned_style||GetWindowLongW(hwnd,GWL_EXSTYLE)!=owned_ex||!GetWindowRect(hwnd,&current)||!EqualRect(&current,&owned_rect)){
            display_owned=false;display_attempted=true;display_pending=false;report("display_conflict");return;
        }
        if(display_request){report("borderless_applied");persist();return;}
        auto set=[&](int idx,LONG v){SetLastError(0);return SetWindowLongW(hwnd,idx,v)!=0||GetLastError()==0;};
        auto move=[&](const RECT& r){return SetWindowPos(hwnd,nullptr,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOZORDER|SWP_NOOWNERZORDER|SWP_NOACTIVATE|SWP_FRAMECHANGED)!=0;};
        bool a=set(GWL_STYLE,original_style),b=set(GWL_EXSTYLE,original_ex),c=move(original_rect);
        if(!(a&&b&&c)){set(GWL_STYLE,owned_style);set(GWL_EXSTYLE,owned_ex);move(owned_rect);display_pending=false;display_attempted=true;report("borderless_restore_failed");return;}
        display_owned=false;report("original_restored");persist();return;
    }
    if(!display_request){report("original_unchanged");persist();return;}
    MONITORINFO info{};info.cbSize=sizeof(info);RECT previous{};
    auto monitor=MonitorFromWindow(hwnd,MONITOR_DEFAULTTONEAREST);
    sokurank::BorderlessRect fit{};
    if(!monitor||!GetMonitorInfoW(monitor,&info)||!sokurank::fit_borderless({info.rcMonitor.left,info.rcMonitor.top,info.rcMonitor.right,info.rcMonitor.bottom},fit)||!GetWindowRect(hwnd,&previous)){
        report("geometry_unavailable");return;
    }
    // One-shot on the game's menu update thread, not from EndScene or DllMain.
    SetLastError(0);LONG style=GetWindowLongW(hwnd,GWL_STYLE);
    if(!style&&GetLastError()){report("style_read_failed");display_attempted=true;return;}
    SetLastError(0);LONG ex=GetWindowLongW(hwnd,GWL_EXSTYLE);
    if(!ex&&GetLastError()){report("style_read_failed");display_attempted=true;return;}
    const LONG changed=(style&~(WS_CAPTION|WS_THICKFRAME|WS_MINIMIZEBOX|WS_MAXIMIZEBOX))|WS_POPUP;
    const LONG changed_ex=ex&~(WS_EX_DLGMODALFRAME|WS_EX_CLIENTEDGE|WS_EX_STATICEDGE|WS_EX_WINDOWEDGE);
    display_attempted=true;
    auto set=[&](int index,LONG value){SetLastError(0);LONG old=SetWindowLongW(hwnd,index,value);return old!=0||GetLastError()==0;};
    UINT flags=SWP_NOZORDER|SWP_NOOWNERZORDER|SWP_NOACTIVATE|SWP_FRAMECHANGED;
    RECT client{};
    const bool applied=set(GWL_STYLE,changed)&&set(GWL_EXSTYLE,changed_ex)&&SetWindowPos(hwnd,nullptr,fit.x,fit.y,fit.width,fit.height,flags)
        &&GetClientRect(hwnd,&client)&&client.right-client.left==fit.width&&client.bottom-client.top==fit.height;
    if(!applied){
        bool a=set(GWL_STYLE,style),b=set(GWL_EXSTYLE,ex);
        bool c=SetWindowPos(hwnd,nullptr,previous.left,previous.top,previous.right-previous.left,previous.bottom-previous.top,flags)!=0;
        display_pending=false;report(a&&b&&c?"borderless_failed_restored":"borderless_restore_failed");return;
    }
    original_style=style;original_ex=ex;original_rect=previous;
    display_owner=hwnd;owned_style=GetWindowLongW(hwnd,GWL_STYLE);owned_ex=GetWindowLongW(hwnd,GWL_EXSTYLE);
    display_owned=GetWindowRect(hwnd,&owned_rect)!=0;
    if(!display_owned){set(GWL_STYLE,style);set(GWL_EXSTYLE,ex);SetWindowPos(hwnd,nullptr,previous.left,previous.top,previous.right-previous.left,previous.bottom-previous.top,flags);display_pending=false;report("borderless_restore_failed");return;}
    report("borderless_applied");persist();
}
