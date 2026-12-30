#include "dashboard_view.hpp"
#include "ui_language.hpp"
#include <cassert>
#include <string>
using namespace sokurank;
int main(){
    Panel p;p.screen=Screen::Ranking;
    StatusSnapshot d;d[L"rank_count"]=L"30";
    assert(dash_count(d,p)==30&&dash_pages(d,p)==10);
    p.screen=Screen::History;d[L"hist_count"]=L"30";assert(dash_count(d,p)==24);
    ui_language=UiLanguage::English;
    assert(std::wstring(tr(L"ランクマッチは一時閉鎖中"))==L"Ranked matches temporarily closed");
    ui_language=UiLanguage::Chinese;
    assert(std::wstring(tr(L"セット終了"))==L"系列赛结束");
}
