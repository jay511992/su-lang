#pragma once
#include "ext_support_1_types.h"

// @class 类_CPU信息
// @class_source 支持库/扩展支持库1/类_CPU信息.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1CpuInfoHandle
// 类_CPU信息：本头文件是易语言类模块「类_CPU信息」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1CpuInfoHandle = ExtSupport1Handle;

// @name 类_CPU信息.创建
// @description 创建 类_CPU信息 实例并返回其句柄；不再使用时用“类_CPU信息.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1CpuInfoHandle ExtSupport1CpuInfoCreate();

// @name 类_CPU信息.释放
// @description 释放由“类_CPU信息.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
bool ExtSupport1CpuInfoRelease(ExtSupport1CpuInfoHandle self);

// 类模块方法: 类_CPU信息.取处理器类型
// @class 类_CPU信息
// @method 取处理器类型
// @name 类_CPU信息.取处理器类型
// @description 类_CPU信息 的“取处理器类型”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM01(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取当前电压
// @class 类_CPU信息
// @method 取当前电压
// @name 类_CPU信息.取当前电压
// @description 类_CPU信息 的“取当前电压”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM02(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取当前时钟速度
// @class 类_CPU信息
// @method 取当前时钟速度
// @name 类_CPU信息.取当前时钟速度
// @description 类_CPU信息 的“取当前时钟速度”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 参数“CPU索引”
std::int32_t ExtSupport1CpuInfoM03(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取地址宽度
// @class 类_CPU信息
// @method 取地址宽度
// @name 类_CPU信息.取地址宽度
// @description 类_CPU信息 的“取地址宽度”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM04(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取二级缓存
// @class 类_CPU信息
// @method 取二级缓存
// @name 类_CPU信息.取二级缓存
// @description 类_CPU信息 的“取二级缓存”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM05(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取核心数
// @class 类_CPU信息
// @method 取核心数
// @name 类_CPU信息.取核心数
// @description 类_CPU信息 的“取核心数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM06(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取架构
// @class 类_CPU信息
// @method 取架构
// @name 类_CPU信息.取架构
// @description 类_CPU信息 的“取架构”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM07(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取描述
// @class 类_CPU信息
// @method 取描述
// @name 类_CPU信息.取描述
// @description 类_CPU信息 的“取描述”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::string ExtSupport1CpuInfoM08(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取名称
// @class 类_CPU信息
// @method 取名称
// @name 类_CPU信息.取名称
// @description 类_CPU信息 的“取名称”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::string ExtSupport1CpuInfoM09(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取三级缓存
// @class 类_CPU信息
// @method 取三级缓存
// @name 类_CPU信息.取三级缓存
// @description 类_CPU信息 的“取三级缓存”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM10(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取设备编号
// @class 类_CPU信息
// @method 取设备编号
// @name 类_CPU信息.取设备编号
// @description 类_CPU信息 的“取设备编号”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::string ExtSupport1CpuInfoM11(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取数据宽度
// @class 类_CPU信息
// @method 取数据宽度
// @name 类_CPU信息.取数据宽度
// @description 类_CPU信息 的“取数据宽度”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM12(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取线程数
// @class 类_CPU信息
// @method 取线程数
// @name 类_CPU信息.取线程数
// @description 类_CPU信息 的“取线程数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM13(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取型号
// @class 类_CPU信息
// @method 取型号
// @name 类_CPU信息.取型号
// @description 类_CPU信息 的“取型号”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::string ExtSupport1CpuInfoM14(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取修订号
// @class 类_CPU信息
// @method 取修订号
// @name 类_CPU信息.取修订号
// @description 类_CPU信息 的“取修订号”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM15(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取序列号
// @class 类_CPU信息
// @method 取序列号
// @name 类_CPU信息.取序列号
// @description 类_CPU信息 的“取序列号”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::string ExtSupport1CpuInfoM16(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取占用率
// @class 类_CPU信息
// @method 取占用率
// @name 类_CPU信息.取占用率
// @description 类_CPU信息 的“取占用率”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM17(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取制造商
// @class 类_CPU信息
// @method 取制造商
// @name 类_CPU信息.取制造商
// @description 类_CPU信息 的“取制造商”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::string ExtSupport1CpuInfoM18(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.取状态
// @class 类_CPU信息
// @method 取状态
// @name 类_CPU信息.取状态
// @description 类_CPU信息 的“取状态”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM19(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_CPU信息.最大时钟速度
// @class 类_CPU信息
// @method 最大时钟速度
// @name 类_CPU信息.最大时钟速度
// @description 类_CPU信息 的“最大时钟速度”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_CPU信息 实例句柄，由“类_CPU信息.创建”返回
// @param_name p1 CPU索引
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可为空，如有多个CPU默认取第1个。
std::int32_t ExtSupport1CpuInfoM20(ExtSupport1CpuInfoHandle self, std::int32_t p1 = 0);
