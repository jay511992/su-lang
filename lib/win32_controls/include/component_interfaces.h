#pragma once

// @file component_interfaces.h

#include <su_win32_sdk.h>

// @component_base win32_base
// @name Win32 组件基类
// @description 所有 Win32 原生控件的公共接口基类。 提供边框、可见性、启用状态、焦点、字体等通用属性。
class SuWin32Base {
public:
    // @name 左边
    // @description 组件的 X 坐标。
    // @type 整数型
    // @default 0
    // @group 布局
    SU_WIN32_PROPERTY(left);

    // @name 顶边
    // @description 组件的 Y 坐标。
    // @type 整数型
    // @default 0
    // @group 布局
    SU_WIN32_PROPERTY(top);

    // @name 宽度
    // @description 组件的宽度。
    // @type 整数型
    // @default 120
    // @group 布局
    SU_WIN32_PROPERTY(width);

    // @name 高度
    // @description 组件的高度。
    // @type 整数型
    // @default 32
    // @group 布局
    SU_WIN32_PROPERTY(height);

    // @name 禁止
    // @description 组件是否禁止。禁止后外观变灰且不响应交互。
    // @type 逻辑型
    // @default false
    // @group 行为
    SU_WIN32_PROPERTY(disabled);

    // @name 可见
    // @description 组件是否可见。
    // @type 逻辑型
    // @default true
    // @group 行为
    SU_WIN32_PROPERTY(visible);

    // @name 获得焦点
    // @description 组件是否拥有输入焦点。程序可设置此属性以移动焦点。
    // @type 逻辑型
    // @default false
    // @group 行为
    SU_WIN32_PROPERTY(focused);

    // @name 字体
    // @description 组件显示文本使用的字体。
    // @type 文本型
    // @default "Microsoft YaHei"
    // @group 字体
    SU_WIN32_PROPERTY(font_family);

    // @name 字号
    // @description 字体的点数（如 9、10、11、12）。
    // @type 整数型
    // @default 9
    // @group 字体
    SU_WIN32_PROPERTY(font_size);

    // @name 加粗
    // @description 字体是否加粗。
    // @type 逻辑型
    // @default false
    // @group 字体
    SU_WIN32_PROPERTY(font_bold);

    // @name 斜体
    // @description 字体是否为斜体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SU_WIN32_PROPERTY(font_italic);

    // @name 鼠标指针
    // @description 支持系统光标编号和自定义光标字节集。
    // @type 字节集
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(mouse_pointer);

    // @name 标记
    // @description 标记。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(tag);

    // @name 显示
    // @description 显示组件。
    // @group 方法
    SU_WIN32_METHOD(show);

    // @name 隐藏
    // @description 隐藏组件。
    // @group 方法
    SU_WIN32_METHOD(hide);

    // @name 获取焦点
    // @description 使组件获得输入焦点。
    // @group 方法
    SU_WIN32_METHOD(set_focus);

    // @name 刷新
    // @group 方法
    SU_WIN32_METHOD(refresh);

    // @name 鼠标左键被按下
    // @group 事件
    SU_WIN32_EVENT(mouse_left_down);

    // @name 鼠标左键被放开
    // @group 事件
    SU_WIN32_EVENT(mouse_left_up);

    // @name 鼠标右键被按下
    // @group 事件
    SU_WIN32_EVENT(mouse_right_down);

    // @name 鼠标右键被放开
    // @group 事件
    SU_WIN32_EVENT(mouse_right_up);

    // @name 鼠标位置被移动
    // @group 事件
    SU_WIN32_EVENT(mouse_move);

    // @name 获得焦点
    // @group 事件
    SU_WIN32_EVENT(focus_gained);

    // @name 失去焦点
    // @group 事件
    SU_WIN32_EVENT(focus_lost);

    // @name 按下某键
    // @group 事件
    SU_WIN32_EVENT(key_down);

    // @name 放开某键
    // @group 事件
    SU_WIN32_EVENT(key_up);
};

// @component_base tab_focus
class SuNativeTabFocus {
public:
    // @name 可停留焦点
    // @description 可停留焦点。
    // @type 逻辑型
    // @default true
    // @group 基本
    SU_WIN32_PROPERTY(tab_stop);

    // @name 停留顺序
    // @description 按升序导航，相同顺序沿用创建顺序。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(tab_order);
};

// @component_base list_methods
class SuNativeList {
public:
    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SU_WIN32_METHOD(clear);

    // @name 取项目数
    // @return_type 整数型
    // @group 方法
    SU_WIN32_METHOD(item_count);

    // @name 取项目数值
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(item_value, arg1);

    // @name 置项目数值
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    // @param_name arg2 欲置入的项目数值
    // @param_type arg2 整数型
    SU_WIN32_METHOD(set_item_value, arg1, arg2);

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
    // @param_name arg2 与欲加入项目相关的数值
    // @param_type arg2 整数型
    // @param_optional arg2 true
    SU_WIN32_METHOD(add_item, arg1, arg2);

    // @name 插入项目
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲插入的位置
    // @param_type arg1 整数型
    // @param_name arg2 欲插入项目的文本
    // @param_type arg2 文本型
    // @param_name arg3 与欲插入项目相关的数值
    // @param_type arg3 整数型
    // @param_optional arg3 true
    SU_WIN32_METHOD(insert_item, arg1, arg2, arg3);

    // @name 删除项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(delete_item, arg1);

    // @name 选择
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲选择的项目文本
    // @param_type arg1 文本型
    SU_WIN32_METHOD(select_item_text, arg1);

    // @name 取顶端可见项目
    // @description 返回下拉列表顶端可见项目的零基索引。
    // @return_type 整数型
    // @group 方法
    SU_WIN32_METHOD(top_index);

    // @name 置顶端可见项目
    // @description 滚动下拉列表到指定项目。
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SU_WIN32_METHOD(set_top_index, arg1);

    // @name 双击选择
    // @group 事件
    SU_WIN32_EVENT(list_item_double_click);
};

// @component_base edit_methods
class SuNativeEdit {
public:
    // @name 加入文本
    // @description 将传入的各段文本依次加入内容尾部。
    // @return_type 无返回值
    // @group 方法
    // @param_name arg1 欲加入文本
    // @param_type arg1 文本型
    // @repeat_last_parameter true
    SU_WIN32_METHOD(append_text, arg1);

    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SU_WIN32_METHOD(clear);

    // @name 全选
    // @description 选中编辑框中的全部文本。
    // @group 方法
    SU_WIN32_METHOD(select_all);

    // @name 起始选择位置
    // @type 整数型
    // @runtime_only true
    // @group 基本
    SU_WIN32_PROPERTY(selection_start);

    // @name 被选择字符数
    // @type 整数型
    // @runtime_only true
    // @group 基本
    SU_WIN32_PROPERTY(selection_length);

    // @name 被选择文本
    // @type 文本型
    // @runtime_only true
    // @group 基本
    SU_WIN32_PROPERTY(selected_text);
};
