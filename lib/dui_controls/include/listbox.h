#pragma once

#include <dui_component_sdk.h>

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component listbox
// @name 列表框
// @description 用于显示和选择列表项目的列表框组件。
// @name_prefix 列表框
// @default_text ""
// @default_size 180 104
// @dui_create xml
// @dui_control List
// @dui_event selection_changed itemselect selection
class CSuListBox final {
public:
    // @name 可见
    // @description 控制组件是否可见。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(visible);

    // @name 启用
    // @description 控制组件是否允许交互。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(enabled);

    // @name 字体
    // @description 设置组件文字使用的字体名称。
    // @type 字体型
    // @default "Microsoft YaHei UI"
    // @group 字体
    SULANG_DUI_PROPERTY(font_family);

    // @name 字号
    // @description 设置组件文字的磅值大小，范围为 6 到 72。
    // @type 整数型
    // @default 9
    // @group 字体
    SULANG_DUI_PROPERTY(font_size);

    // @name 字体加粗
    // @description 控制组件文字是否使用粗体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_bold);

    // @name 字体斜体
    // @description 控制组件文字是否使用斜体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_italic);

    // @name 字体下划线
    // @description 控制组件文字是否显示下划线。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_underline);

    // @name 文字颜色
    // @description 设置组件文字颜色。
    // @type 颜色型
    // @default "#202124"
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 颜色型
    // @default "#ffffff"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 项目
    // @description 设置组件显示的项目集合。
    // @type 文本型数组
    // @default []
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 当前索引
    // @description 设置当前选中项目的索引。
    // @type 整数型
    // @default -1
    // @group 基本
    SULANG_DUI_PROPERTY(current_index);

    // @name 获取焦点
    // @description 使组件获得输入焦点。
    // @group 方法
    SULANG_DUI_METHOD(set_focus);

    // @name 显示
    // @description 显示组件。
    // @group 方法
    SULANG_DUI_METHOD(show);

    // @name 隐藏
    // @description 隐藏组件。
    // @group 方法
    SULANG_DUI_METHOD(hide);

    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SULANG_DUI_METHOD(clear);

    // @name 选择改变
    // @description 组件当前选择发生变化时触发。
    // @param_name index 索引
    // @param_type index 整数型
    // @param index
    // @param_name text 文本
    // @param_type text 文本型
    // @param text
    // @group 事件
    SULANG_DUI_EVENT(selection_changed, index, text);

};
