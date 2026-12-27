#include "menu_model.hpp"
#include <cassert>
#include <iostream>
using namespace sokurank;
int main(){
    MenuModel m;
    assert(m.confirm()==MenuAction::Ranked);
    m.next();assert(m.confirm()==MenuAction::Free);
    m.previous();assert(m.confirm()==MenuAction::Ranked);
    m.previous();assert(m.confirm()==MenuAction::Back);
    m.next();assert(m.confirm()==MenuAction::Ranked);
    assert(m.cancel()==MenuAction::Back);
    NetplayPreferences s;assert(s.valid());
    s.rollback=15;assert(s.valid());s.rollback=16;assert(!s.valid());
    s.rollback=6;s.target=0;assert(!s.valid());s.target=3;s.delay=9;assert(!s.valid());
    std::cout<<"Native portable menu model assertions passed\n";
}
