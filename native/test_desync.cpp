#include "desync_model.hpp"
#include <cassert>
#include <string>
#include <iostream>
int main(){
    sokurank::DesyncDetector d;
    auto sample=[&](const std::string& id,bool battle,bool high,unsigned t){return std::string(d.sample(id,battle,high,t));};
    assert(sample("a",true,true,100)=="waiting_baseline");
    assert(sample("a",true,true,200)=="waiting_baseline");
    assert(sample("a",true,false,300)=="armed");
    assert(sample("a",true,true,400)=="armed");
    assert(sample("a",true,true,500)=="armed");
    assert(sample("a",true,false,600)=="armed");
    assert(sample("a",true,true,700)=="armed");
    assert(sample("a",true,true,800)=="armed");
    assert(sample("a",true,true,900)=="suspected");
    assert(sample("a",false,false,1000)=="suspected");
    assert(sample("b",true,true,1100)=="waiting_baseline");
    assert(sample("b",true,false,1200)=="armed");
    assert(sample("b",true,true,2000)=="waiting_baseline");
    assert(sample("b",false,false,2100)=="waiting_baseline");
    assert(sample("",true,true,2200)=="");
    std::cout<<"Desync detector assertions passed\n";
}
