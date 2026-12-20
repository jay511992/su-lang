#pragma once

#include "component_interfaces.h"

// @component label
// @name 标签
// @description 系统原生静态标签控件，对应 CreateWindowExW "STATIC" 类。 用于显示纯文本，不接收输入焦点。
// @name_prefix 标签
// @default_text "标签"
// @default_size 100 20
// @preview QLabel "标签"
// @win32_factory label
class SuWin32Label : public SuWin32Base {
public:
    // @name 标题
    // @description 标签显示的文本内容。
    // @type 文本型
    // @default "标签"
    // @group 基本
    SU_WIN32_PROPERTY(text);

    // @name 横向对齐
    // @description 0=左对齐，1=居中，2=右对齐。
    // @type 整数型
    // @default 0
    // @group 布局
    // @update 必须重建（样式变更）
    SU_WIN32_PROPERTY(alignment);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SU_WIN32_EVENT(click);

    // @name 反馈事件
    // @return_type 整数型
    // @group 事件
    // @param_name arg1 参数一
    // @param_type arg1 整数型
    // @param_name arg2 参数二
    // @param_type arg2 整数型
    SU_WIN32_EVENT(feedback, arg1, arg2);

    // @name 调用反馈事件
    // @description 默认同步发送，传入假时投递并返回零。
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 参数一
    // @param_type arg1 整数型
    // @param_optional arg1 true
    // @param_name arg2 参数二
    // @param_type arg2 整数型
    // @param_optional arg2 true
    // @param_name arg3 事件传递方式
    // @param_type arg3 逻辑型
    // @param_optional arg3 true
    SU_WIN32_METHOD(send_feedback, arg1, arg2, arg3);
};
