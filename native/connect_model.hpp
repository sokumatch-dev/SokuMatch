#pragma once
#include <string>
#include <vector>
#include <sstream>
#include <cstdint>
#include <cstddef>
#include <array>
#include <limits>
#include <algorithm>
#include <set>
namespace sokurank {
// Verified stock 1.10a CMenuConnect process selects root by main state only.
// The submenu byte is not part of the root state and can be stale/uninitialized.
// Require a positively identified top-of-stack object; a nested stack is normal.
inline constexpr bool active_connect_root(unsigned scene, unsigned depth, bool top,
                                           std::uint32_t vtable, unsigned choice) {
    return scene==2u && depth>0u && top && vtable==0x859300u && choice==0u;
}
struct MenuLayout {
    std::uint32_t vt,network;
    std::uint8_t choice,subchoice;
    std::uint8_t padding0[942];
    std::uint8_t not_spectate,spectate;
    std::uint8_t padding1[110];
    std::int32_t port;
    std::uint8_t padding2[4];
    char ip[20];
    std::uint8_t padding3[2560];
    std::uint8_t join_flag;
};
static_assert(offsetof(MenuLayout,not_spectate)==952);
static_assert(offsetof(MenuLayout,port)==1064);
static_assert(offsetof(MenuLayout,ip)==1072);
static_assert(offsetof(MenuLayout,join_flag)==3652);

struct ConnectRequest {std::string match,id,role,ip; int port=0; std::uint64_t deadline=0;};
inline bool decimal(const std::string& s,std::uint64_t& v){
    if(s.empty()||s.size()>19||(s.size()>1&&s[0]=='0'))return false;
    v=0;for(char c:s){if(c<'0'||c>'9')return false;v=v*10+static_cast<unsigned>(c-'0');}
    return true;
}
inline bool hexid(const std::string& s){return s.size()==32&&std::all_of(s.begin(),s.end(),[](char c){return (c>='0'&&c<='9')||(c>='a'&&c<='f');});}
inline bool private_ip(const std::string& s){
    std::array<int,4> oct{};std::istringstream in(s);std::string part;
    for(int i=0;i<4;i++){std::uint64_t n=0;if(!std::getline(in,part,'.')||!decimal(part,n)||n>255)return false;oct[i]=static_cast<int>(n);}
    if(std::count(s.begin(),s.end(),'.')!=3)return false;
    return oct[0]==127||oct[0]==10||(oct[0]==172&&oct[1]>=16&&oct[1]<=31)||(oct[0]==192&&oct[1]==168);
}
inline bool parse_connect(const std::string& text,std::uint64_t now,ConnectRequest& out){
    if(text.size()>240||text.empty()||text.back()!='\n')return false;
    std::istringstream in(text);std::vector<std::string> lines;std::string line;
    while(std::getline(in,line))lines.push_back(line);
    if(lines.size()!=7||lines[0]!="SRCONNECT1"||!hexid(lines[1])||!hexid(lines[2])||
        (lines[3]!="host"&&lines[3]!="guest")||!private_ip(lines[4]))return false;
    std::uint64_t port=0,deadline=0;
    if(!decimal(lines[5],port)||port<1024||port>65535||!decimal(lines[6],deadline)||deadline<now||deadline-now>60)return false;
    out={lines[1],lines[2],lines[3],lines[4],static_cast<int>(port),deadline};return true;
}
// A successful dispatch may be rearmed once, for the same last request only.
struct DispatchGate {
    bool consumed=false;
    std::string last;
    std::set<std::string> seen;
    bool claim(const std::string& id){
        if(consumed)return false;
        consumed=true;last.clear();
        if(!hexid(id)||seen.size()>=100||!seen.insert(id).second)return false;
        last=id;return true;
    }
    bool release(const std::string& id){
        if(!consumed||last.empty()||last!=id||seen.size()>=100)return false;
        consumed=false;last.clear();return true;
    }
};
inline bool parse_rearm(const std::string& text,std::uint64_t now,std::string& id){
    if(text.size()>80||text.empty()||text.back()!='\n')return false;
    std::istringstream in(text);std::string magic,deadline,extra;
    if(!std::getline(in,magic)||!std::getline(in,id)||!std::getline(in,deadline)||std::getline(in,extra))return false;
    std::uint64_t expires=0;
    return magic=="SRREARM1"&&hexid(id)&&decimal(deadline,expires)&&expires>=now&&expires-now<=120;
}
}
