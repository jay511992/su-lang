#pragma once
#include "component_interfaces.h"

// @component radiobutton
// @name 单选框
// @description 系统原生单选框控件，对应 CreateWindowExW "BUTTON" + BS_AUTORADIOBUTTON。 同一父容器中选中一个会自动取消其他单选框的选中（组容器）。
// @name_prefix 单选框
// @default_text "选项"
// @default_size 100 22
// @preview QRadioButton "选项"
// @win32_factory radiobutton
class SuWin32RadioButton : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 标题
    // @type 文本型
    // @default "选项"
    // @group 基本
    SU_WIN32_PROPERTY(text);
    // @name 选中
    // @type 逻辑型
    // @default false
    // @group 基本
    SU_WIN32_PROPERTY(checked);
    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SU_WIN32_EVENT(click);

    // @name 切换选中
    // @group 方法
    SU_WIN32_METHOD(toggle);
};
