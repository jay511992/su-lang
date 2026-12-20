#pragma once
#include "component_interfaces.h"

// @component spin
// @name 调节器
// @description 系统原生调节器。
// @name_prefix 调节器
// @default_size 28 44
// @preview QSpinBox
// @win32_factory spin
class SuWin32Spin : public SuWin32Base, public SuNativeTabFocus {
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

    // @name 调节钮被按下
    // @group 事件
    // @param_name arg1 按钮值
    // @param_type arg1 整数型
    SU_WIN32_EVENT(spin_pressed, arg1);
};
