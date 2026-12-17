#pragma once

#include "component_interfaces.h"

// @component common_dialog
// @name 通用对话框
// @name_prefix 通用对话框
// @default_text ""
// @default_size 94 26
// @preview SuCommonDialog
// @dui_create xml
// @dui_control SuCommonDialog
class CSuCommonDialog final : public SuComponent {
public:
    // @name 标题
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 类型
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(dialog_type);

    // @name 文件名
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(selected_path);

    // @name 初始目录
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(directory);

    // @name 过滤器
    // @type 文本型
    // @default "所有文件|*.*"
    // @group 基本
    SULANG_DUI_PROPERTY(filter);

    // @name 默认文件后缀
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(default_extension);

    // @name 初始过滤器
    // @description 0 为第一个过滤器。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(filter_index);

    // @name 创建时提示
    // @description 打开不存在的文件时提示创建。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(create_prompt);

    // @name 文件必须存在
    // @description 仅允许打开现有文件。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(file_must_exist);

    // @name 文件覆盖提示
    // @description 保存时覆盖现有文件前询问。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(overwrite_prompt);

    // @name 目录必须存在
    // @description 要求所选文件所在目录已存在。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(path_must_exist);

    // @name 不改变目录
    // @description 关闭对话框后恢复当前目录。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(no_change_dir);

    // @name 字体颜色
    // @type 整数型
    // @default 0
    // @group 字体
    SULANG_DUI_PROPERTY(font_color);

    // @name 加粗
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_bold);

    // @name 倾斜
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_italic);

    // @name 删除线
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_strike_out);

    // @name 下划线
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_underline);

    // @name 字体名称
    // @type 文本型
    // @default "宋体"
    // @group 字体
    SULANG_DUI_PROPERTY(font_name);

    // @name 字体大小
    // @type 整数型
    // @default 9
    // @group 字体
    SULANG_DUI_PROPERTY(font_point_size);

    // @name 打开
    // @return_type 逻辑型
    // @group 方法
    SULANG_DUI_METHOD(open);

};
