#pragma once
#include <cstdint>
#include <string>
namespace sokurank {
enum class RankedChoiceAction { none, continue_set, end_set };
struct RankedChoiceContext {
    std::wstring match,ticket,index;
    bool can_continue=false,can_end=false;
    bool valid() const {
        const auto id=[](const std::wstring& s){return s.size()==32&&s.find_first_not_of(L"0123456789abcdef")==std::wstring::npos;};
        return id(match)&&id(ticket)&&(index==L"1"||index==L"2")&&(can_continue||can_end);
    }
    bool operator==(const RankedChoiceContext& other) const {
        return match==other.match&&ticket==other.ticket&&index==other.index&&can_continue==other.can_continue&&can_end==other.can_end;
    }
};
class RankedChoiceInput {
    RankedChoiceContext prev_;
    bool neutral_=false;std::uint64_t last_=0;
public:
    void reset(){prev_={};neutral_=false;last_=0;}
    RankedChoiceAction sample(const RankedChoiceContext& ctx,bool displayed,bool modifiers,bool f6,bool f7,std::uint64_t now){
        if(!displayed||!ctx.valid()){reset();return RankedChoiceAction::none;}
        if(!(ctx==prev_)||!last_||now<last_||now-last_>250){
            prev_=ctx;neutral_=false;
        }
        last_=now;
        // Context changes and refocus require a visible, released frame first.
        // A key held before the prompt cannot authorize a choice.
        if(!f6&&!f7){neutral_=true;return RankedChoiceAction::none;}
        if(!neutral_){return RankedChoiceAction::none;}
        neutral_=false;
        if(!modifiers||f6==f7)return RankedChoiceAction::none;
        if(f6&&ctx.can_continue)return RankedChoiceAction::continue_set;
        if(f7&&ctx.can_end)return RankedChoiceAction::end_set;
        return RankedChoiceAction::none;
    }
};
inline std::string ranked_choice_command(RankedChoiceAction action,const RankedChoiceContext& ctx){
    if(!ctx.valid())return {};
    const char* verb=action==RankedChoiceAction::continue_set&&ctx.can_continue?"continue":
                     action==RankedChoiceAction::end_set&&ctx.can_end?"end":nullptr;
    if(!verb)return {};
    return std::string("ranked_choice_")+verb+"_"+static_cast<char>(ctx.index[0]);
}
}
