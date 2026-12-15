#pragma once
#include "ext_support_1_types.h"

// @class 类_托盘
// @class_source 支持库/扩展支持库1/类_托盘.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1TrayHandle
// 类_托盘：本头文件是易语言类模块「类_托盘」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1TrayHandle = ExtSupport1Handle;

// @name 类_托盘.创建实例
// @description 创建 类_托盘 实例并返回其句柄；不再使用时用“类_托盘.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1TrayHandle ExtSupport1TrayCreate();

// @name 类_托盘.释放
// @description 释放由“类_托盘.创建实例”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
bool ExtSupport1TrayRelease(ExtSupport1TrayHandle self);

// 类模块方法: 类_托盘.创建
// @class 类_托盘
// @method 创建
// @name 类_托盘.创建
// @description 类_托盘 的“创建”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 不能设为第三方窗口
// @param_name p2 图标数据
// @param_type p2 字节集
// @param_nullable p2 true
// @param p2 可为空，默认为自身图标。
// @param_name p3 提示信息
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 本参数指定当鼠标移动到图标上后显示的提示信息。如果省略本参数，默认为空文本。
bool ExtSupport1TrayM01(ExtSupport1TrayHandle self, std::int32_t p1, const std::vector<std::uint8_t> & p2 = {}, const std::string & p3 = "");

// 类模块方法: 类_托盘.挂接事件
// @class 类_托盘
// @method 挂接事件
// @name 类_托盘.挂接事件
// @description 类_托盘 的“挂接事件”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 执行事件
// @param_type p1 长整数型
// @param_nullable p1 true
// @param p1 当用户用鼠标单击或双击本“托盘图标”后调用的子程序，该子程序应该有一个参数，传递事件类型，请参考“托盘事件_”开头的常量；本支持库以整数地址/句柄传递（长整数型）
void ExtSupport1TrayM02(ExtSupport1TrayHandle self, std::intptr_t p1 = 0);

// 类模块方法: 类_托盘.禁用图标
// @class 类_托盘
// @method 禁用图标
// @name 类_托盘.禁用图标
// @description 类_托盘 的“禁用图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 参数“图标索引”
bool ExtSupport1TrayM03(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.启用图标
// @class 类_托盘
// @method 启用图标
// @name 类_托盘.启用图标
// @description 类_托盘 的“启用图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 参数“图标索引”
bool ExtSupport1TrayM04(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.气泡提示
// @class 类_托盘
// @method 气泡提示
// @name 类_托盘.气泡提示
// @description 类_托盘 的“气泡提示”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 提示标题
// @param_type p1 文本型
// @param p1 限定64字符以内，超出默认被截断
// @param_name p2 提示内容
// @param_type p2 文本型
// @param p2 限定256字符以内，超出默认被截断
// @param_name p3 提示图标
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 0.托盘图标_无图标,1.托盘图标_信息图标,2.托盘图标_警告图标,3.托盘图标_错误图标
// @param_name p4 显示时间
// @param_type p4 整数型
// @param_nullable p4 true
// @param p4 设置气泡提示的时间，单位：毫秒 可空 默认3秒
bool ExtSupport1TrayM05(ExtSupport1TrayHandle self, const std::string & p1, const std::string & p2, std::int32_t p3 = 0, std::int32_t p4 = 0);

// 类模块方法: 类_托盘.取图标ID
// @class 类_托盘
// @method 取图标ID
// @name 类_托盘.取图标ID
// @description 类_托盘 的“取图标ID”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 索引从0开始。0 为图标一，1 为图标二，如此类推。
std::int32_t ExtSupport1TrayM06(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.取图标标题
// @class 类_托盘
// @method 取图标标题
// @name 类_托盘.取图标标题
// @description 类_托盘 的“取图标标题”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 索引从0开始。0 为图标一，1 为图标二，如此类推。
std::string ExtSupport1TrayM07(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.取图标数
// @class 类_托盘
// @method 取图标数
// @name 类_托盘.取图标数
// @description 类_托盘 的“取图标数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 隐藏区域
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 为真即枚举Win7上箭头内图标，XP系统下无效
std::int32_t ExtSupport1TrayM08(ExtSupport1TrayHandle self, bool p1 = false);

// 类模块方法: 类_托盘.删除图标
// @class 类_托盘
// @method 删除图标
// @name 类_托盘.删除图标
// @description 类_托盘 的“删除图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 索引从0开始。0 为图标一，1 为图标二，如此类推。
bool ExtSupport1TrayM09(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.刷新托盘
// @class 类_托盘
// @method 刷新托盘
// @name 类_托盘.刷新托盘
// @description 类_托盘 的“刷新托盘”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 隐藏区域
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 针对Win7以上系统有托盘隐藏区域，为真则刷新隐藏区域
void ExtSupport1TrayM10(ExtSupport1TrayHandle self, bool p1 = false);

// 类模块方法: 类_托盘.显示图标
// @class 类_托盘
// @method 显示图标
// @name 类_托盘.显示图标
// @description 类_托盘 的“显示图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 索引从0开始。0 为图标一，1 为图标二，如此类推。
bool ExtSupport1TrayM11(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.销毁
// @class 类_托盘
// @method 销毁
// @name 类_托盘.销毁
// @description 类_托盘 的“销毁”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
bool ExtSupport1TrayM12(ExtSupport1TrayHandle self);

// 类模块方法: 类_托盘.隐藏图标
// @class 类_托盘
// @method 隐藏图标
// @name 类_托盘.隐藏图标
// @description 类_托盘 的“隐藏图标”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标索引
// @param_type p1 整数型
// @param p1 索引从0开始。0 为图标一，1 为图标二，如此类推。
bool ExtSupport1TrayM13(ExtSupport1TrayHandle self, std::int32_t p1);

// 类模块方法: 类_托盘.置提示信息
// @class 类_托盘
// @method 置提示信息
// @name 类_托盘.置提示信息
// @description 类_托盘 的“置提示信息”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 提示信息
// @param_type p1 文本型
// @param p1 限定128字符以内，超出默认被截断
bool ExtSupport1TrayM14(ExtSupport1TrayHandle self, const std::string & p1);

// 类模块方法: 类_托盘.置图标数据
// @class 类_托盘
// @method 置图标数据
// @name 类_托盘.置图标数据
// @description 类_托盘 的“置图标数据”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_托盘 实例句柄，由“类_托盘.创建实例”返回
// @param_name p1 图标数据
// @param_type p1 字节集
// @param p1 参数“图标数据”
bool ExtSupport1TrayM15(ExtSupport1TrayHandle self, const std::vector<std::uint8_t> & p1);
