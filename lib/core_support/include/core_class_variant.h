#pragma once
#include "types.h"
#include <any>
#include <chrono>
#include <string>
#include <vector>

// @class 变体型
// @class_source 支持库/核心支持库/类模块/变形体.txt（易语言类模块）
// @class_handle CoreVariantHandle
// 变体型：本头文件是易语言类模块「变体型」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using CoreVariantHandle = std::intptr_t;

// @name 变体型.创建
// @description 创建 变体型 实例并返回其句柄；不再使用时用"变体型.释放"回收。
// @return_type 长整数型
// @return_name 对象
CoreVariantHandle CoreVariantCreate();

// @name 变体型.释放
// @description 释放由"变体型.创建"返回的实例句柄。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
bool CoreVariantRelease(CoreVariantHandle self);

// 类模块方法: 变体型.清除
// @class 变体型
// @method 清除
// @name 变体型.清除
// @description 将本对象的内容释放并清空。
// @return_type 无返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
void CoreVariantClear(CoreVariantHandle self);

// 类模块方法: 变体型.取类型
// @class 变体型
// @method 取类型
// @name 变体型.取类型
// @description 取回当前变体型对象的数据类型。
// @return_type 变体类型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
std::int32_t CoreVariantGetType(CoreVariantHandle self);

// 类模块方法: 变体型.取数组成员数
// @class 变体型
// @method 取数组成员数
// @name 变体型.取数组成员数
// @description 如果本对象中存放的是数组数据，执行本方法将返回其成员数目，如果不是数组数据，执行本方法将返回 -1。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
std::int32_t CoreVariantGetElementCount(CoreVariantHandle self);

// 类模块方法: 变体型.取文本
// @class 变体型
// @method 取文本
// @name 变体型.取文本
// @description 返回本对象中或本对象数组成员中的文本数据。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
std::string CoreVariantGetText(CoreVariantHandle self, std::int32_t index = 0);

// 类模块方法: 变体型.取数值
// @class 变体型
// @method 取数值
// @name 变体型.取数值
// @description 返回本对象中或本对象数组成员中的数值数据。
// @return_type 双精度小数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
double CoreVariantGetNum(CoreVariantHandle self, std::int32_t index = 0);

// 类模块方法: 变体型.取逻辑值
// @class 变体型
// @method 取逻辑值
// @name 变体型.取逻辑值
// @description 返回本对象中或本对象数组成员中的逻辑值数据。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
bool CoreVariantGetBool(CoreVariantHandle self, std::int32_t index = 0);

// 类模块方法: 变体型.取日期
// @class 变体型
// @method 取日期
// @name 变体型.取日期
// @description 返回本对象中或本对象数组成员中的日期时间值数据。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
sulang::core::DateTime CoreVariantGetDateTime(CoreVariantHandle self, std::int32_t index = 0);

// 类模块方法: 变体型.取对象
// @class 变体型
// @method 取对象
// @name 变体型.取对象
// @description 返回本对象中或本对象数组成员中的对象型数据。
// @return_type 对象型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
CoreVariantHandle CoreVariantGetObject(CoreVariantHandle self, std::int32_t index = 0);

// 类模块方法: 变体型.取变体型
// @class 变体型
// @method 取变体型
// @name 变体型.取变体型
// @description 返回本对象中或本对象数组成员中的变体型数据类型数据。
// @return_type 变体型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
CoreVariantHandle CoreVariantGetVariant(CoreVariantHandle self, std::int32_t index = 0);

// 类模块方法: 变体型.赋值
// @class 变体型
// @method 赋值
// @name 变体型.赋值
// @description 设置本对象的内容，成功返回真，失败返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name value 欲写入数据
// @param_type value 通用型
// @param value 可以被省略。提供参数数据时可以同时提供数组或非数组数据。如果本参数被省略，则将对象清空。
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
bool CoreVariantSet(CoreVariantHandle self, const std::any &value, std::int32_t index = 0);

// 类模块方法: 变体型.创建数组
// @class 变体型
// @method 创建数组
// @name 变体型.创建数组
// @description 创建指定类型和指定成员数的空白数组，对象中的原有内容将被清空，成功返回真，失败返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name member_type 成员类型
// @param_type member_type 整数型
// @param member_type 指定所创建数组成员的数据类型，为以下数值之一： 1: 字节型； 2: 短整数型； 3: 整数型； 4: 小数型； 5: 双精度小数型； 6: 文本型； 7: 逻辑型； 8: 日期型； 9: 对象型； 10: 变体型。
// @param_name count 成员数目
// @param_type count 整数型
// @param count 指定所创建数组成员的数目。
bool CoreVariantCreateArray(CoreVariantHandle self, std::int32_t member_type, std::int32_t count);

// 类模块方法: 变体型.置类型
// @class 变体型
// @method 置类型
// @name 变体型.置类型
// @description 清除当前变体型对象中的原有内容，并改变它的数据类型，成功返回真，失败返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name type 欲设置的类型
// @param_type type 变体类型
// @param type 参数值提供欲设置的变体类型。
bool CoreVariantSetType(CoreVariantHandle self, std::int32_t type);

// 类模块方法: 变体型.取字节集
// @class 变体型
// @method 取字节集
// @name 变体型.取字节集
// @description 返回本对象中或本对象数组成员中的字节集数据。
// @return_type 字节集
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 变体型 实例句柄，由"变体型.创建"返回
// @param_name index 成员索引
// @param_type index 整数型
// @param index 可以被省略。如果当前对象内为数组型数据，且欲对数组内的某个成员进行操作，则可以在此参数中指定其引用索引值，该索引值从 1 开始。
sulang::core::ByteArray CoreVariantGetBin(CoreVariantHandle self, std::int32_t index = 0);
