#pragma once
#include "component_interfaces.h"

// @component tabs
// @name 选择夹
// @description 系统原生选择夹。
// @name_prefix 选择夹
// @default_size 256 156
// @preview QTabWidget
// @win32_factory tabs
class SuWin32Tabs : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 项目列表
    // @description 每行一个项目。
    // @type 文本型数组
    // @default ["第一页", "第二页"]
    // @group 基本
    SU_WIN32_PROPERTY(items);

    // @name 当前选中项
    // @description 从零开始的项目索引。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(current_index);

    // @name 被选择改变
    // @description 用户改变选中项时触发。
    // @group 事件
    SU_WIN32_EVENT(selection_changed);

    // @name 取子夹数目
    // @return_type 整数型
    // @group 方法
    SU_WIN32_METHOD(tab_count);

    // @name 取子夹名称
    // @return_type 文本型
    // @group 方法
    // @param_name arg1 子夹索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(tab_name, arg1);

    // @name 置子夹名称
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 子夹索引
    // @param_type arg1 整数型
    // @param_name arg2 欲置入的子夹名称
    // @param_type arg2 文本型
    SU_WIN32_METHOD(set_tab_name, arg1, arg2);

    // @name 将改变子夹
    // @return_type 逻辑型
    // @group 事件
    SU_WIN32_EVENT(tab_changing);

    // @name 被单击
    // @group 事件
    SU_WIN32_EVENT(tab_click);
};
