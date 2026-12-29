#include "status_snapshot.hpp"
#include <cassert>
using namespace sokurank;
std::vector<unsigned char> encode(const std::wstring& s){
    std::vector<unsigned char> b{255,254};for(auto c:s){b.push_back(c&255);b.push_back((c>>8)&255);}return b;
}
int main(){
    std::wstring base=L"[Integration]\nstate=idle\nmode=none\nmatch_id=-\ncoordinator=ready\nupdated_at=1790000000\nused=0\n";
    StatusSnapshot d;
    assert(queue_count_text(L"0",true)==L"0人");
    assert(queue_count_text(L"12",true)==L"12人");
    assert(queue_count_text(L"12",false)==L"取得不可");
    for(auto bad:{L"",L"-",L"12x",L"01",L"1000001",L"99999999"})assert(queue_count_text(bad,true)==L"取得不可");
    assert(parse_status_snapshot(encode(base+L"queue_ranked=0\nqueue_free=5\n"),L"Integration",d));
    assert(queue_count_text(d[L"queue_ranked"],true)==L"0人");
    assert(queue_count_text(d[L"queue_free"],true)==L"5人");
    assert(parse_status_snapshot(encode(base+L"opponent=\u901a\u4fe1\u7528\n"),L"Integration",d));
    assert(d[L"opponent"]==L"\u901a\u4fe1\u7528");
    assert(!parse_status_snapshot(encode(base+L"state=playing\n"),L"Integration",d));
    assert(d[L"state"]==L"idle");
    assert(!parse_status_snapshot(encode(L"[Integration]\nstate=idle\n"),L"Integration",d));
    assert(!parse_status_snapshot(encode(base.substr(0,base.size()-1)),L"Integration",d));
    assert(parse_status_snapshot(encode(L"[Dashboard]\nrank_count=2\n"),L"Dashboard",d));
    assert(d[L"rank_count"]==L"2");
}
