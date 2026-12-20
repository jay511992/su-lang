#pragma once
#include "component_interfaces.h"

// @component timer
// @name 时钟
// @description 系统原生时钟。
// @name_prefix 时钟
// @default_size 80 26
// @preview QLabel
// @win32_factory timer
class SuWin32Timer {
public:
    // @name 时钟周期
    // @description 以毫秒计，设置为零停止。
    // @type 整数型
    // @default 1000
    // @group 基本
    SU_WIN32_PROPERTY(interval);

    // @name 周期事件
    // @description 时钟周期到达时触发。
    // @group 事件
    SU_WIN32_EVENT(tick);

    // @name 启动
    // @group 方法
    SU_WIN32_METHOD(start);

    // @name 停止
    // @group 方法
    SU_WIN32_METHOD(stop);
};
