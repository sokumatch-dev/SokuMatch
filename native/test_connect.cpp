#include "connect_model.hpp"
#include <cassert>
#include <iostream>
using namespace sokurank;
int main(){
    ConnectRequest r;
    auto valid=std::string("SRCONNECT1\n")+std::string(32,'a')+"\n"+std::string(32,'b')+"\nguest\n192.168.1.2\n10800\n1060\n";
    assert(parse_connect(valid,1000,r)&&r.role=="guest"&&r.port==10800);
    assert(!parse_connect(valid,999,r));assert(!parse_connect(valid,1061,r));assert(!parse_connect(valid+"extra\n",1000,r));
    assert(private_ip("127.0.0.1")&&private_ip("10.2.3.4")&&private_ip("172.31.0.1"));
    assert(!private_ip("8.8.8.8")&&!private_ip("172.32.0.1")&&!private_ip("127.0.0.1.")&&!private_ip("127.00.0.1"));
    DispatchGate g;std::string a(32,'a'),b(32,'b'),id;
    assert(g.claim(a));assert(!g.claim(b));assert(!g.release(b));assert(g.release(a));assert(!g.claim(a));
    DispatchGate h;assert(h.claim(a));assert(h.release(a));assert(h.claim(b));
    assert(parse_rearm("SRREARM1\n"+b+"\n1100\n",1000,id)&&id==b);
    assert(!parse_rearm("SRREARM1\n"+b+"\n1100\n",1101,id));
    assert(!parse_rearm("SRREARM1\n"+b+"\n1300\n",1000,id));
    std::cout<<"Connect parser assertions passed\n";
}
