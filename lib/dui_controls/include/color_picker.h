#pragma once

#include "component_interfaces.h"

// @component color_picker
// @name 颜色选择器
// @name_prefix 颜色选择器
// @default_text "选择颜色"
// @default_size 116 28
// @preview SuColorPicker
// @dui_create xml
// @dui_control SuColorPicker
// @dui_event color_changed colorchanged none
class CSuColorPicker final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod {
public:
    // @name 标题
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 颜色
    // @type 整数型
    // @default 16750899
    // @group 基本
    SULANG_DUI_PROPERTY(color);

    // @name 允许透明
    // @description 启用后可按住 Shift 点击，或赋值为 #透明。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(allow_transparent);

    // @name 打开
    // @group 方法
    SULANG_DUI_METHOD(open);

    // @name 颜色被改变
    // @group 事件
    SULANG_DUI_EVENT(color_changed);

};
