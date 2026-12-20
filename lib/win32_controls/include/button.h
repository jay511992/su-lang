#pragma once

#include "component_interfaces.h"

// @component button
// @name 按钮
// @description 系统原生按钮控件，对应 CreateWindowExW "BUTTON" 类。 支持标准按钮、默认按钮（BS_DEFPUSHBUTTON）和多行按钮文本。
// @name_prefix 按钮
// @default_text "按钮"
// @default_size 100 30
// @preview QPushButton "按钮"
// @win32_factory button
class SuWin32Button : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 标题
    // @description 按钮上显示的文本。设置后系统重绘按钮。
    // @type 文本型
    // @default "按钮"
    // @group 基本
    SU_WIN32_PROPERTY(text);

    // @name 按钮类型
    // @description 0=普通按钮，1=默认按钮（回车自动触发）。
    // @type 整数型
    // @default 0
    // @group 基本
    // @recreate 必须重建（样式变更需要重建控件）
    SU_WIN32_PROPERTY(button_type);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SU_WIN32_EVENT(click);

    // @name 被双击
    // @description 用户双击按钮时触发（BN_DOUBLECLICKED）。
    // @group 事件
    SU_WIN32_EVENT(double_click);

    // @name 单击
    // @description 以编程方式触发按钮单击。
    // @group 方法
    SU_WIN32_METHOD(click);
};
