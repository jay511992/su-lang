#pragma once

#include <string>

// @name 字体
// @description 界面组件使用的字体。角度以十分之一度计，大小以磅计。
// @param_name angle 角度
// @param_type angle 整数型
// @param_name bold 加粗
// @param_type bold 逻辑型
// @param_name italic 倾斜
// @param_type italic 逻辑型
// @param_name strike_out 删除线
// @param_type strike_out 逻辑型
// @param_name underline 下划线
// @param_type underline 逻辑型
// @param_name point_size 字体大小
// @param_type point_size 整数型
// @param_name family 字体名称
// @param_type family 文本型
struct SuDuiFont {
    int angle = 0;
    bool bold = false;
    bool italic = false;
    bool strike_out = false;
    bool underline = false;
    int point_size = 9;
    std::string family = "宋体";
};
