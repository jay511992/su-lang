#pragma once

#include <sulang/controls/component_support.h>

// 系统基础组件也通过支持库源码进入宿主构建，IDE 不保存控件实现。
// @component edit
// @name 单行编辑框
// @description 用于输入单行文本的编辑框组件。
// @name_prefix 编辑框
// @default_text ""
// @default_size 160 28
// @mfc_create plain
// @mfc_style WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | ES_AUTOHSCROLL
class CSuEdit final : public sulang::controls::BasicControl<CEdit> {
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

    // @name 只读
    // @description 控制编辑内容是否只读。
    // @type 逻辑型
    // @default false
    SULANG_MFC_PROPERTY(read_only);

    // @name 密码输入
    // @description 控制是否使用密码输入显示方式。
    // @type 逻辑型
    // @default false
    SULANG_MFC_PROPERTY(password);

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

    // @name 全选
    // @description 选中编辑框中的全部文本。
    SULANG_MFC_METHOD(select_all);

    // @name 文本改变
    // @description 组件文本内容发生变化时触发。
    // @param_name text 文本
    // @param_type text 文本型
    // @param text
    SULANG_MFC_EVENT(text_changed, text);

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

    using Base = sulang::controls::BasicControl<CEdit>;
    int set_property_json(const char* name, const char* value_json) override;
    int call_method_json(const char* name, const char* arguments_json, char* result, size_t result_size) override;

protected:
    afx_msg void OnTextChanged();
    afx_msg void OnFocusIn();
    afx_msg void OnFocusOut();
    DECLARE_MESSAGE_MAP()
};
