#include "panel_model.hpp"
#include <cassert>
#include <iostream>
using namespace sokurank;
int main(){
    Panel p;
    assert(p.hit(20,50)==Hit::Ranked);
    assert(p.hit(20,92)==Hit::Free);
    assert(p.hit(20,87)==Hit::None);
    assert(p.hit(20,220)==Hit::Config);
    p.activate(Hit::Ranked);assert(p.screen==Screen::Ranked);
    p.activate(Hit::Save);assert(!p.save_requested);
    p.activate(Hit::Back);assert(p.screen==Screen::Main);
    p.activate(p.hit(20,220));assert(p.screen==Screen::Config);
    assert(p.hit(210,60)==Hit::DelayDown);
    for(int i=0;i<20;i++)p.activate(Hit::DelayDown);
    assert(p.edit.delay==0);
    for(int i=0;i<20;i++)p.activate(Hit::RollbackUp);
    assert(p.edit.rollback==15);
    p.activate(Hit::Auto);p.activate(Hit::Stats);
    p.activate(Hit::Save);assert(p.save_requested);
    p.finish_save(false);assert(p.save_error&&p.saved.delay==2);
    p.activate(Hit::Save);p.finish_save(true);assert(p.saved_notice&&p.saved.delay==0&&p.saved.rollback==15);
    p.activate(Hit::DelayUp);p.activate(Hit::Back);p.activate(Hit::Config);
    assert(p.edit.delay==0);
    assert(p.hit(220,270)==Hit::OnlineSettings);p.activate(Hit::OnlineSettings);assert(p.screen==Screen::Online);
    assert(p.hit(20,185)==Hit::AuthRetry);
    p.activate(Hit::SystemSettings);assert(p.screen==Screen::System);
    assert(p.hit(20,90)==Hit::SwitchInvite);assert(p.hit(20,180)==Hit::SafeRestart);
    p.activate(Hit::Back);assert(p.screen==Screen::Online);p.activate(Hit::Back);assert(p.screen==Screen::Config);
    p.toggle();assert(!p.visible);p.leave();assert(p.visible);
    p.activate(p.hit(20,270));assert(p.screen==Screen::Characters);
    p.activate(p.hit(220,270));assert(p.page==1);p.activate(p.hit(20,270));assert(p.page==0);
    p.activate(Hit::Back);assert(p.screen==Screen::Main);
    p.activate(Hit::Ranked);assert(p.hit(220,270)==Hit::DemoExtra);
    std::cout<<"Panel model assertions passed\n";
}
