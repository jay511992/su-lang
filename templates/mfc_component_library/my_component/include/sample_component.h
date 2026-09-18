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
    // @name 字体
    // @description 设置组件文字使用的字体名称。
    // @type 字体型
    // @default "Microsoft YaHei UI"
    // @group 字体
    SULANG_MFC_PROPERTY(font_family);

    // @name 字号
    // @description 设置组件文字的磅值大小，范围为 6 到 72。
    // @type 整数型
    // @default 9
    // @group 字体
    SULANG_MFC_PROPERTY(font_size);

    // @name 字体加粗
    // @description 控制组件文字是否使用粗体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_MFC_PROPERTY(font_bold);

    // @name 字体斜体
    // @description 控制组件文字是否使用斜体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_MFC_PROPERTY(font_italic);

    // @name 字体下划线
    // @description 控制组件文字是否显示下划线。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_MFC_PROPERTY(font_underline);

    // @name 强调色
    // @description 设置示例按钮使用的强调色。
    // @type 颜色型
    // @default "#0078d7"
    // @group 基本
    SULANG_MFC_PROPERTY(accent);

    // @name 设置强调色
    // @description 修改示例按钮使用的强调色。
    // @param_name value 颜色
    // @param_type value 文本型
    // @param value 新的强调色。
    // @group 方法
    SULANG_MFC_METHOD(set_accent, value);

    // @name 被激活
    // @description 用户激活示例按钮时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的控件 ID
    // @group 事件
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
    bool apply_font(const CString& family, int size, bool bold, bool italic, bool underline);

    CStringA accent_ = "#0078d7";
    CFont font_;
    CString font_family_ = L"Microsoft YaHei UI";
    int font_size_ = 9;
    bool font_bold_ = false;
    bool font_italic_ = false;
    bool font_underline_ = false;
};
