#pragma once
#include "component_interfaces.h"

// @component checkbox
// @name 复选框
// @description 系统原生复选框控件，对应 CreateWindowExW "BUTTON" 类 + BS_AUTOCHECKBOX。
// @name_prefix 复选框
// @default_text "选项"
// @default_size 100 22
// @preview QCheckBox "选项"
// @win32_factory checkbox
class SuWin32Checkbox : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 标题
    // @description 复选框旁边显示的文本。
    // @type 文本型
    // @default "选项"
    // @group 基本
    SU_WIN32_PROPERTY(text);

    // @name 选中
    // @description 复选框是否被选中。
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
