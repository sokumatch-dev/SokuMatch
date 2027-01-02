#include "dashboard_view.hpp"
#include "ui_language.hpp"
#include <cassert>
#include <string>
using namespace sokurank;
int main(){
    assert(std::is_sorted(std::begin(ui_catalog),std::end(ui_catalog),[](const UiText& a,const UiText& b){return std::wstring_view(a.ja)<std::wstring_view(b.ja);}));
    Panel p;p.screen=Screen::Ranking;
    StatusSnapshot d;d[L"rank_count"]=L"30";
    assert(dash_count(d,p)==30&&dash_pages(d,p)==10);
    p.screen=Screen::History;d[L"hist_count"]=L"30";assert(dash_count(d,p)==24);
    ui_language=UiLanguage::English;
    assert(std::wstring(tr(L"ランクマッチは一時閉鎖中"))==L"Ranked matches temporarily closed");
    assert(std::wstring(tr(L"再戦の選択待ち"))==L"Waiting for rematch choice");
    ui_language=UiLanguage::Chinese;
    assert(std::wstring(tr(L"セット終了"))==L"系列赛结束");
    assert(std::wstring(tr(L"ゲーム側で再戦を選択"))==L"请在游戏中选择再战");
}
