#pragma once
#include <array>
#include <cstddef>
#include <stdexcept>
// Platform-independent menu state; adapter to game rendering/input is not yet implemented.
namespace sokurank {
enum class MenuAction { Ranked, Free, Ranking, History, Config, Host, Connect, Spectate, Back };
constexpr std::array<MenuAction,9> menu_items{MenuAction::Ranked,MenuAction::Free,
    MenuAction::Ranking,MenuAction::History,MenuAction::Config,MenuAction::Host,
    MenuAction::Connect,MenuAction::Spectate,MenuAction::Back};
class MenuModel {
    std::size_t selected_=0;
public:
    std::size_t selected() const {return selected_;}
    void next(){ selected_=(selected_+1)%menu_items.size(); }
    void previous(){ selected_=(selected_+menu_items.size()-1)%menu_items.size(); }
    MenuAction confirm() const {return menu_items[selected_];}
    MenuAction cancel() const {return MenuAction::Back;}
};
struct NetplayPreferences {
    int delay=2, rollback=2, target=1;
    bool auto_delay=false, stats=false;
    bool valid() const {
        return delay>=0 && delay<=8 && rollback>=0 && rollback<=15 && target>=1 && target<=3;
    }
};
// No live game memory writes or connection logic from the model.
}
