#include "ext_support_1_class_volume.h"

#include "ext_support_1_class_internal.h"

#include <mmsystem.h>
#include <algorithm>

#pragma comment(lib, "kernel32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "psapi.lib")
#pragma comment(lib, "iphlpapi.lib")
#pragma comment(lib, "wininet.lib")
#pragma comment(lib, "winmm.lib")
#pragma comment(lib, "rasapi32.lib")
#pragma comment(lib, "pdh.lib")
#pragma comment(lib, "powrprof.lib")
#pragma comment(lib, "version.lib")
#pragma comment(lib, "comctl32.lib")

namespace {

struct State {
    bool muted = false;
    std::uint32_t saved = 0;
};

std::uint32_t CurrentVolume() {
    DWORD value = 0;
    if (::waveOutGetVolume(reinterpret_cast<HWAVEOUT>(static_cast<std::uintptr_t>(-1)), &value) != MMSYSERR_NOERROR) {
        return 0;
    }
    return value;
}

bool ApplyVolume(std::uint32_t value) {
    return ::waveOutSetVolume(reinterpret_cast<HWAVEOUT>(static_cast<std::uintptr_t>(-1)),
                              static_cast<DWORD>(value)) == MMSYSERR_NOERROR;
}

std::uint16_t ChannelLevel(std::uint32_t value, bool right) {
    return static_cast<std::uint16_t>(right ? (value >> 16) : (value & 0xFFFFu));
}

std::uint32_t PercentVolume(std::uint32_t value) {
    const std::uint32_t left = ChannelLevel(value, false);
    const std::uint32_t right = ChannelLevel(value, true);
    return static_cast<std::uint32_t>(((left + right) / 2) * 100 / 0xFFFFu);
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1VolumeHandle ExtSupport1VolumeCreate() {
    return Table().Create();
}

bool ExtSupport1VolumeRelease(ExtSupport1VolumeHandle self) {
    return Table().Release(self);
}

// @class 类_系统音量
// @method 获取音量
std::int32_t ExtSupport1VolumeM01(ExtSupport1VolumeHandle self) {
    (void)self;
    return static_cast<std::int32_t>(PercentVolume(CurrentVolume()));
}

// @class 类_系统音量
// @method 静音
std::int32_t ExtSupport1VolumeM02(ExtSupport1VolumeHandle self, bool p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return 0;
    }
    if (p1) {
        if (!state->muted) {
            state->saved = CurrentVolume();
            state->muted = true;
            ApplyVolume(0);
        }
        return 0;
    }
    if (state->muted) {
        ApplyVolume(state->saved);
        state->muted = false;
    }
    return static_cast<std::int32_t>(PercentVolume(CurrentVolume()));
}

// @class 类_系统音量
// @method 设置音量
std::int32_t ExtSupport1VolumeM03(ExtSupport1VolumeHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return 0;
    }
    const std::uint32_t level = static_cast<std::uint32_t>(
        std::max(0, std::min(100, static_cast<int>(p1)))) * 0xFFFFu / 100;
    const std::uint32_t current = CurrentVolume();
    std::uint32_t value = 0;
    if (p2 == 1) {
        value = (current & 0xFFFF0000u) | level;
    } else if (p2 == 2) {
        value = (level << 16) | (current & 0x0000FFFFu);
    } else {
        value = (level << 16) | level;
    }
    if (!ApplyVolume(value)) {
        return 0;
    }
    state->muted = (value == 0);
    if (!state->muted) {
        state->saved = value;
    }
    return static_cast<std::int32_t>(PercentVolume(value));
}

// @class 类_系统音量
// @method 是否静音
bool ExtSupport1VolumeM04(ExtSupport1VolumeHandle self) {
    (void)self;
    auto state = Table().Get(self);
    return state ? state->muted : (CurrentVolume() == 0);
}
