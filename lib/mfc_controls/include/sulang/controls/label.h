#pragma once

#include <sulang/controls/component_support.h>

// 系统基础组件也通过支持库源码进入宿主构建，IDE 不保存控件实现。
// @component label
// @name 标签
// @description 用于显示静态文本的标签组件。
// @name_prefix 标签
// @default_text "标签"
// @default_size 88 24
// @mfc_create text
// @mfc_style WS_CHILD | WS_VISIBLE | SS_LEFT | SS_NOTIFY
class CSuLabel final : public sulang::controls::BasicControl<CStatic> {
public:
    // @name 标题
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default "标签"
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
    // @default false
    SULANG_MFC_PROPERTY(tab_stop);

    // @name 对齐方式
    // @description 设置组件内容的对齐方式。
    // @type 文本型
    // @default "left"
    SULANG_MFC_PROPERTY(alignment);

    // @name 获取焦点
    // @description 使组件获得输入焦点。
    SULANG_MFC_METHOD(set_focus);

    // @name 显示
    // @description 显示组件。
    SULANG_MFC_METHOD(show);

    // @name 隐藏
    // @description 隐藏组件。
    SULANG_MFC_METHOD(hide);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    SULANG_MFC_EVENT(click, sender);

    // @name 被双击
    // @description 用户双击组件时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    SULANG_MFC_EVENT(double_click, sender);

    using Base = sulang::controls::BasicControl<CStatic>;
    int set_property_json(const char* name, const char* value_json) override;

protected:
    afx_msg void OnClicked();
    afx_msg void OnDoubleClicked();
    DECLARE_MESSAGE_MAP()
};
