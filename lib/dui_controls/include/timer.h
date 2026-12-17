#pragma once

#include "component_interfaces.h"

// @component timer
// @name 时钟
// @name_prefix 时钟
// @default_text ""
// @default_size 80 26
// @preview SuTimer
// @dui_create xml
// @dui_control SuTimer
// @dui_event timer_tick timertick none
class CSuTimer final : public SuComponent {
public:
    // @name 时钟周期
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(interval);

    // @name 启动
    // @group 方法
    SULANG_DUI_METHOD(start);

    // @name 停止
    // @group 方法
    SULANG_DUI_METHOD(stop);

    // @name 周期事件
    // @group 事件
    SULANG_DUI_EVENT(timer_tick);

};
