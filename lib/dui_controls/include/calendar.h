#pragma once

#include "component_interfaces.h"

// @component calendar
// @name 月历
// @name_prefix 月历
// @default_text ""
// @default_size 270 180
// @preview QCalendarWidget
// @dui_create xml
// @dui_control SuCalendar
class CSuCalendar final : public SuVisualComponent, public SuFocusMethod, public SuDateInterfaces {
public:
    // @name 首选择日
    // @type 日期时间型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(date);

    // @name 开始星期首日
    // @description 从星期一到星期日依次为 0 至 6。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(first_day_of_week);

    // @name 显示星期序号
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(show_week_numbers);

    // @name 不显示今天
    // @description 隐藏月历底部的今日日期。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(hide_today);

    // @name 不圈注今天
    // @description 隐藏今日日期格的圈注。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(hide_today_circle);

    // @name 今天
    // @description 指定当前日期，留空时使用系统日期。
    // @type 日期时间型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(today);

    // @name 滚动月数
    // @description 按下月份导航按钮时一次滚动的月数。
    // @type 整数型
    // @default 1
    // @group 基本
    SULANG_DUI_PROPERTY(month_step);

};
