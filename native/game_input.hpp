#pragma once
#include <cstdint>
// Stock 1.10a network root reads the active KeymapManager pointer at
// 0x89A394, then input at +0x38 (verified at 0x448e39/0x448e47).
// Do not use the fixed keyboard manager at 0x89A248.
// Layout verified against SokuLib InputManager.hpp; see SOKULIB_LICENSE.txt.
namespace sokurank {
struct GameInput {
    std::int32_t horizontal,vertical,a,b,c,d,change_card,spellcard,pause,select;
    bool neutral()const{return !(horizontal||vertical||a||b||c||d||change_card||spellcard||pause||select);}
    bool menu_neutral()const{return !(horizontal||vertical||a||b||change_card);}
    bool plausible()const{
        constexpr int lim=1000000;
        return horizontal>=-lim&&horizontal<=lim&&vertical>=-lim&&vertical<=lim
            &&a>=0&&a<=lim&&b>=0&&b<=lim
            &&c>=0&&c<=lim&&d>=0&&d<=lim&&change_card>=0&&change_card<=lim
            &&spellcard>=0&&spellcard<=lim&&pause>=0&&pause<=lim&&select>=0&&select<=lim;
    }
    unsigned mask()const{
        return (horizontal<0||vertical<0?1u:0u)|(horizontal>0||vertical>0?2u:0u)|(a>0?4u:0u)|(b>0?8u:0u)
            |(c||d||change_card||spellcard||pause||select?16u:0u);
    }
};
static_assert(sizeof(GameInput)==40);
}
