// Experimental 1.10a only. Structure/entry points from MIT InGameHostlist/SokuMan.hpp.
// Calls the game's existing host/join methods on the connect menu update thread.
// No arbitrary process targets, public IPs, shell commands, or external service.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include "connect_adapter.hpp"
#include "connect_model.hpp"
#include "overlay.hpp"
#include <cstdint>
#include <cstddef>
#include <cstring>
namespace {
using sokurank::ConnectRequest;
using Update=int(__thiscall*)(void*);
using ConnectFn=void(__thiscall*)(void*);
Update original=nullptr, original_render=nullptr;
void* current_menu=nullptr;
bool root_seen=false;
bool hook_installed=false,hook_lost=false;
void* observed_root=nullptr;
ULONGLONG observed_tick=0,diag_tick=0;
unsigned process_calls=0,render_calls=0,root_calls=0;
unsigned scene_rejections=0,active_rejections=0,object_rejections=0,submenu_rejections=0,stack_rejections=0;
unsigned input_missing=0,input_unreadable=0,input_changed=0,input_implausible=0,input_verified=0;
const char* root_reason="not_observed";
const char* root_source="none";
constexpr std::uintptr_t menu_vtable=0x859300;
constexpr std::uintptr_t stock_process=0x449160, stock_render=0x445e20;
constexpr unsigned process_slot=2, render_slot=3;
std::wstring dir;
sokurank::DispatchGate gate;
bool last_dispatch_ok=false, lan_enabled=false, resume_rank=false;
std::string host_request;
void* host_menu=nullptr;
ULONGLONG host_tick=0, return_since=0, return_tick=0;
// Fixed-size layout for the documented 32-bit stock 1.10a CMenuConnect.
using sokurank::MenuLayout;
template<class T> bool read(std::uintptr_t address,T& out){
    SIZE_T n=0;return address>0x10000&&ReadProcessMemory(GetCurrentProcess(),reinterpret_cast<void*>(address),&out,sizeof(out),&n)&&n==sizeof(out);
}
bool writable(void* p,SIZE_T size){
    MEMORY_BASIC_INFORMATION m{};
    if(!VirtualQuery(p,&m,sizeof(m))||m.State!=MEM_COMMIT||(m.Protect&(PAGE_GUARD|PAGE_NOACCESS)))return false;
    auto prot=m.Protect&0xff;
    if(prot!=PAGE_READWRITE&&prot!=PAGE_WRITECOPY&&prot!=PAGE_EXECUTE_READWRITE&&prot!=PAGE_EXECUTE_WRITECOPY)return false;
    auto start=reinterpret_cast<std::uintptr_t>(p),base=reinterpret_cast<std::uintptr_t>(m.BaseAddress);
    return start>=base&&start-base<=m.RegionSize&&size<=m.RegionSize-(start-base);
}
bool executable(std::uintptr_t p){
    MEMORY_BASIC_INFORMATION m{};
    if(!VirtualQuery(reinterpret_cast<void*>(p),&m,sizeof(m))||m.State!=MEM_COMMIT||
        m.AllocationBase!=GetModuleHandleW(nullptr)||(m.Protect&(PAGE_GUARD|PAGE_NOACCESS)))return false;
    auto q=m.Protect&0xff;return q==PAGE_EXECUTE||q==PAGE_EXECUTE_READ||q==PAGE_EXECUTE_READWRITE||q==PAGE_EXECUTE_WRITECOPY;
}
// Stock menu list size is a DWORD, not an active boolean. The last
// list node is the actual process/render target, regardless of stack depth.
bool top_menu(std::uint32_t& top,std::uint32_t& depth){
    std::uint32_t head=0,node=0,confirm_depth=0;
    return read(0x89a88c,depth)&&depth>0&&
        read(0x89a888,head)&&head<0xfffffffbu&&read(head+4,node)&&node!=head&&
        node<0xfffffff7u&&read(node+8,top)&&top>0x10000u&&
        read(0x89a88c,confirm_depth)&&depth==confirm_depth;
}
// Only the current stock connect object may own input or dispatch a request.
// Subchoice is deliberately not consulted when choice==0.
bool ui_root(void* menu){
    root_source="none";
    std::uint8_t scene=0,choice=0;
    std::uint32_t vt=0,top=0,depth=0;
    auto ptr=reinterpret_cast<std::uintptr_t>(menu);
    if(!read(0x8a0044,scene)||scene!=2){root_reason="scene";return false;}
    if(!top_menu(top,depth)){root_reason="active";return false;}
    if(top!=ptr){root_reason="stack_other";return false;}
    if(ptr>0xfffffff6u||!read(ptr,vt)||vt!=menu_vtable){root_reason="object";return false;}
    if(!read(ptr+8,choice)||!sokurank::active_connect_root(scene,depth,true,vt,choice)){
        root_reason="submenu";return false;
    }
    root_reason="ready";root_source="stack";
    return true;
}
bool root_menu(void* menu){return ui_root(menu);}
void observe_root(void* menu,bool root){
    observed_root=root?menu:nullptr;observed_tick=root?GetTickCount64():0;
}
std::uint64_t unix_now(){
    FILETIME t{};GetSystemTimeAsFileTime(&t);
    ULARGE_INTEGER x{};x.LowPart=t.dwLowDateTime;x.HighPart=t.dwHighDateTime;
    return x.QuadPart/10000000ULL-11644473600ULL;
}
void write_status(const std::wstring& filename,const std::string& body,bool durable=true){
    auto temp=dir+filename+L".tmp",dest=dir+filename;
    HANDLE h=CreateFileW(temp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return;
    DWORD n=0;bool ok=WriteFile(h,body.data(),static_cast<DWORD>(body.size()),&n,nullptr)&&n==body.size()&&(!durable||FlushFileBuffers(h));
    CloseHandle(h);
    if(ok)ok=MoveFileExW(temp.c_str(),dest.c_str(),MOVEFILE_REPLACE_EXISTING|(durable?MOVEFILE_WRITE_THROUGH:0))!=0;
    if(!ok)DeleteFileW(temp.c_str());
}
void observe_diagnostic(){
    auto now=GetTickCount64();if(diag_tick&&now-diag_tick<1000)return;diag_tick=now;
    write_status(L"menu-discovery.txt",std::string("schema=1\nprocess_calls=")+std::to_string(process_calls)
        +"\nrender_calls="+std::to_string(render_calls)+"\nroot_calls="+std::to_string(root_calls)
        +"\nreason="+root_reason+"\nsource="+root_source
        +"\nscene_rejections="+std::to_string(scene_rejections)+"\nactive_rejections="+std::to_string(active_rejections)
        +"\nobject_rejections="+std::to_string(object_rejections)+"\nsubmenu_rejections="+std::to_string(submenu_rejections)
        +"\nstack_rejections="+std::to_string(stack_rejections)+"\ninput_missing="+std::to_string(input_missing)
        +"\ninput_unreadable="+std::to_string(input_unreadable)+"\ninput_changed="+std::to_string(input_changed)
        +"\ninput_implausible="+std::to_string(input_implausible)+"\ninput_verified="+std::to_string(input_verified)+"\n",false);
}
bool dispatch(void* obj,const ConnectRequest& r){
    if(!root_menu(obj)||!writable(obj,sizeof(MenuLayout)))return false;
    auto m=static_cast<MenuLayout*>(obj);
    if(r.role=="host"){
        constexpr std::uintptr_t fn=0x446a40;
        if(!executable(fn))return false;
        m->port=r.port;m->spectate=0;m->choice=1;m->subchoice=2;
        reinterpret_cast<ConnectFn>(fn)(obj);
    }else{
        constexpr std::uintptr_t fn=0x446b20;
        if(!executable(fn)||r.ip.size()>=sizeof(m->ip))return false;
        std::memset(m->ip,0,sizeof(m->ip));std::memcpy(m->ip,r.ip.data(),r.ip.size());
        m->port=r.port;m->choice=2;m->subchoice=3;m->join_flag=1;m->not_spectate=1;
        reinterpret_cast<ConnectFn>(fn)(obj);
    }
    return true; // only means invocation returned, not that connection succeeded
}
void consume(void* obj){
    if(gate.consumed||!root_menu(obj))return;
    const auto request=dir+L"connect-request.txt",processing=dir+L"connect-processing.txt";
    if(!MoveFileExW(request.c_str(),processing.c_str(),MOVEFILE_WRITE_THROUGH))return;
    // Parse failure locks the gate; only a successful dispatch may be rearmed.
    char buf[241]{};DWORD count=0;
    HANDLE h=CreateFileW(processing.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    bool read_ok=false;
    if(h!=INVALID_HANDLE_VALUE){read_ok=ReadFile(h,buf,sizeof(buf),&count,nullptr)!=0;CloseHandle(h);}
    ConnectRequest r;
    if(read_ok&&sokurank::parse_connect(std::string(buf,count),unix_now(),r)&&gate.claim(r.id)){
        bool ok=dispatch(obj,r);last_dispatch_ok=ok;resume_rank=ok;return_since=return_tick=0;
        if(ok&&r.role=="host"){host_request=r.id;host_menu=obj;}
        write_status(L"connect-result.txt","SRCONNECT1\n"+r.id+"\n"+(ok?"dispatched":"rejected")+"\n");
    }else {gate.consumed=true;last_dispatch_ok=false;write_status(L"connect-error.txt","invalid_or_expired_request\n");}
    // Keep processing as immutable forensic record and never replay.
}
void rearm(void* obj){
    if(!gate.consumed||!last_dispatch_ok||!root_menu(obj))return;
    auto req=dir+L"rearm-request.txt",processing=dir+L"rearm-processing.txt";
    if(!MoveFileExW(req.c_str(),processing.c_str(),MOVEFILE_WRITE_THROUGH))return;
    char data[81]{};DWORD n=0;HANDLE h=CreateFileW(processing.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    bool ok=false;if(h!=INVALID_HANDLE_VALUE){ok=ReadFile(h,data,sizeof(data),&n,nullptr)!=0;CloseHandle(h);}
    std::string id;
    if(ok&&sokurank::parse_rearm(std::string(data,n),unix_now(),id)&&gate.release(id)){
        last_dispatch_ok=false;host_request.clear();host_menu=nullptr;host_tick=0;return_since=return_tick=0;
        DeleteFileW((dir+L"host-menu-status.txt").c_str());
        write_status(L"rearm-result.txt","SRREARM1\n"+id+"\nready\n");
    }else{last_dispatch_ok=false;write_status(L"rearm-error.txt","rearm_rejected\n");}
}
int __fastcall update(void* menu,void*){
    // Slot +2 is the actual menu process. Slot +3 is render. Never mask
    // the shared game input or call native process on a captured frame.
    ++process_calls;
    if(!MenuHooksIntact()){observe_root(nullptr,false);LeaveMenuRoot();current_menu=nullptr;root_seen=false;return original(menu);}
    const bool new_session=current_menu!=menu;
    if(new_session){LeaveMenuRoot();current_menu=menu;root_seen=false;}
    bool root=ui_root(menu);
    observe_root(menu,root);if(root)++root_calls;
    else if(!std::strcmp(root_reason,"scene"))++scene_rejections;
    else if(!std::strcmp(root_reason,"active"))++active_rejections;
    else if(!std::strcmp(root_reason,"object"))++object_rejections;
    else if(!std::strcmp(root_reason,"submenu"))++submenu_rejections;
    else if(!std::strcmp(root_reason,"stack_other"))++stack_rejections;
    sokurank::GameInput snapshot{};
    bool valid=false;
    bool blocked=false;
    if(root){
        AttachSharedDevice();
        if(!root_seen){BeginMenuRoot(new_session||resume_rank);resume_rank=false;}
        root_seen=true;
        // The original network process (0x448e00) uses the selected
        // input manager, which changes with the player's input device.
        std::uint32_t manager=0, confirmed=0;
        // Preserve rejection counts across profile changes; never export
        // memory addresses, input values or profile names.
        if(!read(0x89a394,manager)||manager>0xffffff9fu||manager<=0x10000u)++input_missing;
        else if(!read(manager+0x38,snapshot)||!read(0x89a394,confirmed))++input_unreadable;
        else if(manager!=confirmed)++input_changed;
        else if(!snapshot.plausible())++input_implausible;
        else {valid=true;++input_verified;}
        // A previously approved connection is dispatched only with neutral
        // input. Native mode and live battles otherwise remain unmodified.
        if(lan_enabled){rearm(menu);if(valid&&snapshot.neutral())consume(menu);}
        root=ui_root(menu);observe_root(menu,root);
        if(root)blocked=ProcessMenuInput(snapshot,valid);
    }
    observe_diagnostic();
    if(!root){LeaveMenuRoot();root_seen=false;}
    const int result=blocked?1:original(menu);
    if((result&0xff)==0){observe_root(nullptr,false);LeaveMenuRoot();current_menu=nullptr;root_seen=false;}
    else if(ui_root(menu)){observe_root(menu,true);ApplyDisplayPreference();}
    else {observe_root(nullptr,false);if(root_seen){LeaveMenuRoot();root_seen=false;}}
    // A root-menu return after dispatch is not an acknowledgment of a battle.
    // Publish only after remaining in the root for two seconds, bound to exact ticket.
    if(lan_enabled&&gate.consumed&&last_dispatch_ok&&!gate.last.empty()&&root_menu(menu)){
        auto now=GetTickCount64();
        if(!return_since)return_since=now;
        if(now-return_since>=2000&&(!return_tick||now-return_tick>=500)){
            return_tick=now;write_status(L"connect-return-status.txt","SRRETURN1\n"+gate.last+"\n"+std::to_string(unix_now())+"\n",false);
        }
    }else{ if(return_tick)DeleteFileW((dir+L"connect-return-status.txt").c_str());return_since=return_tick=0; }
    // Only a fresh observation of the same active menu; Python independently checks PID/UDP bind.
    if(menu==host_menu&&!host_request.empty()){
        auto now=GetTickCount64();
        if(!host_tick||now-host_tick>=500){
            host_tick=now;
            std::uint8_t scene=0,choice=0,sub=0;std::uint32_t vt=0,top=0,depth=0;auto ptr=reinterpret_cast<std::uintptr_t>(menu);
            bool waiting=read(0x8a0044,scene)&&scene==2&&top_menu(top,depth)&&top==ptr&&
                read(ptr,vt)&&vt==menu_vtable&&read(ptr+8,choice)&&read(ptr+9,sub)&&choice==1&&sub==2;
            if(waiting)write_status(L"host-menu-status.txt","SRHOST1\n"+host_request+"\nhost_menu\n"+std::to_string(unix_now())+"\n",false);
            else DeleteFileW((dir+L"host-menu-status.txt").c_str());
        }
    }
    return result;
}
}
int __fastcall render_menu(void* menu,void*){
    ++render_calls;
    const bool root=MenuHooksIntact()&&ui_root(menu);
    if(root){observe_root(menu,true);AttachSharedDevice();}
    observe_diagnostic();
    if(root){
        // The verified root callback runs inside the game's scene. The fallback
        // owns this frame only after its draw actually succeeds.
        const bool drawn=DrawNativeMenuFallback();
        const int result=(drawn||(SuppressNativeMenuRender()&&MenuHooksIntact()))?0:original_render(menu);
        CaptureNativeMenuFallback();
        return result;
    }
    return original_render(menu);
}
bool InstallConnectAdapter(const std::wstring& session_dir){
    if(original||session_dir.empty()||reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr))!=0x400000)return false;
    wchar_t flag[4]{};
    lan_enabled=GetEnvironmentVariableW(L"SOKURANK_LAN_TEST",flag,4)==1&&flag[0]==L'1';
    dir=session_dir+L"\\sokurank\\";
    auto slots=reinterpret_cast<void**>(menu_vtable);
    std::uintptr_t prev=0,prev_render=0;
    // Stock 1.10a vtable observed in the supplied EXE. Do not overwrite a
    // competing menu mod (including SokuLobbies itself) or unknown target.
    if(!read(reinterpret_cast<std::uintptr_t>(slots+process_slot),prev)||
       !read(reinterpret_cast<std::uintptr_t>(slots+render_slot),prev_render)||
       prev!=stock_process||prev_render!=stock_render||!executable(prev)||!executable(prev_render)){
        write_status(L"menu-hook-status.txt","conflict_or_unsupported\n");return false;
    }
    original=reinterpret_cast<Update>(prev);
    original_render=reinterpret_cast<Update>(prev_render);
    DWORD old=0;
    if(!VirtualProtect(slots+process_slot,2*sizeof(void*),PAGE_READWRITE,&old)){
        original=nullptr;original_render=nullptr;return false;
    }
    auto change=[](void** slot,void* replacement,void* expected){
        return InterlockedCompareExchangePointer(reinterpret_cast<PVOID volatile*>(slot),replacement,expected)==expected;
    };
    bool process_ok=change(slots+process_slot,reinterpret_cast<void*>(update),reinterpret_cast<void*>(prev));
    bool render_ok=process_ok&&change(slots+render_slot,reinterpret_cast<void*>(render_menu),reinterpret_cast<void*>(prev_render));
    if(process_ok&&!render_ok)change(slots+process_slot,reinterpret_cast<void*>(prev),reinterpret_cast<void*>(update));
    DWORD changed=0;VirtualProtect(slots+process_slot,2*sizeof(void*),old,&changed);
    if(!process_ok||!render_ok){
        // Retain valid originals even if another mod captured our hook.
        write_status(L"menu-hook-status.txt","install_failed\n");return false;
    }
    hook_installed=true;
    ConfirmMenuHooksInstalled();
    write_status(L"menu-hook-status.txt","process_slot=2\nrender_slot=3\nexclusive_ready=1\n");
    if(lan_enabled){write_status(L"connect-adapter-status.txt","ready\n");
    write_status(L"connect-continuous.txt","SRREARM1\n");}
    return true;
}
bool MenuHooksIntact(){
    std::uintptr_t process=0,render=0;
    const bool intact=original&&original_render&&
        read(menu_vtable+process_slot*sizeof(void*),process)&&
        read(menu_vtable+render_slot*sizeof(void*),render)&&
        process==reinterpret_cast<std::uintptr_t>(update)&&render==reinterpret_cast<std::uintptr_t>(render_menu);
    if(hook_installed&&!intact&&!hook_lost){
        hook_lost=true;
        write_status(L"menu-hook-status.txt","hook_lost_runtime\n");
        write_status(L"connect-adapter-status.txt","hook_conflict\n");
        DeleteFileW((dir+L"connect-continuous.txt").c_str());
    }
    return intact&&!hook_lost;
}

bool ObservedMenuRoot(){
    return observed_root&&GetTickCount64()-observed_tick<=250&&MenuHooksIntact()&&ui_root(observed_root);
}
bool CurrentMenuRoot(){
    std::uint32_t top=0,depth=0;
    return MenuHooksIntact()&&top_menu(top,depth)&&ui_root(reinterpret_cast<void*>(static_cast<std::uintptr_t>(top)));
}

bool StrictMenuRoot(){return ObservedMenuRoot()&&root_menu(observed_root);}

std::string ActiveConnectRequest(){return last_dispatch_ok?gate.last:std::string{};}
