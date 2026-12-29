#pragma once
#include "ui_language.hpp"
#include <cstdint>
#include <string>
#include <map>
#include <vector>
namespace sokurank {
// Decode UTF-16LE INI as one bounded, immutable generation; no Win32 INI cache.
using StatusSnapshot=std::map<std::wstring,std::wstring>;
inline std::wstring queue_count_text(const std::wstring& value,bool fresh){
    if(!fresh||value.empty()||value.size()>7||value.find_first_not_of(L"0123456789")!=std::wstring::npos||
        (value.size()==7&&value>L"1000000")||(value.size()>1&&value[0]==L'0'))return tr(L"取得不可");
    return value+tr(L"人");
}
inline bool parse_status_snapshot(const std::vector<unsigned char>& b,const std::wstring& section,StatusSnapshot& out){
    if(b.size()<4||b.size()>65536||b.size()%2||b[0]!=0xff||b[1]!=0xfe)return false;
    std::wstring text;
    for(size_t i=2;i<b.size();i+=2){
        auto c=static_cast<wchar_t>(static_cast<unsigned>(b[i])|(static_cast<unsigned>(b[i+1])<<8));
        if(!c)return false;text.push_back(c);
    }
    if(text.back()!=L'\n')return false;
    StatusSnapshot next;bool header=false;
    size_t start=0;
    while(start<text.size()){
        auto end=text.find(L'\n',start);if(end==std::wstring::npos)return false;
        auto line=text.substr(start,end-start);start=end+1;
        if(!line.empty()&&line.back()==L'\r')line.pop_back();
        if(line.empty())continue;
        if(!header){if(line!=L"["+section+L"]")return false;header=true;continue;}
        auto eq=line.find(L'=');
        if(eq==std::wstring::npos||eq==0)return false;
        auto key=line.substr(0,eq),value=line.substr(eq+1);
        if(key.find_first_not_of(L"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")!=std::wstring::npos)return false;
        if(!next.emplace(key,value).second)return false;
    }
    if(!header||next.empty())return false;
    if(section==L"Integration"){
        for(auto key:{L"state",L"mode",L"match_id",L"coordinator",L"updated_at",L"used"})if(!next.count(key)||next[key].empty())return false;
        auto& time=next[L"updated_at"];if(time.size()>15||time.find_first_not_of(L"0123456789")!=std::wstring::npos)return false;
        auto& mode=next[L"mode"];if(mode!=L"none"&&mode!=L"ranked"&&mode!=L"free")return false;
        auto& coord=next[L"coordinator"];if(coord!=L"ready"&&coord!=L"connecting"&&coord!=L"reconnecting"&&coord!=L"unavailable")return false;
        auto& id=next[L"match_id"];if(id!=L"-"&&(id.size()!=32||id.find_first_not_of(L"0123456789abcdef")!=std::wstring::npos))return false;
        if(next[L"used"]!=L"0"&&next[L"used"]!=L"1")return false;
    }
    out.swap(next);return true;
}
}
