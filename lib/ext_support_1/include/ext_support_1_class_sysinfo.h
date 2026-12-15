#pragma once
#include "ext_support_1_types.h"

// @class 类_系统信息
// @class_source 支持库/扩展支持库1/类_系统信息.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1SysInfoHandle
// 类_系统信息：本头文件是易语言类模块「类_系统信息」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1SysInfoHandle = ExtSupport1Handle;

// @name 类_系统信息.创建
// @description 创建 类_系统信息 实例并返回其句柄；不再使用时用“类_系统信息.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1SysInfoHandle ExtSupport1SysInfoCreate();

// @name 类_系统信息.释放
// @description 释放由“类_系统信息.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoRelease(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.PAE是否启用
// @class 类_系统信息
// @method PAE是否启用
// @name 类_系统信息.PAE是否启用
// @description 类_系统信息 的“PAE是否启用”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM01(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.前台程序加速
// @class 类_系统信息
// @method 前台程序加速
// @name 类_系统信息.前台程序加速
// @description 类_系统信息 的“前台程序加速”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM02(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取安装日期
// @class 类_系统信息
// @method 取安装日期
// @name 类_系统信息.取安装日期
// @description 类_系统信息 的“取安装日期”方法。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
ExtSupport1DateTime ExtSupport1SysInfoM03(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取版本
// @class 类_系统信息
// @method 取版本
// @name 类_系统信息.取版本
// @description 类_系统信息 的“取版本”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM04(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取标题
// @class 类_系统信息
// @method 取标题
// @name 类_系统信息.取标题
// @description 类_系统信息 的“取标题”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM05(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取操作系统名称
// @class 类_系统信息
// @method 取操作系统名称
// @name 类_系统信息.取操作系统名称
// @description 类_系统信息 的“取操作系统名称”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM06(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取存储的分页大小
// @class 类_系统信息
// @method 取存储的分页大小
// @name 类_系统信息.取存储的分页大小
// @description 类_系统信息 的“取存储的分页大小”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM07(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取代码集
// @class 类_系统信息
// @method 取代码集
// @name 类_系统信息.取代码集
// @description 类_系统信息 的“取代码集”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM08(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取当前时区
// @class 类_系统信息
// @method 取当前时区
// @name 类_系统信息.取当前时区
// @description 类_系统信息 的“取当前时区”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM09(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取当前用户
// @class 类_系统信息
// @method 取当前用户
// @name 类_系统信息.取当前用户
// @description 类_系统信息 的“取当前用户”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM10(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取多国语言包
// @class 类_系统信息
// @method 取多国语言包
// @name 类_系统信息.取多国语言包
// @description 类_系统信息 的“取多国语言包”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
// @param_name p1 返回语言包
// @param_type p1 文本型数组
// @param_array p1 true
// @param_by_ref p1 true
// @param p1 变量储存返回值。
std::int32_t ExtSupport1SysInfoM11(ExtSupport1SysInfoHandle self, std::vector<std::string> & p1);

// 类模块方法: 类_系统信息.取服务包次版本号
// @class 类_系统信息
// @method 取服务包次版本号
// @name 类_系统信息.取服务包次版本号
// @description 类_系统信息 的“取服务包次版本号”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM12(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取服务包主版本号
// @class 类_系统信息
// @method 取服务包主版本号
// @name 类_系统信息.取服务包主版本号
// @description 类_系统信息 的“取服务包主版本号”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM13(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取附加版本号
// @class 类_系统信息
// @method 取附加版本号
// @name 类_系统信息.取附加版本号
// @description 类_系统信息 的“取附加版本号”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM14(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取附加产品ID
// @class 类_系统信息
// @method 取附加产品ID
// @name 类_系统信息.取附加产品ID
// @description 类_系统信息 的“取附加产品ID”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM15(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取国家
// @class 类_系统信息
// @method 取国家
// @name 类_系统信息.取国家
// @description 类_系统信息 的“取国家”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM16(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取国家代码
// @class 类_系统信息
// @method 取国家代码
// @name 类_系统信息.取国家代码
// @description 类_系统信息 的“取国家代码”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM17(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取货币符号
// @class 类_系统信息
// @method 取货币符号
// @name 类_系统信息.取货币符号
// @description 类_系统信息 的“取货币符号”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM18(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取加密位数
// @class 类_系统信息
// @method 取加密位数
// @name 类_系统信息.取加密位数
// @description 类_系统信息 的“取加密位数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM19(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取建立号码
// @class 类_系统信息
// @method 取建立号码
// @name 类_系统信息.取建立号码
// @description 类_系统信息 的“取建立号码”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM20(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取进程数
// @class 类_系统信息
// @method 取进程数
// @name 类_系统信息.取进程数
// @description 类_系统信息 的“取进程数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM21(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取可用虚拟内存
// @class 类_系统信息
// @method 取可用虚拟内存
// @name 类_系统信息.取可用虚拟内存
// @description 类_系统信息 的“取可用虚拟内存”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM22(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取可用页面文件
// @class 类_系统信息
// @method 取可用页面文件
// @name 类_系统信息.取可用页面文件
// @description 类_系统信息 的“取可用页面文件”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM23(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取描述
// @class 类_系统信息
// @method 取描述
// @name 类_系统信息.取描述
// @description 类_系统信息 的“取描述”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM24(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取内部版本类型
// @class 类_系统信息
// @method 取内部版本类型
// @name 类_系统信息.取内部版本类型
// @description 类_系统信息 的“取内部版本类型”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM25(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取其它类型描述
// @class 类_系统信息
// @method 取其它类型描述
// @name 类_系统信息.取其它类型描述
// @description 类_系统信息 的“取其它类型描述”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM26(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取嵌套掩码
// @class 类_系统信息
// @method 取嵌套掩码
// @name 类_系统信息.取嵌套掩码
// @description 类_系统信息 的“取嵌套掩码”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM27(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取日期格式
// @class 类_系统信息
// @method 取日期格式
// @name 类_系统信息.取日期格式
// @description 类_系统信息 的“取日期格式”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM28(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取剩余物理内存
// @class 类_系统信息
// @method 取剩余物理内存
// @name 类_系统信息.取剩余物理内存
// @description 类_系统信息 的“取剩余物理内存”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM29(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取时间格式
// @class 类_系统信息
// @method 取时间格式
// @name 类_系统信息.取时间格式
// @description 类_系统信息 的“取时间格式”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM30(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取时区
// @class 类_系统信息
// @method 取时区
// @name 类_系统信息.取时区
// @description 类_系统信息 的“取时区”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM31(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统SKU
// @class 类_系统信息
// @method 取系统SKU
// @name 类_系统信息.取系统SKU
// @description Server Core;39=Datacenter Edition without Hyper-V, Server Core;40=Standard Edition without Hyper-V, Server Core;41=Enterprise Edition without Hyper-V, Server Core;42=Hyper-V服务器。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM32(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统安装目录
// @class 类_系统信息
// @method 取系统安装目录
// @name 类_系统信息.取系统安装目录
// @description 类_系统信息 的“取系统安装目录”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM33(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统类型
// @class 类_系统信息
// @method 取系统类型
// @name 类_系统信息.取系统类型
// @description 类_系统信息 的“取系统类型”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM34(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统目录
// @class 类_系统信息
// @method 取系统目录
// @name 类_系统信息.取系统目录
// @description 类_系统信息 的“取系统目录”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM35(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统盘
// @class 类_系统信息
// @method 取系统盘
// @name 类_系统信息.取系统盘
// @description 类_系统信息 的“取系统盘”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM36(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统设备
// @class 类_系统信息
// @method 取系统设备
// @name 类_系统信息.取系统设备
// @description 类_系统信息 的“取系统设备”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM37(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统套件
// @class 类_系统信息
// @method 取系统套件
// @name 类_系统信息.取系统套件
// @description 类_系统信息 的“取系统套件”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM38(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统位数
// @class 类_系统信息
// @method 取系统位数
// @name 类_系统信息.取系统位数
// @description 类_系统信息 的“取系统位数”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM39(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取系统语言
// @class 类_系统信息
// @method 取系统语言
// @name 类_系统信息.取系统语言
// @description 类_系统信息 的“取系统语言”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM40(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取现行时间
// @class 类_系统信息
// @method 取现行时间
// @name 类_系统信息.取现行时间
// @description 类_系统信息 的“取现行时间”方法。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
ExtSupport1DateTime ExtSupport1SysInfoM41(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取序列号
// @class 类_系统信息
// @method 取序列号
// @name 类_系统信息.取序列号
// @description 类_系统信息 的“取序列号”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM42(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取引导设备
// @class 类_系统信息
// @method 取引导设备
// @name 类_系统信息.取引导设备
// @description 类_系统信息 的“取引导设备”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM43(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取用户会话数
// @class 类_系统信息
// @method 取用户会话数
// @name 类_系统信息.取用户会话数
// @description 类_系统信息 的“取用户会话数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM44(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取语言环境
// @class 类_系统信息
// @method 取语言环境
// @name 类_系统信息.取语言环境
// @description 类_系统信息 的“取语言环境”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM45(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取域名称
// @class 类_系统信息
// @method 取域名称
// @name 类_系统信息.取域名称
// @description 类_系统信息 的“取域名称”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM46(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取制造商
// @class 类_系统信息
// @method 取制造商
// @name 类_系统信息.取制造商
// @description 类_系统信息 的“取制造商”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM47(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取注册用户名
// @class 类_系统信息
// @method 取注册用户名
// @name 类_系统信息.取注册用户名
// @description 类_系统信息 的“取注册用户名”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM48(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取状态
// @class 类_系统信息
// @method 取状态
// @name 类_系统信息.取状态
// @description 类_系统信息 的“取状态”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM49(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取总交换空间
// @class 类_系统信息
// @method 取总交换空间
// @name 类_系统信息.取总交换空间
// @description 类_系统信息 的“取总交换空间”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM50(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取总物理内存
// @class 类_系统信息
// @method 取总物理内存
// @name 类_系统信息.取总物理内存
// @description 类_系统信息 的“取总物理内存”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM51(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取总虚拟内存
// @class 类_系统信息
// @method 取总虚拟内存
// @name 类_系统信息.取总虚拟内存
// @description 类_系统信息 的“取总虚拟内存”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM52(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取最大进程内存
// @class 类_系统信息
// @method 取最大进程内存
// @name 类_系统信息.取最大进程内存
// @description 类_系统信息 的“取最大进程内存”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int64_t ExtSupport1SysInfoM53(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取最大进程数
// @class 类_系统信息
// @method 取最大进程数
// @name 类_系统信息.取最大进程数
// @description 类_系统信息 的“取最大进程数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM54(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取最后服务包
// @class 类_系统信息
// @method 取最后服务包
// @name 类_系统信息.取最后服务包
// @description 类_系统信息 的“取最后服务包”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::string ExtSupport1SysInfoM55(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.取最后关机时间
// @class 类_系统信息
// @method 取最后关机时间
// @name 类_系统信息.取最后关机时间
// @description 类_系统信息 的“取最后关机时间”方法。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
ExtSupport1DateTime ExtSupport1SysInfoM56(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否便携式系统
// @class 类_系统信息
// @method 是否便携式系统
// @name 类_系统信息.是否便携式系统
// @description 类_系统信息 的“是否便携式系统”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM57(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否分布式系统
// @class 类_系统信息
// @method 是否分布式系统
// @name 类_系统信息.是否分布式系统
// @description 类_系统信息 的“是否分布式系统”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM58(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否为NT系统
// @class 类_系统信息
// @method 是否为NT系统
// @name 类_系统信息.是否为NT系统
// @description 类_系统信息 的“是否为NT系统”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM59(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否为服务器
// @class 类_系统信息
// @method 是否为服务器
// @name 类_系统信息.是否为服务器
// @description 类_系统信息 的“是否为服务器”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM60(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否为工作站
// @class 类_系统信息
// @method 是否为工作站
// @name 类_系统信息.是否为工作站
// @description 类_系统信息 的“是否为工作站”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM61(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否为域控制器
// @class 类_系统信息
// @method 是否为域控制器
// @name 类_系统信息.是否为域控制器
// @description 类_系统信息 的“是否为域控制器”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM62(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否支持调试
// @class 类_系统信息
// @method 是否支持调试
// @name 类_系统信息.是否支持调试
// @description 类_系统信息 的“是否支持调试”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM63(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.是否主系统
// @class 类_系统信息
// @method 是否主系统
// @name 类_系统信息.是否主系统
// @description 类_系统信息 的“是否主系统”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM64(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.数据执行保护_设备正常
// @class 类_系统信息
// @method 数据执行保护_设备正常
// @name 类_系统信息.数据执行保护_设备正常
// @description 类_系统信息 的“数据执行保护_设备正常”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM65(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.数据执行保护_是否有效
// @class 类_系统信息
// @method 数据执行保护_是否有效
// @name 类_系统信息.数据执行保护_是否有效
// @description 类_系统信息 的“数据执行保护_是否有效”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM66(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.数据执行保护_支持32位程序
// @class 类_系统信息
// @method 数据执行保护_支持32位程序
// @name 类_系统信息.数据执行保护_支持32位程序
// @description 类_系统信息 的“数据执行保护_支持32位程序”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
bool ExtSupport1SysInfoM67(ExtSupport1SysInfoHandle self);

// 类模块方法: 类_系统信息.数据执行保护_支持方式
// @class 类_系统信息
// @method 数据执行保护_支持方式
// @name 类_系统信息.数据执行保护_支持方式
// @description 类_系统信息 的“数据执行保护_支持方式”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统信息 实例句柄，由“类_系统信息.创建”返回
std::int32_t ExtSupport1SysInfoM68(ExtSupport1SysInfoHandle self);
