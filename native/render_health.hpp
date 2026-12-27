#pragma once
#include <cstdint>
namespace sokurank {
// Wire representation: fixed 32-bit little-endian words, no pointers or names.
enum class RenderStage : std::uint32_t { cooperative=1, mode=2, overlay=3, original=4, capture=5, complete=6 };
enum class RenderMode : std::uint32_t { unknown=0, windowed=1, exclusive=2 };
inline constexpr bool drawable_mode(RenderMode mode){return mode==RenderMode::windowed||mode==RenderMode::exclusive;}
// Background rendering is safe on a live windowed swap chain, not on
// exclusive fullscreen after focus loss or a minimized/hidden window.
inline constexpr bool menu_drawable(RenderMode mode,bool visible,bool focused){
    return visible&&(mode==RenderMode::windowed||(mode==RenderMode::exclusive&&focused));
}
enum class RenderDevice : std::uint32_t { unknown=0, ready=1, lost=2, not_reset=3, unavailable=4 };
struct RenderRecord {
    std::uint32_t magic, sequence, pid, tick, frame, stage, mode, device, focused;
};
constexpr std::uint32_t render_magic=0x31485253;
static_assert(sizeof(RenderRecord)==36,"render health ABI");
}
