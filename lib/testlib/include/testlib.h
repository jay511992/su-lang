#pragma once

#if defined(_MSC_VER)
#if defined(_M_X64)
#pragma comment(lib, "testlib_x64.lib")
#elif defined(_M_IX86)
#pragma comment(lib, "testlib_x86.lib")
#endif
#endif

#define SU_TEST_ENABLED 1
const int SU_TEST_VERSION_MAJOR = 1;

// @name 获取测试库版本
// @description 返回测试库版本号
// @return_name 版本文本
// @return_type 文本型
const char* SuTestVersion();

// @name 两数相加
// @description 将两个整数相加
// @param_name left 左值
// @param_type left 整数型
// @param left 左操作数
// @param_name right 右值
// @param_type right 整数型
// @param right 右操作数
// @return_name 计算结果
// @return_type 整数型
int SuTestAdd(int left, int right);

// @name 测试点
// @param_name x 横坐标
// @param_type x 整数型
// @param_name y 纵坐标
// @param_type y 整数型
struct SuTestPoint {
    int x;
    int y;
};
