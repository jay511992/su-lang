#pragma once

#include "component_interfaces.h"

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component edit
// @name 编辑框
// @description 用于输入和编辑文本，支持单行与多行方式。
// @name_prefix 编辑框
// @default_text ""
// @default_size 160 28
// @dui_create xml
// @dui_control Edit
// @dui_event edit_spin_pressed editspinpressed integer
class CSuEdit final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuFontProperties, public SuEditInterfaces {
public:
    // @name 是否允许多行
    // @description 设置本组件是否允许输入多行文本，在窗口创建时应用。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(allow_multiline);

    // @name 对齐方式
    // @description 0 左对齐，1 居中，2 右对齐。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(alignment);

    // @name 调节器方式
    // @description 0 无，1 自动调节，2 手动调节。仅在单行方式下生效。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(spin_mode);

    // @name 调节器底限值
    // @description 自动调节的下限，最小为 -32767。
    // @type 整数型
    // @default -32767
    // @group 基本
    SULANG_DUI_PROPERTY(spin_minimum);

    // @name 调节器上限值
    // @description 自动调节的上限，最大为 32767。
    // @type 整数型
    // @default 32767
    // @group 基本
    SULANG_DUI_PROPERTY(spin_maximum);

    // @name 密码输入
    // @description 控制是否使用密码输入显示方式。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(password);

    // @name 密码遮盖字符
    // @description 密码输入时使用的显示字符。
    // @type 文本型
    // @default "*"
    // @group 基本
    SULANG_DUI_PROPERTY(password_char);

    // @name 调节钮被按下
    // @description 手动调节器的上箭头传入 1，下箭头传入 -1。
    // @group 事件
    // @param_name direction 按钮值
    // @param_type direction 整数型
    SULANG_DUI_EVENT(edit_spin_pressed, direction);

};
