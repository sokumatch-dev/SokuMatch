#include "status_snapshot.hpp"
#include <cassert>
using namespace sokurank;
std::vector<unsigned char> encode(const std::wstring& s){
    std::vector<unsigned char> b{255,254};for(auto c:s){b.push_back(c&255);b.push_back((c>>8)&255);}return b;
}
int main(){
    std::wstring base=L"[Integration]\nstate=idle\nmode=none\nmatch_id=-\ncoordinator=ready\nupdated_at=1790000000\nused=0\n";
    StatusSnapshot d;
    assert(parse_status_snapshot(encode(base+L"opponent=\u901a\u4fe1\u7528\n"),L"Integration",d));
    assert(d[L"opponent"]==L"\u901a\u4fe1\u7528");
    assert(!parse_status_snapshot(encode(base+L"state=playing\n"),L"Integration",d));
    assert(d[L"state"]==L"idle");
    assert(!parse_status_snapshot(encode(L"[Integration]\nstate=idle\n"),L"Integration",d));
    assert(!parse_status_snapshot(encode(base.substr(0,base.size()-1)),L"Integration",d));
    assert(parse_status_snapshot(encode(L"[Dashboard]\nrank_count=2\n"),L"Dashboard",d));
    assert(d[L"rank_count"]==L"2");
}
