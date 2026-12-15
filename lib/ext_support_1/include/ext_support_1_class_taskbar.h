#pragma once
#include "ext_support_1_types.h"

// @class 类_任务栏
// @class_source 支持库/扩展支持库1/类_任务栏.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1TaskbarHandle
// 类_任务栏：本头文件是易语言类模块「类_任务栏」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1TaskbarHandle = ExtSupport1Handle;

// @name 类_任务栏.创建
// @description 创建 类_任务栏 实例并返回其句柄；不再使用时用“类_任务栏.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1TaskbarHandle ExtSupport1TaskbarCreate();

// @name 类_任务栏.释放
// @description 释放由“类_任务栏.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarRelease(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.并排显示窗口
// @class 类_任务栏
// @method 并排显示窗口
// @name 类_任务栏.并排显示窗口
// @description 类_任务栏 的“并排显示窗口”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM01(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.层叠窗口
// @class 类_任务栏
// @method 层叠窗口
// @name 类_任务栏.层叠窗口
// @description 类_任务栏 的“层叠窗口”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM02(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.撤销全部最小化
// @class 类_任务栏
// @method 撤销全部最小化
// @name 类_任务栏.撤销全部最小化
// @description 类_任务栏 的“撤销全部最小化”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM03(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.堆叠显示窗口
// @class 类_任务栏
// @method 堆叠显示窗口
// @name 类_任务栏.堆叠显示窗口
// @description 类_任务栏 的“堆叠显示窗口”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM04(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.激活图标
// @class 类_任务栏
// @method 激活图标
// @name 类_任务栏.激活图标
// @description 类_任务栏 的“激活图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 参数“窗口句柄”
bool ExtSupport1TaskbarM05(ExtSupport1TaskbarHandle self, std::int32_t p1);

// 类模块方法: 类_任务栏.监视全屏
// @class 类_任务栏
// @method 监视全屏
// @name 类_任务栏.监视全屏
// @description 类_任务栏 的“监视全屏”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 第三方窗口无效，易中用 取窗口句柄()
// @param_name p2 处理程序
// @param_type p2 长整数型
// @param p2 参数1；事件类型【整数型】输出值：1全屏；0退出全屏；本支持库以整数地址/句柄传递（长整数型）
void ExtSupport1TaskbarM06(ExtSupport1TaskbarHandle self, std::int32_t p1, std::intptr_t p2);

// 类模块方法: 类_任务栏.切换窗口
// @class 类_任务栏
// @method 切换窗口
// @name 类_任务栏.切换窗口
// @description 类_任务栏 的“切换窗口”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM07(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.取高度
// @class 类_任务栏
// @method 取高度
// @name 类_任务栏.取高度
// @description 类_任务栏 的“取高度”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
std::int32_t ExtSupport1TaskbarM08(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.取矩形
// @class 类_任务栏
// @method 取矩形
// @name 类_任务栏.取矩形
// @description 类_任务栏 的“取矩形”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 矩形
// @param_type p1 文本型数组
// @param_array p1 true
// @param_by_ref p1 true
// @param p1 变量储存返回值。
std::int32_t ExtSupport1TaskbarM09(ExtSupport1TaskbarHandle self, std::vector<std::string> &p1);

// 类模块方法: 类_任务栏.取句柄
// @class 类_任务栏
// @method 取句柄
// @name 类_任务栏.取句柄
// @description 类_任务栏 的“取句柄”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
std::int32_t ExtSupport1TaskbarM10(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.取位置
// @class 类_任务栏
// @method 取位置
// @name 类_任务栏.取位置
// @description 类_任务栏 的“取位置”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
std::int32_t ExtSupport1TaskbarM11(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.取消激活
// @class 类_任务栏
// @method 取消激活
// @name 类_任务栏.取消激活
// @description 类_任务栏 的“取消激活”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 参数“窗口句柄”
bool ExtSupport1TaskbarM12(ExtSupport1TaskbarHandle self, std::int32_t p1);

// 类模块方法: 类_任务栏.取消热键
// @class 类_任务栏
// @method 取消热键
// @name 类_任务栏.取消热键
// @description 类_任务栏 的“取消热键”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM13(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.全部最小化
// @class 类_任务栏
// @method 全部最小化
// @name 类_任务栏.全部最小化
// @description 类_任务栏 的“全部最小化”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM14(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.是否隐藏
// @class 类_任务栏
// @method 是否隐藏
// @name 类_任务栏.是否隐藏
// @description 类_任务栏 的“是否隐藏”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM15(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.属性
// @class 类_任务栏
// @method 属性
// @name 类_任务栏.属性
// @description 类_任务栏 的“属性”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM16(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.锁定
// @class 类_任务栏
// @method 锁定
// @name 类_任务栏.锁定
// @description 类_任务栏 的“锁定”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 开启
// @param_type p1 逻辑型
// @param p1 参数“开启”
bool ExtSupport1TaskbarM17(ExtSupport1TaskbarHandle self, bool p1);

// 类模块方法: 类_任务栏.显示
// @class 类_任务栏
// @method 显示
// @name 类_任务栏.显示
// @description 类_任务栏 的“显示”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM18(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.显示图标
// @class 类_任务栏
// @method 显示图标
// @name 类_任务栏.显示图标
// @description 类_任务栏 的“显示图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 参数“窗口句柄”
bool ExtSupport1TaskbarM19(ExtSupport1TaskbarHandle self, std::int32_t p1);

// 类模块方法: 类_任务栏.显示桌面
// @class 类_任务栏
// @method 显示桌面
// @name 类_任务栏.显示桌面
// @description 类_任务栏 的“显示桌面”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM20(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.隐藏
// @class 类_任务栏
// @method 隐藏
// @name 类_任务栏.隐藏
// @description 类_任务栏 的“隐藏”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
bool ExtSupport1TaskbarM21(ExtSupport1TaskbarHandle self);

// 类模块方法: 类_任务栏.隐藏图标
// @class 类_任务栏
// @method 隐藏图标
// @name 类_任务栏.隐藏图标
// @description 类_任务栏 的“隐藏图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 参数“窗口句柄”
bool ExtSupport1TaskbarM22(ExtSupport1TaskbarHandle self, std::int32_t p1);

// 类模块方法: 类_任务栏.注册热键
// @class 类_任务栏
// @method 注册热键
// @name 类_任务栏.注册热键
// @description 类_任务栏 的“注册热键”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 功能键
// @param_type p1 整数型
// @param p1 1=Alt键；2=Ctrl键；4=Shift键；8=Win键，组合则相加。
// @param_name p2 主热键
// @param_type p2 整数型
// @param p2 键代码，可以使用易语言中的键代码常量。
// @param_name p3 执行事件
// @param_type p3 长整数型
// @param p3 参数“执行事件”；本支持库以整数地址/句柄传递（长整数型）
void ExtSupport1TaskbarM23(ExtSupport1TaskbarHandle self, std::int32_t p1, std::int32_t p2, std::intptr_t p3);

// 类模块方法: 类_任务栏.自动隐藏
// @class 类_任务栏
// @method 自动隐藏
// @name 类_任务栏.自动隐藏
// @description 类_任务栏 的“自动隐藏”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_任务栏 实例句柄，由“类_任务栏.创建”返回
// @param_name p1 启用
// @param_type p1 逻辑型
// @param p1 参数“启用”
bool ExtSupport1TaskbarM24(ExtSupport1TaskbarHandle self, bool p1);
