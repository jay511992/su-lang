#pragma once

#include <sulang/controls/component_support.h>

// 系统基础组件也通过支持库源码进入宿主构建，IDE 不保存控件实现。
// @component listbox
// @name 列表框
// @description 用于显示和选择列表项目的列表框组件。
// @name_prefix 列表框
// @default_text ""
// @default_size 180 104
// @mfc_create plain
// @mfc_style WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | LBS_NOTIFY | WS_VSCROLL
class CSuListBox final : public sulang::controls::BasicControl<CListBox> {
public:
    // @name 内容
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default ""
    SULANG_MFC_PROPERTY(text);

    // @name 可见
    // @description 控制组件是否可见。
    // @type 逻辑型
    // @default true
    SULANG_MFC_PROPERTY(visible);

    // @name 启用
    // @description 控制组件是否允许交互。
    // @type 逻辑型
    // @default true
    SULANG_MFC_PROPERTY(enabled);

    // @name Tab 停留
    // @description 控制按 Tab 键时是否停留到此组件。
    // @type 逻辑型
    // @default true
    SULANG_MFC_PROPERTY(tab_stop);

    // @name 对齐方式
    // @description 设置组件内容的对齐方式。
    // @type 文本型
    // @default "left"
    SULANG_MFC_PROPERTY(alignment);

    // @name 项目
    // @description 设置组件显示的项目集合。
    // @type 文本型数组
    // @default []
    SULANG_MFC_PROPERTY(items);

    // @name 当前索引
    // @description 设置当前选中项目的索引。
    // @type 整数型
    // @default -1
    SULANG_MFC_PROPERTY(current_index);

    // @name 获取焦点
    // @description 使组件获得输入焦点。
    SULANG_MFC_METHOD(set_focus);

    // @name 显示
    // @description 显示组件。
    SULANG_MFC_METHOD(show);

    // @name 隐藏
    // @description 隐藏组件。
    SULANG_MFC_METHOD(hide);

    // @name 清空
    // @description 清空组件当前内容。
    SULANG_MFC_METHOD(clear);

    // @name 选择改变
    // @description 组件当前选择发生变化时触发。
    // @param_name index 索引
    // @param_type index 整数型
    // @param index
    // @param_name text 文本
    // @param_type text 文本型
    // @param text
    SULANG_MFC_EVENT(selection_changed, index, text);

    // @name 获得焦点
    // @description 组件获得输入焦点时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 获得焦点的组件名称
    SULANG_MFC_EVENT(focus_in, sender);

    // @name 失去焦点
    // @description 组件失去输入焦点时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 失去焦点的组件名称
    SULANG_MFC_EVENT(focus_out, sender);

    using Base = sulang::controls::BasicControl<CListBox>;
    int set_property_json(const char* name, const char* value_json) override;
    int call_method_json(const char* name, const char* arguments_json, char* result, size_t result_size) override;

protected:
    afx_msg void OnSelectionChanged();
    afx_msg void OnFocusIn();
    afx_msg void OnFocusOut();
    DECLARE_MESSAGE_MAP()
};
