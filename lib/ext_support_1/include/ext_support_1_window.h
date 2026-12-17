#pragma once
#include "ext_support_1_types.h"

// @name 窗口_取句柄
// @description 按父窗口、子窗口、类名和标题查找窗口；空条件表示不限制。
// @return_type 长整数型
// @param_name parent 父窗口句柄
// @param_type parent 长整数型
// @param parent 父窗口句柄，默认为 0
// @param_name child 子窗口句柄
// @param_type child 长整数型
// @param child 子窗口句柄，默认为 0
// @param_name class_name 窗口类名
// @param_type class_name 文本型
// @param class_name 窗口类名，默认为空
// @param_name title 窗口标题
// @param_type title 文本型
// @param title 窗口标题，默认为空
std::intptr_t ExtSupport1WindowFind(std::intptr_t parent = 0, std::intptr_t child = 0,
                               const std::string &class_name = "",
                               const std::string &title = "");

// @name 窗口_取标题
// @description 返回窗口标题；失败返回空文本。
// @return_type 文本型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::string ExtSupport1WindowTitle(std::intptr_t handle);

// @name 窗口_取类名
// @description 返回窗口类名；失败返回空文本。
// @return_type 文本型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::string ExtSupport1WindowClassName(std::intptr_t handle);

// @name 窗口_取父句柄
// @description 返回父窗口句柄；没有父窗口返回 0。
// @return_type 长整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::intptr_t ExtSupport1WindowParent(std::intptr_t handle);

// @name 窗口_句柄是否有效
// @description 判断窗口句柄是否仍然有效。
// @return_type 逻辑型
// @param_name handle 目标窗口句柄
// @param_type handle 长整数型
// @param handle 目标窗口句柄
bool ExtSupport1WindowValid(std::intptr_t handle);

// @name 窗口_取激活句柄
// @description 返回前台窗口句柄。
// @return_type 长整数型
std::intptr_t ExtSupport1WindowForeground();

// @name 窗口_关闭
// @description 向窗口发送关闭消息。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowClose(std::intptr_t handle);

// @name 窗口_激活
// @description 激活并置前窗口，成功返回原先活动窗口句柄。
// @return_type 长整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::intptr_t ExtSupport1WindowActivate(std::intptr_t handle);

// @name 窗口_句柄取进程ID
// @description 返回窗口所属进程 ID；失败返回 0。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::int32_t ExtSupport1WindowProcessId(std::intptr_t handle);

// @name 窗口_句柄取线程ID
// @description 返回创建窗口的线程 ID；失败返回 0。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::int32_t ExtSupport1WindowThreadId(std::intptr_t handle);

// @name 窗口_取控件内容
// @description 返回控件文本；失败返回空文本。
// @return_type 文本型
// @param_name handle 控件句柄
// @param_type handle 长整数型
// @param handle 控件句柄
std::string ExtSupport1WindowControlText(std::intptr_t handle);

// @name 窗口_取控件ID
// @description 返回控件 ID；顶级窗口返回 0。
// @return_type 整数型
// @param_name handle 子窗口句柄
// @param_type handle 长整数型
// @param handle 子窗口句柄
std::int32_t ExtSupport1WindowControlId(std::intptr_t handle);

// @name 窗口_取控件大小
// @description 返回控件宽高到输出变量。
// @return_type 逻辑型
// @param_name handle 控件句柄
// @param_type handle 长整数型
// @param handle 控件句柄
// @param_name width 窗口宽度
// @param_type width 整数型
// @param width 窗口宽度输出变量
// @param_name height 窗口高度
// @param_type height 整数型
// @param height 窗口高度输出变量
bool ExtSupport1WindowControlSize(std::intptr_t handle, std::int32_t &width,
                             std::int32_t &height);

// @name 窗口_取窗口属性
// @description 读取 GWL_* 指定的 32 位窗口属性；失败返回 0。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name type 窗口属性索引
// @param_type type 整数型
// @param type GWL 常量
std::int32_t ExtSupport1WindowLong(std::intptr_t handle, std::int32_t type);

// @name 窗口_取透明度
// @description 返回窗口透明度 0-255；失败返回 -1。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::int32_t ExtSupport1WindowTransparency(std::intptr_t handle);

// @name 窗口_取顶端窗口句柄
// @description 返回 Z 序最顶端的可见窗口句柄。
// @return_type 长整数型
std::intptr_t ExtSupport1WindowTop();

// @name 窗口_枚举子窗口
// @description 枚举指定父窗口的下一级子窗口，返回数量；可按类名过滤。
// @return_type 整数型
// @param_name parent 父窗口句柄
// @param_type parent 长整数型
// @param parent 父窗口句柄，默认为 0
// @param_name children 子窗口句柄数组
// @param_type children 长整数型数组
// @param children 子窗口句柄数组
// @param_name class_name 类名过滤
// @param_type class_name 文本型
// @param class_name 类名过滤，默认为空
std::int32_t ExtSupport1WindowEnumChildren(std::intptr_t parent,
                                      std::vector<std::int64_t> &children,
                                      const std::string &class_name = "");

// @name 窗口_置位置和大小
// @description 修改窗口的位置和大小；留空的位置保持不变。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name left 左边位置
// @param_type left 整数型
// @param left 左边位置，默认为不变
// @param_name top 顶边位置
// @param_type top 整数型
// @param top 顶边位置，默认为不变
// @param_name width 新宽度
// @param_type width 整数型
// @param width 新宽度，默认为不变
// @param_name height 新高度
// @param_type height 整数型
// @param height 新高度，默认为不变
bool ExtSupport1WindowSetPlacement(std::intptr_t handle, std::int32_t left = -2147483647,
                              std::int32_t top = -2147483647,
                              std::int32_t width = -2147483647,
                              std::int32_t height = -2147483647);

// @name 窗口_显示隐藏
// @description 显示或隐藏窗口。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name show 是否显示
// @param_type show 逻辑型
// @param show 真为显示，假为隐藏
bool ExtSupport1WindowShowHide(std::intptr_t handle, bool show);

// @name 窗口_最小化
// @description 最小化窗口，成功返回真。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowMinimize(std::intptr_t handle);

// @name 窗口_最大化
// @description 最大化窗口。
// @return_type
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name borderless 是否无边框
// @param_type borderless 逻辑型
// @param borderless 是否无边框，默认为假
void ExtSupport1WindowMaximize(std::intptr_t handle, bool borderless = false);

// @name 窗口_还原
// @description 恢复最小化窗口并激活。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowRestore(std::intptr_t handle);

// @name 窗口_置标题
// @description 设置窗口标题。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name title 新标题
// @param_type title 文本型
// @param title 新标题
bool ExtSupport1WindowSetTitle(std::intptr_t handle, const std::string &title);

// @name 窗口_置焦点
// @description 将键盘焦点设置到指定窗口。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowSetFocus(std::intptr_t handle);

// @name 窗口_置父
// @description 设置窗口的新父窗口，返回前一个父窗口句柄。
// @return_type 长整数型
// @param_name handle 子窗口句柄
// @param_type handle 长整数型
// @param handle 子窗口句柄
// @param_name parent 新父窗口句柄
// @param_type parent 长整数型
// @param parent 新父窗口句柄
std::intptr_t ExtSupport1WindowSetParent(std::intptr_t handle, std::intptr_t parent);

// @name 窗口_置透明度
// @description 设置窗口透明度、透明色或鼠标穿透。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name alpha 透明度
// @param_type alpha 字节型
// @param alpha 透明度 0-255，默认为 255
// @param_name color 透明色
// @param_type color 整数型
// @param color 透明色，默认为 -1 表示不指定
// @param_name mouse_through 是否鼠标穿透
// @param_type mouse_through 逻辑型
// @param mouse_through 是否鼠标穿透，默认为假
bool ExtSupport1WindowSetTransparency(std::intptr_t handle, std::uint8_t alpha = 255,
                                 std::int32_t color = -1, bool mouse_through = false);

// @name 窗口_是否可见
// @description 判断窗口是否可见。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowVisible(std::intptr_t handle);

// @name 窗口_是否最小化
// @description 判断窗口是否处于最小化状态。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowMinimized(std::intptr_t handle);

// @name 窗口_置顶
// @description 设置窗口在最顶端。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name activate 是否激活
// @param_type activate 逻辑型
// @param activate 是否激活，默认为真
bool ExtSupport1WindowSetTopmost(std::intptr_t handle, bool activate = true);

// @name 窗口_是否置顶
// @description 判断窗口是否置顶。
// @return_type 逻辑型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
bool ExtSupport1WindowIsTopmost(std::intptr_t handle);

// @name 窗口_取样式
// @description 返回窗口样式位。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::int32_t ExtSupport1WindowStyle(std::intptr_t handle);

// @name 窗口_取扩展样式
// @description 返回窗口扩展样式位。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
std::int32_t ExtSupport1WindowExStyle(std::intptr_t handle);

// @name 窗口_置窗口属性
// @description 设置 GWL_* 指定的 32 位窗口属性，返回原值。
// @return_type 整数型
// @param_name handle 窗口句柄
// @param_type handle 长整数型
// @param handle 窗口句柄
// @param_name type 窗口属性索引
// @param_type type 整数型
// @param type GWL 常量
// @param_name value 新值
// @param_type value 整数型
// @param value 新值
std::int32_t ExtSupport1WindowSetLong(std::intptr_t handle, std::int32_t type, std::int32_t value);

// @name 窗口_是否存在
// @description 根据窗口句柄或标题查询窗口，返回句柄；不存在返回 0。
// @return_type 长整数型
// @param_name handle_or_title 窗口句柄文本或标题
// @param_type handle_or_title 文本型
// @param handle_or_title 窗口句柄文本或标题
std::intptr_t ExtSupport1WindowExists(const std::string &handle_or_title);
