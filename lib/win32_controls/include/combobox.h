#pragma once
#include "component_interfaces.h"

// @component combobox
// @name 组合框
// @description 系统原生组合框控件，对应 CreateWindowExW "COMBOBOX" 类。 支持下拉列表和下拉组合（可编辑）模式。
// @name_prefix 组合框
// @default_size 150 22
// @preview QComboBox
// @win32_factory combobox
class SuWin32ComboBox : public SuWin32Base, public SuNativeTabFocus, public SuNativeList {
public:
    // @name 项目列表
    // @description 每行一个文本项目。
    // @type 文本型数组
    // @default []
    // @group 基本
    SU_WIN32_PROPERTY(items);

    // @name 当前选中项
    // @description 当前选中项的索引（-1 表示无选中）。
    // @type 整数型
    // @default -1
    // @group 基本
    SU_WIN32_PROPERTY(current_index);

    // @name 当前文本
    // @description 当前选中项的文本内容（下拉组合模式下可编辑）。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(text);

    // @name 被选择改变
    // @description 用户改变选中项时触发。
    // @group 事件
    SU_WIN32_EVENT(selection_changed);

    // @name 编辑内容被改变
    // @group 事件
    SU_WIN32_EVENT(combo_edited);

    // @name 将弹出列表
    // @group 事件
    SU_WIN32_EVENT(dropdown);

    // @name 列表被关闭
    // @group 事件
    SU_WIN32_EVENT(closeup);
};
