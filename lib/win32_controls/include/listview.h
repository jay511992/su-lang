#pragma once
#include "component_interfaces.h"

// @component listview
// @name 列表视图
// @description 系统原生列表视图。
// @name_prefix 列表视图
// @default_size 180 148
// @preview QListWidget
// @win32_factory listview
class SuWin32Listview : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 项目列表
    // @description 每行一个项目。
    // @type 文本型数组
    // @default []
    // @group 基本
    SU_WIN32_PROPERTY(items);

    // @name 当前选中项
    // @description 从零开始的项目索引。
    // @type 整数型
    // @default -1
    // @group 基本
    SU_WIN32_PROPERTY(current_index);

    // @name 被选择改变
    // @description 用户改变选中项时触发。
    // @group 事件
    SU_WIN32_EVENT(selection_changed);

    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SU_WIN32_METHOD(clear);

    // @name 取项目数
    // @return_type 整数型
    // @group 方法
    SU_WIN32_METHOD(item_count);

    // @name 取项目文本
    // @return_type 文本型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(item_text, arg1);

    // @name 置项目文本
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    // @param_name arg2 欲置入的项目文本
    // @param_type arg2 文本型
    SU_WIN32_METHOD(set_item_text, arg1, arg2);

    // @name 加入项目
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲加入项目的文本
    // @param_type arg1 文本型
    SU_WIN32_METHOD(add_item, arg1);

    // @name 插入项目
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲插入的位置
    // @param_type arg1 整数型
    // @param_name arg2 欲插入项目的文本
    // @param_type arg2 文本型
    SU_WIN32_METHOD(insert_item, arg1, arg2);

    // @name 删除项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(delete_item, arg1);
};
