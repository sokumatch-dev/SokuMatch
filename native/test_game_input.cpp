#include "game_input.hpp"
#include "match_view.hpp"
#include <cassert>
using namespace sokurank;
int main(){
    GameInput g{};NavEdges e;
    assert(g.neutral()&&g.plausible()&&e.feed(g.mask())==0);
    g.vertical=1;assert(e.feed(g.mask())==2);
    g.vertical=2;assert(e.feed(g.mask())==0);
    g={};assert(e.feed(g.mask())==0);
    g.a=1;assert(e.feed(g.mask())==4);
    e.reset();assert(e.feed(g.mask())==0);
    g={};e.feed(g.mask());g.b=1;assert(e.feed(g.mask())==8);
    g={};e.feed(g.mask());g.a=g.b=1;assert(!e.feed(g.mask()));
    g={};e.feed(g.mask());g.c=1;assert(e.feed(g.mask())==16);
    g.a=-1;assert(!g.plausible());
}
