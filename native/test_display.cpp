#include "display_model.hpp"
#include <cassert>
using namespace sokurank;
int main(){
    BorderlessRect r;
    assert(fit_borderless({0,0,1920,1080},r)&&r.x==240&&r.y==0&&r.width==1440&&r.height==1080);
    assert(fit_borderless({-1280,-200,0,824},r)&&r.x==-1280&&r.y==-168&&r.width==1280&&r.height==960);
    assert(fit_borderless({0,0,640,480},r)&&r.width==640&&r.height==480);
    assert(!fit_borderless({0,0,500,500},r));
    assert(display_decision(false,true,true,false)==DisplayDecision::Original);
    assert(display_decision(true,false,true,false)==DisplayDecision::WaitWindowed);
    assert(display_decision(true,true,false,false)==DisplayDecision::WaitWindow);
    assert(display_decision(true,true,true,false)==DisplayDecision::Apply);
    assert(display_decision(true,true,true,true)==DisplayDecision::Done);
}
