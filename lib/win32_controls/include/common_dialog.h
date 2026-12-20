#pragma once
#include "component_interfaces.h"

// @component common_dialog
// @name 通用对话框
// @description 系统原生通用对话框。
// @name_prefix 通用对话框
// @default_size 94 26
// @preview QLabel
// @win32_factory common_dialog
class SuWin32CommonDialog {
public:
    // @name 文件名
    // @description 文件名。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(file_name);

    // @name 打开
    // @description 显示文件选择框，确认后更新文件名。
    // @return_type 逻辑型
    // @group 方法
    SU_WIN32_METHOD(open);
    // @name 另存为
    // @description 显示文件选择框，确认后更新文件名。
    // @return_type 逻辑型
    // @group 方法
    SU_WIN32_METHOD(save);

    // @name 标题
    // @description 标题。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(title);

    // @name 过滤器
    // @description 如 文本文件|*.txt|所有文件|*.*
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(filter);

    // @name 初始目录
    // @description 初始目录。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(initial_directory);

    // @name 默认文件后缀
    // @description 默认文件后缀。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(default_extension);
};
