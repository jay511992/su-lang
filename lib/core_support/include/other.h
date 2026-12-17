#pragma once
#include "types.h"
#include <utility>

// 子程序指针：兼容任意签名的函数指针，按地址保存，避免 std::function 签名不匹配。
struct CoreSubroutinePointer {
    std::uintptr_t address = 0;

    CoreSubroutinePointer() = default;

    template <typename Function>
    CoreSubroutinePointer(Function function)
        : address(reinterpret_cast<std::uintptr_t>(function)) {}
};

// 选择结果：保留 std::any 值语义，同时可按调用方期望的类型取值。
class CoreSelectedValue {
public:
    CoreSelectedValue(std::any value) : value_(std::move(value)) {}

    const std::any &value() const { return value_; }

    template <typename T>
    operator T() const { return std::any_cast<T>(value_); }

private:
    std::any value_;
};

// 按指定数量重定义数组并保留原容器类型。
template <typename Container>
Container &CoreResizeArray(Container &value, std::size_t count) {
    value.assign(count, typename Container::value_type{});
    return value;
}

// 是否为空：文本/字节集/数组按容器判断，其余按零值判断。
inline bool CoreIsEmpty(const std::string &value) { return value.empty(); }
inline bool CoreIsEmpty(const char *value) { return value == nullptr || value[0] == '\0'; }

template <typename T>
bool CoreIsEmpty(const std::vector<T> &value) { return value.empty(); }

template <typename T>
bool CoreIsEmpty(T value) { return value == T{}; }

// 通用型实参转 ANSI 字符串：同时接受字面量、std::string、字节集和整数地址。
inline const char *CoreCStrA(const char *value) { return value; }
inline const char *CoreCStrA(char *value) { return value; }
inline const char *CoreCStrA(const std::string &value) { return value.c_str(); }
inline const char *CoreCStrA(const std::vector<std::uint8_t> &value) {
    return reinterpret_cast<const char *>(value.data());
}
inline const char *CoreCStrA(std::intptr_t value) { return reinterpret_cast<const char *>(value); }

// @name 选择
// @description 根据条件返回两个通用值中的一个；返回值按 std::any 值语义复制。
// @return_type 通用型
// @param_name condition 用作选择的逻辑值
// @param_type condition 逻辑型
// @param condition 如果该值为真，将返回第一个待选择项，否则将返回第二个待选择项。
// @param_name true_value 待选择项一
// @param_type true_value 通用型
// @param true_value 如果给定逻辑值为真，命令将返回本选择项。
// @param_name false_value 待选择项二
// @param_type false_value 通用型
// @param false_value 如果给定逻辑值为假，命令将返回本选择项。
CoreSelectedValue CoreSelect(bool condition, const std::any &true_value, const std::any &false_value);
// @name 取数据类型尺寸
// @description 返回核心数据类型标识对应的 C++ 存储尺寸；动态容器类型返回对象本身尺寸。
// @return_type 整数型
// @param_name type_id 欲取其尺寸的数据类型
// @param_type type_id 整数型
// @param type_id 参数值可以为以下常量： 1、#字节型； 2、#短整数型； 3、#整数型； 4、#长整数型； 5、#小数型；
// 6、#双精度小数型； 7、#逻辑型； 8、#日期时间型； 9、#子程序指针型。
std::int32_t CoreDataTypeSize(std::int32_t type_id);
// @name 取颜色值
// @description 将红、绿、蓝分量限制到 0 至 255 后组合为 Windows COLORREF 数值。
// @return_type 整数型
// @param_name red 红色
// @param_type red 整数型
// @param red 数值范围从 0 到 255，表示颜色中的红色成份。
// @param_name green 绿色
// @param_type green 整数型
// @param green 数值范围从 0 到 255，表示颜色中的绿色成份。
// @param_name blue 蓝色
// @param_type blue 整数型
// @param blue 数值范围从 0 到 255，表示颜色中的蓝色成份。
std::int32_t CoreRgb(std::int32_t red, std::int32_t green, std::int32_t blue);
// @name 取硬盘特征字
// @description 返回系统盘卷序列号；读取失败时返回 0。
// @return_type 整数型
std::int32_t CoreSystemVolumeSerial();
// @name 取系统语言
// @description 返回 Windows 用户默认语言标识符。
// @return_type 整数型
std::int32_t CoreSystemLanguage();
// @name 置DLL装载目录
// @description 设置进程 DLL 搜索目录并返回原目录；空文本恢复默认搜索规则。
// @return_type 文本型
// @param_name path DLL装载目录
// @param_type path 文本型
// @param path 可以被省略。本参数指定系统对DLL命令配置中DLL库文件的优先装载路径，如果被省略，则默认值为空文本。
std::string CoreSetDllDirectory(const std::string &path = "");
// @name 运行控制台程序
// @description 执行控制台命令并合并捕获标准输出和标准错误，返回 UTF-8/本地编码原始文本。
// @return_type 文本型
// @param_name command_line 欲运行的命令行
// @param_type command_line 文本型
// @param command_line 要执行的控制台命令行；标准输出和标准错误会合并后作为返回文本。
std::string CoreRunConsole(const std::string &command_line);
// @name 取核心库版本
// @description 返回核心支持库接口版本 1.0。
// @return_type 双精度小数型
long double CoreLibraryVersion();

// @name 多项选择
// @description 从参数列表项目中选择并返回一个值。
// @return_type 通用型
// @param_name index 索引值
// @param_type index 整数型
// @param index 命令会根据本索引值来返回选择项列表中的某个值。如果索引值是 1，则命令会返回列表中的第 1 个选择项。如果索引值小于 1 或者大于最大可选择项，将会产生运行错误。
// @param_name values 待选择项数据
// @param_type values 通用型
// @param values 提供参数数据时可以同时提供数组或非数组数据。
CoreSelectedValue CoreChoose(std::int32_t index, const std::vector<std::any> &values);

// @name 是否为空
// @description 返回一个逻辑值，指出在调用子程序时是否为指定参数提供了数据。
// @return_type 逻辑型
// @param_name value 欲测试的参数变量
// @param_type value 通用型
// @param value 提供参数数据时只能提供变量及变量数组。
bool CoreIsMissing(const std::any &value);
