#pragma once

#include <sulang/mfc_component_sdk.h>

// @component sample_button
// @name 示例按钮
// @description 演示 MFC 组件支持库接口声明与运行时实现的按钮组件。
// @name_prefix 示例按钮
// @default_text "示例按钮"
// @default_size 120 36
// @preview QPushButton "示例按钮"
// @mfc_create text
// @mfc_style WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON
class SULANG_MFC_COMPONENT_API CSuSampleButton final
    : public sulang::mfc::ComponentControl<CButton> {
public:
    // @name 强调色
    // @description 设置示例按钮使用的强调色。
    // @type 文本型
    // @default "#0078d7"
    SULANG_MFC_PROPERTY(accent);

    // @name 设置强调色
    // @description 修改示例按钮使用的强调色。
    // @param_name value 颜色
    // @param_type value 文本型
    // @param value 新的强调色。
    SULANG_MFC_METHOD(set_accent, value);

    // @name 被激活
    // @description 用户激活示例按钮时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的控件 ID
    SULANG_MFC_EVENT(sample_activated, sender);

    int set_property_json(const char* name, const char* value_json) override;
    int call_method_json(
        const char* name,
        const char* arguments_json,
        char* result,
        size_t result_size
    ) override;

protected:
    afx_msg void OnLButtonUp(UINT flags, CPoint point);
    DECLARE_MESSAGE_MAP()

private:
    CStringA accent_ = "#0078d7";
};
