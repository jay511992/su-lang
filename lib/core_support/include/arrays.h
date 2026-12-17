#pragma once
#include "types.h"
#include <algorithm>
#include <vector>

// 数组操作为模板函数，由调用方在编译期实例化。
// HeaderParser 不解析模板声明；文档见 支持库/核心支持库/功能函数/数组操作.txt。

// 重定义数组：用指定数量重新定义数组，保留或清除原内容。
template <typename T>
void CoreRedimArray(std::vector<T> &array, bool preserve, std::size_t count) {
    if (preserve && array.size() > count) {
        array.resize(count);
    } else if (!preserve) {
        array.assign(count, T{});
    }
}

// 取数组成员数：返回数组成员的数目。
template <typename T>
std::int32_t CoreGetArrayCount(const std::vector<T> &array) {
    return static_cast<std::int32_t>(array.size());
}

// 取数组下标：返回指定维可用的最大下标（最小下标固定为1）。
template <typename T>
std::int32_t CoreArrayUpperBound(const std::vector<T> &array, std::int32_t dimension = 1) {
    if (dimension != 1) return 0;
    return static_cast<std::int32_t>(array.size());
}

// 复制数组：将数组数据复制到指定的数组变量。
template <typename T>
void CoreCopyArray(std::vector<T> &destination, const std::vector<T> &source) {
    destination = source;
}

// 加入成员：将数据加入到数组变量的尾部。
template <typename T>
void CoreAddElement(std::vector<T> &array, const T &value) {
    array.push_back(value);
}

// 插入成员：将数据插入到数组变量的指定位置。
template <typename T>
void CoreInsertElement(std::vector<T> &array, std::int32_t position, const T &value) {
    if (position < 1 || position > static_cast<std::int32_t>(array.size()) + 1) return;
    auto it = array.begin();
    std::advance(it, position - 1);
    array.insert(it, value);
}

// 删除成员：删除数组变量中的成员，返回实际删除的成员数目。
template <typename T>
std::int32_t CoreRemoveElement(std::vector<T> &array, std::int32_t position, std::int32_t count = 1) {
    if (position < 1 || position > static_cast<std::int32_t>(array.size())) return 0;
    std::int32_t available = static_cast<std::int32_t>(array.size()) - position + 1;
    std::int32_t actual = std::min(count, available);
    auto start = array.begin();
    std::advance(start, position - 1);
    auto end = start;
    std::advance(end, actual);
    array.erase(start, end);
    return actual;
}

// 清除数组：删除数组变量中的所有成员。
template <typename T>
void CoreRemoveAll(std::vector<T> &array) {
    array.clear();
}

// 数组排序：对数值数组变量内的所有数组成员进行排序。
template <typename T>
void CoreSortArray(std::vector<T> &array, bool ascending = true) {
    if (ascending) {
        std::sort(array.begin(), array.end());
    } else {
        std::sort(array.begin(), array.end(), std::greater<T>());
    }
}

// 数组清零：将数值数组变量内的所有成员值全部设置为零。
template <typename T>
void CoreZeroArray(std::vector<T> &array) {
    for (auto &item : array) {
        item = T{};
    }
}
