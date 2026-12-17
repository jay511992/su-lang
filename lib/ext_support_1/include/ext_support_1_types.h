#pragma once
#include <chrono>
#include <cstdint>
#include <string>
#include <vector>

#if defined(_MSC_VER)
#if defined(_M_X64)
#pragma comment(lib, "ext_support_1_x64.lib")
#elif defined(_M_IX86)
#pragma comment(lib, "ext_support_1_x86.lib")
#endif
#endif

// 扩展支持库1（兼容精易模块）公共类型约定：
// - 文本统一使用 UTF-8 std::string，与 SuLang 运行时一致。
// - 字节集使用 std::vector<std::uint8_t>。
// - 句柄、地址使用 std::intptr_t，避免 64 位句柄被 int 截断。
// - 数组输出参数使用 std::vector<...>&。
using ExtSupport1Text = std::string;
using ExtSupport1Bytes = std::vector<std::uint8_t>;
using ExtSupport1Handle = std::intptr_t;
// 与 sulang::core::DateTime 同构，避免扩展库依赖核心库头文件。
using ExtSupport1DateTime = std::chrono::system_clock::time_point;

// 类变量作用域守卫：库类变量“声明即创建”，函数退出时由守卫自动释放句柄，
// 与易语言“对象离开作用域即销毁”的语义对齐。手动调用过 释放 的句柄
// 由各实例表的 erase 语义保证二次释放安全（返回假、不崩溃）。
struct ExtSupport1HandleGuard {
    ExtSupport1Handle *handle;
    bool (*release)(ExtSupport1Handle);
    ~ExtSupport1HandleGuard() {
        if (handle != nullptr && *handle != 0) {
            release(*handle);
        }
    }
};
