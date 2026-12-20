#pragma once
#include "component_interfaces.h"

// @component hscrollbar
// @name 横向滚动条
// @description 系统原生横向滚动条。
// @name_prefix 横向滚动条
// @default_size 168 20
// @preview QScrollBar
// @win32_factory hscrollbar
class SuWin32Hscrollbar : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 最小值
    // @description 最小值。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(minimum);

    // @name 最大值
    // @description 最大值。
    // @type 整数型
    // @default 100
    // @group 基本
    SU_WIN32_PROPERTY(maximum);

    // @name 位置
    // @description 位置。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(value);

    // @name 位置改变
    // @description 用户改变位置时触发。
    // @group 事件
    SU_WIN32_EVENT(value_changed);
};
