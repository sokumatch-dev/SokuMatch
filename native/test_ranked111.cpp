#include "dashboard_view.hpp"
#include "ui_language.hpp"
#include "ranked_choice_input.hpp"
#include <cassert>
#include <string>
using namespace sokurank;
int main(){
    RankedChoiceInput input;
    RankedChoiceContext ctx{std::wstring(32,L'a'),std::wstring(32,L'b'),L"1",true,true};
    auto none=RankedChoiceAction::none,again=RankedChoiceAction::continue_set,end=RankedChoiceAction::end_set;
    assert(ctx.valid());
    assert(input.sample(ctx,true,true,true,false,100)==none); // held before showing
    assert(input.sample(ctx,true,true,false,false,110)==none);
    assert(input.sample(ctx,true,true,true,false,120)==again);
    assert(ranked_choice_command(again,ctx)=="ranked_choice_continue_1");
    assert(input.sample(ctx,true,true,true,false,130)==none);
    assert(input.sample(ctx,true,true,false,false,140)==none);
    assert(input.sample(ctx,true,false,false,true,150)==none); // unmodified
    assert(input.sample(ctx,true,true,false,true,160)==none); // adding modifier cannot trigger
    assert(input.sample(ctx,true,true,false,false,170)==none);
    assert(input.sample(ctx,true,true,true,true,180)==none); // conflicting keys
    assert(input.sample(ctx,true,true,false,false,190)==none);
    assert(input.sample(ctx,false,true,false,true,200)==none); // focus lost
    assert(input.sample(ctx,true,true,false,true,210)==none); // still held
    assert(input.sample(ctx,true,true,false,false,220)==none);
    assert(input.sample(ctx,true,true,false,true,230)==end);
    assert(ranked_choice_command(end,ctx)=="ranked_choice_end_1");
    assert(input.sample(ctx,true,true,false,false,240)==none);
    ctx.index=L"2";
    assert(input.sample(ctx,true,true,false,true,250)==none); // stale round
    assert(input.sample(ctx,true,true,false,false,260)==none);
    assert(input.sample(ctx,true,true,false,true,600)==none); // renderer gap
    assert(input.sample(ctx,true,true,false,false,610)==none);
    ctx.can_continue=false;
    assert(input.sample(ctx,true,true,false,false,620)==none);
    assert(input.sample(ctx,true,true,true,false,630)==none); // already agreed
    assert(input.sample(ctx,true,true,false,false,640)==none);
    assert(input.sample(ctx,true,true,false,true,650)==end);
    assert(ranked_choice_command(again,ctx).empty());
    ctx.ticket=L"-";
    assert(!ctx.valid()&&ranked_choice_command(end,ctx).empty());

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
