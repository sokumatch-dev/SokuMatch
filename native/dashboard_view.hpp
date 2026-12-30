#pragma once
#include "panel_model.hpp"
#include "status_snapshot.hpp"
#include <ctime>
namespace sokurank {
inline std::wstring dash_get(const StatusSnapshot& d,const std::wstring& key){
    auto i=d.find(key);return i==d.end()?L"":i->second;
}
inline std::wstring dash_prefix(const Panel& p){
    if(p.screen==Screen::Ranking)return L"rank";
    if(p.screen==Screen::History)return p.filter==1?L"hist_rank":p.filter==2?L"hist_free":L"hist";
    return p.filter==1?L"char_free":L"char_rank";
}
inline int dash_count(const StatusSnapshot& d,const Panel& p){
    auto s=dash_get(d,dash_prefix(p)+L"_count");
    if(s.empty()||s.size()>2||s.find_first_not_of(L"0123456789")!=std::wstring::npos)return 0;
    return std::clamp(std::stoi(s),0,p.screen==Screen::Characters?20:p.screen==Screen::Ranking?30:24);
}
// Three two-line rows fit between 136 and 254 (39px each).
inline constexpr int dash_page_size=3;
inline int dash_pages(const StatusSnapshot& d,const Panel& p){return std::max(1,(dash_count(d,p)+dash_page_size-1)/dash_page_size);}
inline bool dash_fresh(const StatusSnapshot& d,std::time_t now){
    auto s=dash_get(d,L"updated_at");
    if(s.empty()||s.size()>12||s.find_first_not_of(L"0123456789")!=std::wstring::npos)return false;
    auto age=static_cast<long long>(now)-std::stoll(s);
    return age>=-2&&age<=60;
}
}
