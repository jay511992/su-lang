#pragma once
#include "component_interfaces.h"

// @component listbox
// @name 列表框
// @description 系统原生列表框控件，对应 CreateWindowExW "LISTBOX" 类。
// @name_prefix 列表框
// @default_size 150 100
// @preview QListWidget
// @win32_factory listbox
class SuWin32Listbox : public SuWin32Base, public SuNativeTabFocus, public SuNativeList {
public:
    // @name 项目列表
    // @description 每行一个文本项目。
    // @type 文本型数组
    // @default []
    // @group 基本
    SU_WIN32_PROPERTY(items);

    // @name 当前选中项
    // @description 当前选中项的索引（单选模式下）。
    // @type 整数型
    // @default -1
    // @group 基本
    SU_WIN32_PROPERTY(current_index);
    // @name 被选择改变
    // @description 用户改变选中项时触发。
    // @group 事件
    SU_WIN32_EVENT(selection_changed);

    // @name 允许选择多项
    // @description 多选模式下使用选择项目与取所有被选择项目。
    // @type 逻辑型
    // @default false
    // @group 基本
    SU_WIN32_PROPERTY(multi_select);

    // @name 取已选择项目数
    // @return_type 整数型
    // @group 方法
    SU_WIN32_METHOD(selected_count);

    // @name 取所有被选择项目
    // @return_type 整数型数组
    // @group 方法
    SU_WIN32_METHOD(selected_indices);

    // @name 是否被选择
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(is_item_selected, arg1);

    // @name 选择项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 欲选择或取消选择的项目索引
    // @param_type arg1 整数型
    // @param_name arg2 欲置入的项目选择状态
    // @param_type arg2 逻辑型
    // @param_optional arg2 true
    SU_WIN32_METHOD(set_item_selected, arg1, arg2);

    // @name 取焦点项目
    // @return_type 整数型
    // @group 方法
    SU_WIN32_METHOD(caret_index);

    // @name 置焦点项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(set_caret_index, arg1);
};
