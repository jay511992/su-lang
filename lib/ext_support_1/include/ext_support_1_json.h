#pragma once
#include "ext_support_1_types.h"

// @class 类_json
// @class_source 支持库/扩展支持库1/类_json.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1JsonHandle
// 类_json 实例以不透明整数句柄承载，稳定且不向用户代码暴露指针。
using ExtSupport1JsonHandle = ExtSupport1Handle;

// 可空“错误原因”引用参数省略时使用的静态接收变量，由 json.cpp 定义。
extern std::string ExtSupport1JsonErrorSink;

// @name 类_json.创建
// @description 创建一个新的空 JSON 对象实例并返回其句柄；不再使用时用“类_json.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1JsonHandle ExtSupport1JsonCreate();

// @name 类_json.释放
// @description 释放由“类_json.创建”或取子对象返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
bool ExtSupport1JsonRelease(ExtSupport1JsonHandle self);

// @method 成员数
// @description 取属性名指向的 JSON 数组的成员数量；属性名留空时取当前对象。
// @remark 属性名指向的 JSON 类型必须为数组，否则返回 -1。
// @return_type 整数型
// @return_name 成员数量
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.成员数
// @description 取属性名指向的 JSON 数组的成员数量；属性名留空时取当前对象。
// @remark 属性名指向的 JSON 类型必须为数组，否则返回 -1。
// @return_type 整数型
// @return_name 成员数量
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
std::int32_t ExtSupport1JsonMemberCount(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 加成员
// @description 向属性名指向的数组加入一个成员；开头添加为真时插到数组首位，默认追加到末尾。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.加成员
// @description 向属性名指向的数组加入一个成员；开头添加为真时插到数组首位，默认追加到末尾。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name value 值
// @param_type value 文本型
// @param_nullable value true
// @param value 要写入的文本值
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name as_object 为对象
// @param_type as_object 逻辑型
// @param_nullable as_object true
// @param as_object 为真时把值解析为 JSON 对象或数组，否则按文本处理
// @param_name at_beginning 开头添加
// @param_type at_beginning 逻辑型
// @param_nullable at_beginning true
// @param at_beginning 为真时插到数组首位，留空默认为末尾添加
bool ExtSupport1JsonAddMember(ExtSupport1JsonHandle self, const std::string &value = "", const std::string &property = "", bool as_object = false, bool at_beginning = false);

// @method 解析
// @description 把标准 JSON 文本解析到当前对象；为对象为真时要求根节点为对象。失败时把原因写入错误原因。
// @remark 返回假时请检查 JSON 文本是否为标准格式；错误原因以文本形式返回具体位置与描述。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.解析
// @description 把标准 JSON 文本解析到当前对象；为对象为真时要求根节点为对象。失败时把原因写入错误原因。
// @remark 返回假时请检查 JSON 文本是否为标准格式；错误原因以文本形式返回具体位置与描述。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name text JSON文本
// @param_type text 文本型
// @param text 必须是标准 JSON 格式；含需保留的转义字符请在传入前自行处理
// @param_name as_object 为对象
// @param_type as_object 逻辑型
// @param_nullable as_object true
// @param as_object 为真时要求根节点解析为 JSON 对象
// @param_name error_reason 错误原因
// @param_type error_reason 文本型
// @param_nullable error_reason true
// @param error_reason 解析失败时写入的原因文本，可空
bool ExtSupport1JsonParse(ExtSupport1JsonHandle self, const std::string &text, bool as_object = false, std::string &error_reason = ExtSupport1JsonErrorSink);

// @method 清除
// @description 清空当前对象的内容，恢复为未定义节点。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.清除
// @description 清空当前对象的内容，恢复为未定义节点。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
bool ExtSupport1JsonClear(ExtSupport1JsonHandle self);

// @method 取成员
// @description 取属性名指向的数组中指定索引的成员，返回新的类_json 实例句柄；失败返回 0。
// @remark 返回的句柄与原对象共享同一节点，修改它会反映到原对象；不再使用时需释放。
// @return_type 长整数型
// @return_name 成员对象
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取成员
// @description 取属性名指向的数组中指定索引的成员，返回新的类_json 实例句柄；失败返回 0。
// @remark 返回的句柄与原对象共享同一节点，修改它会反映到原对象；不再使用时需释放。
// @return_type 长整数型
// @return_name 成员对象
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name index 成员索引
// @param_type index 整数型
// @param_nullable index true
// @param index 成员索引，从 0 开始
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
ExtSupport1JsonHandle ExtSupport1JsonGetMember(ExtSupport1JsonHandle self, std::int32_t index = 0, const std::string &property = "");

// @method 取成员文本
// @description 取属性名指向的数组中指定索引成员的文本；为对象为真时返回成员的 JSON 文本。
// @return_type 文本型
// @return_name 成员文本
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取成员文本
// @description 取属性名指向的数组中指定索引成员的文本；为对象为真时返回成员的 JSON 文本。
// @return_type 文本型
// @return_name 成员文本
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name index 成员索引
// @param_type index 整数型
// @param_nullable index true
// @param index 成员索引，从 0 开始
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name as_object 为对象
// @param_type as_object 逻辑型
// @param_nullable as_object true
// @param as_object 为真时把值解析为 JSON 对象或数组，否则按文本处理
std::string ExtSupport1JsonGetMemberText(ExtSupport1JsonHandle self, std::int32_t index = 0, const std::string &property = "", bool as_object = false);

// @method 取回对象
// @description 取回当前实例底层的 JSON 对象句柄，可用于与其他需要对象句柄的命令交互。
// @remark 声明中的“对象”在 C 接口中以稳定整数句柄表示，避免暴露指针。
// @return_type 长整数型
// @return_name 对象句柄
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取回对象
// @description 取回当前实例底层的 JSON 对象句柄，可用于与其他需要对象句柄的命令交互。
// @remark 声明中的“对象”在 C 接口中以稳定整数句柄表示，避免暴露指针。
// @return_type 长整数型
// @return_name 对象句柄
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
ExtSupport1JsonHandle ExtSupport1JsonGetObject(ExtSupport1JsonHandle self);

// @method 取类型
// @description 取属性名指向节点的类型：-1 未知；0 未定义；1 布尔值；2 数值；4 对象；5 数组；6 字符串。
// @return_type 整数型
// @return_name 类型编号
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取类型
// @description 取属性名指向节点的类型：-1 未知；0 未定义；1 布尔值；2 数值；4 对象；5 数组；6 字符串。
// @return_type 整数型
// @return_name 类型编号
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
std::int32_t ExtSupport1JsonGetType(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 取属性
// @description 取属性名指向的子节点，返回新的类_json 实例句柄；失败返回 0。
// @remark 返回的句柄与原对象共享同一节点，修改它会反映到原对象；不再使用时需释放。
// @return_type 长整数型
// @return_name 属性对象
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取属性
// @description 取属性名指向的子节点，返回新的类_json 实例句柄；失败返回 0。
// @remark 返回的句柄与原对象共享同一节点，修改它会反映到原对象；不再使用时需释放。
// @return_type 长整数型
// @return_name 属性对象
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
ExtSupport1JsonHandle ExtSupport1JsonGetAttribute(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 取属性对象
// @description 取属性名指向节点的 JSON 文本；对象与数组返回标准 JSON 文本，标量返回其文本表示。
// @return_type 文本型
// @return_name 属性文本
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取属性对象
// @description 取属性名指向节点的 JSON 文本；对象与数组返回标准 JSON 文本，标量返回其文本表示。
// @return_type 文本型
// @return_name 属性文本
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
std::string ExtSupport1JsonGetAttributeObject(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 取属性数值
// @description 取属性名指向节点的数值；节点不是数值时返回 0。
// @return_type 双精度小数型
// @return_name 属性值
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取属性数值
// @description 取属性名指向节点的数值；节点不是数值时返回 0。
// @return_type 双精度小数型
// @return_name 属性值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
double ExtSupport1JsonGetAttributeNumber(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 取数据文本
// @description 把当前节点序列化为标准 JSON 文本。
// @return_type 文本型
// @return_name JSON文本
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取数据文本
// @description 把当前节点序列化为标准 JSON 文本。
// @return_type 文本型
// @return_name JSON文本
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
std::string ExtSupport1JsonGetDataText(ExtSupport1JsonHandle self);

// @method 取所有属性名
// @description 取属性名指向对象的全部属性名，写入属性名数组并返回数量。
// @remark 属性名指向的 JSON 类型必须为对象。
// @return_type 整数型
// @return_name 属性数量
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取所有属性名
// @description 取属性名指向对象的全部属性名，写入属性名数组并返回数量。
// @remark 属性名指向的 JSON 类型必须为对象。
// @return_type 整数型
// @return_name 属性数量
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name names 属性名数组
// @param_type names 文本型数组
// @param names 接收属性名的文本数组变量
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
std::int32_t ExtSupport1JsonGetAllAttributeNames(ExtSupport1JsonHandle self, std::vector<std::string> &names, const std::string &property = "");

// @method 取所有属性值
// @description 取属性名指向节点下所有属性的值，写入属性值数组并返回数量；向下递归为真时包含后代节点。
// @return_type 整数型
// @return_name 属性数量
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取所有属性值
// @description 取属性名指向节点下所有属性的值，写入属性值数组并返回数量；向下递归为真时包含后代节点。
// @return_type 整数型
// @return_name 属性数量
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name values 属性值数组
// @param_type values 文本型数组
// @param values 接收属性值的文本数组变量
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name recursive 向下递归
// @param_type recursive 逻辑型
// @param_nullable recursive true
// @param recursive 为真时递归收集后代节点的值
std::int32_t ExtSupport1JsonGetAllAttributeValues(ExtSupport1JsonHandle self, std::vector<std::string> &values, const std::string &property = "", bool recursive = false);

// @method 取通用属性
// @description 取属性名指向节点的通用文本；为对象为真时对象与数组返回标准 JSON 文本。
// @return_type 文本型
// @return_name 通用文本
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.取通用属性
// @description 取属性名指向节点的通用文本；为对象为真时对象与数组返回标准 JSON 文本。
// @return_type 文本型
// @return_name 通用文本
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name as_object 为对象
// @param_type as_object 逻辑型
// @param_nullable as_object true
// @param as_object 为真时把值解析为 JSON 对象或数组，否则按文本处理
std::string ExtSupport1JsonGetCommonAttribute(ExtSupport1JsonHandle self, const std::string &property = "", bool as_object = false);

// @method 删成员
// @description 删除属性名指向的数组中指定索引的成员。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.删成员
// @description 删除属性名指向的数组中指定索引的成员。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name index 成员索引
// @param_type index 整数型
// @param_nullable index true
// @param index 成员索引，从 0 开始
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
bool ExtSupport1JsonDeleteMember(ExtSupport1JsonHandle self, std::int32_t index = 0, const std::string &property = "");

// @method 删属性
// @description 删除属性名指向的对象属性。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.删属性
// @description 删除属性名指向的对象属性。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
bool ExtSupport1JsonDeleteAttribute(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 属性是否存在
// @description 判断属性名指向的属性或路径是否存在。
// @return_type 逻辑型
// @return_name 是否存在
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.属性是否存在
// @description 判断属性名指向的属性或路径是否存在。
// @return_type 逻辑型
// @return_name 是否存在
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
bool ExtSupport1JsonHasAttribute(ExtSupport1JsonHandle self, const std::string &property = "");

// @method 置成员
// @description 设置属性名指向的数组中指定索引成员的值；为对象为真时把值解析为 JSON 对象或数组。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.置成员
// @description 设置属性名指向的数组中指定索引成员的值；为对象为真时把值解析为 JSON 对象或数组。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name index 成员索引
// @param_type index 整数型
// @param_nullable index true
// @param index 成员索引，从 0 开始
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name value 值
// @param_type value 文本型
// @param_nullable value true
// @param value 要写入的文本值
// @param_name as_object 为对象
// @param_type as_object 逻辑型
// @param_nullable as_object true
// @param as_object 为真时把值解析为 JSON 对象或数组，否则按文本处理
bool ExtSupport1JsonSetMember(ExtSupport1JsonHandle self, std::int32_t index = 0, const std::string &property = "", const std::string &value = "", bool as_object = false);

// @method 置属性
// @description 设置属性名指向的属性值；为对象为真时把值解析为 JSON 对象或数组。
// @remark 非认真阅读实现原理请无视返回值。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.置属性
// @description 设置属性名指向的属性值；为对象为真时把值解析为 JSON 对象或数组。
// @remark 非认真阅读实现原理请无视返回值。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name value 值
// @param_type value 文本型
// @param_nullable value true
// @param value 要写入的文本值
// @param_name as_object 为对象
// @param_type as_object 逻辑型
// @param_nullable as_object true
// @param as_object 为真时把值解析为 JSON 对象或数组，否则按文本处理
bool ExtSupport1JsonSetAttribute(ExtSupport1JsonHandle self, const std::string &property = "", const std::string &value = "", bool as_object = false);

// @method 置属性对象
// @description 把值解析为 JSON 对象或数组后写入属性名指向的属性；解析失败时按文本写入。
// @remark 属性解析为 json 对象或数组；非认真阅读实现原理请无视返回值。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.置属性对象
// @description 把值解析为 JSON 对象或数组后写入属性名指向的属性；解析失败时按文本写入。
// @remark 属性解析为 json 对象或数组；非认真阅读实现原理请无视返回值。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name value 值
// @param_type value 文本型
// @param_nullable value true
// @param value 要写入的文本值
bool ExtSupport1JsonSetAttributeObject(ExtSupport1JsonHandle self, const std::string &property = "", const std::string &value = "");

// @method 置属性数值
// @description 把双精度数值写入属性名指向的属性。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @name 类_json.置属性数值
// @description 把双精度数值写入属性名指向的属性。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_json 实例句柄，由“类_json.创建”返回
// @param_name property 属性名
// @param_type property 文本型
// @param_nullable property true
// @param property 属性路径，支持 . / 与 [索引] 运算符；留空表示当前节点
// @param_name number 值
// @param_type number 双精度小数型
// @param_nullable number true
// @param number 要写入的数值
bool ExtSupport1JsonSetAttributeNumber(ExtSupport1JsonHandle self, const std::string &property = "", double number = 0);
