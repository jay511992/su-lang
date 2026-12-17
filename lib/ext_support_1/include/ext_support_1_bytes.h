#pragma once
#include "ext_support_1_types.h"

// @name 字节集_取长度
// @description 返回字节集长度。
// @return_type 整数型
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
std::int32_t ExtSupport1BytesLength(const std::vector<std::uint8_t> &data);

// @name 字节集_取左边
// @description 返回从左侧开始的指定字节数；长度超出时返回全部。
// @return_type 字节集
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
// @param_name count 字节数
// @param_type count 整数型
// @param count 欲取出字节的数目
std::vector<std::uint8_t> ExtSupport1BytesLeft(const std::vector<std::uint8_t> &data,
                                          std::int32_t count);

// @name 字节集_取右边
// @description 返回从右侧开始的指定字节数；长度超出时返回全部。
// @return_type 字节集
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
// @param_name count 字节数
// @param_type count 整数型
// @param count 欲取出字节的数目
std::vector<std::uint8_t> ExtSupport1BytesRight(const std::vector<std::uint8_t> &data,
                                           std::int32_t count);

// @name 字节集_取中间
// @description 取出两个字节集之间的数据，位置从 1 开始；未找到返回空字节集。
// @return_type 字节集
// @param_name data 要操作的字节集
// @param_type data 字节集
// @param data 要操作的字节集
// @param_name prefix 前面字节集
// @param_type prefix 字节集
// @param prefix 前面字节集
// @param_name suffix 后面字节集
// @param_type suffix 字节集
// @param suffix 后面字节集
// @param_name start 起始搜寻位置
// @param_type start 整数型
// @param start 起始搜寻位置，默认为 1
std::vector<std::uint8_t> ExtSupport1BytesBetween(const std::vector<std::uint8_t> &data,
                                             const std::vector<std::uint8_t> &prefix,
                                             const std::vector<std::uint8_t> &suffix,
                                             std::int32_t start = 1);

// @name 字节集_取指定位置字节集
// @description 从指定位置开始取指定数量的字节，位置从 1 开始。
// @return_type 字节集
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
// @param_name start 起始取出位置
// @param_type start 整数型
// @param start 起始取出位置
// @param_name count 字节数
// @param_type count 整数型
// @param count 欲取出字节的数目
std::vector<std::uint8_t> ExtSupport1BytesAt(const std::vector<std::uint8_t> &data,
                                        std::int32_t start, std::int32_t count);

// @name 字节集_替换
// @description 从指定位置替换指定长度的字节；位置从 1 开始，替换字节集省略时执行删除。
// @return_type 字节集
// @param_name data 欲替换其部分的字节集
// @param_type data 字节集
// @param data 欲替换其部分的字节集
// @param_name start 起始替换位置
// @param_type start 整数型
// @param start 起始替换位置
// @param_name count 替换长度
// @param_type count 整数型
// @param count 替换长度
// @param_name replacement 用作替换的字节集
// @param_type replacement 字节集
// @param replacement 用作替换的字节集
std::vector<std::uint8_t> ExtSupport1BytesReplaceAt(const std::vector<std::uint8_t> &data,
                                               std::int32_t start, std::int32_t count,
                                               const std::vector<std::uint8_t> &replacement);

// @name 字节集_子替换
// @description 查找并替换所有匹配的子字节集，返回替换后的结果。
// @return_type 字节集
// @param_name data 欲被替换的字节集
// @param_type data 字节集
// @param data 欲被替换的字节集
// @param_name needle 欲被替换的子字节集
// @param_type needle 字节集
// @param needle 欲被替换的子字节集
// @param_name replacement 用作替换的子字节集
// @param_type replacement 字节集
// @param replacement 用作替换的子字节集
// @param_name start 起始搜索位置
// @param_type start 整数型
// @param start 起始搜索位置，默认为 1
// @param_name count 替换次数
// @param_type count 整数型
// @param count 替换次数，0 表示全部
std::vector<std::uint8_t> ExtSupport1BytesReplace(const std::vector<std::uint8_t> &data,
                                             const std::vector<std::uint8_t> &needle,
                                             const std::vector<std::uint8_t> &replacement,
                                             std::int32_t start = 1, std::int32_t count = 0);

// @name 字节集_寻找
// @description 返回子字节集首次出现的位置，位置从 1 开始；未找到返回 -1。
// @return_type 整数型
// @param_name data 被搜寻的字节集
// @param_type data 字节集
// @param data 被搜寻的字节集
// @param_name needle 欲寻找的字节集
// @param_type needle 字节集
// @param needle 欲寻找的字节集
// @param_name start 起始搜寻位置
// @param_type start 整数型
// @param start 起始搜寻位置，默认为 1
std::int32_t ExtSupport1BytesFind(const std::vector<std::uint8_t> &data,
                             const std::vector<std::uint8_t> &needle,
                             std::int32_t start = 1);

// @name 字节集_到文本
// @description 将字节集按 UTF-8 解码为文本，非法序列替换为 U+FFFD。
// @return_type 文本型
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
std::string ExtSupport1BytesToText(const std::vector<std::uint8_t> &data);

// @name 字节集_文本转字节集
// @description 将文本按 UTF-8 编码为字节集。
// @return_type 字节集
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
std::vector<std::uint8_t> ExtSupport1TextToBytes(const std::string &text);

// @name 字节集_字节集到十六进制
// @description 将字节集转换为大写十六进制文本，每字节两位。
// @return_type 文本型
// @param_name data 原始字节集
// @param_type data 字节集
// @param data 原始字节集
std::string ExtSupport1BytesToHex(const std::vector<std::uint8_t> &data);

// @name 字节集_十六进制到字节集
// @description 将十六进制文本还原为字节集，忽略空白和常见分隔符。
// @return_type 字节集
// @param_name text 原始十六进制文本
// @param_type text 文本型
// @param text 原始十六进制文本
std::vector<std::uint8_t> ExtSupport1HexToBytes(const std::string &text);

// @name 字节集_取空白
// @description 返回指定长度的全零字节集。
// @return_type 字节集
// @param_name count 零字节数目
// @param_type count 整数型
// @param count 零字节数目
std::vector<std::uint8_t> ExtSupport1BytesBlank(std::int32_t count);

// @name 字节集_反转
// @description 反转字节序。
// @return_type 字节集
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
std::vector<std::uint8_t> ExtSupport1BytesReverse(const std::vector<std::uint8_t> &data);

// @name 字节集_到整数
// @description 从 1 起始位置读取 4 字节小端整数；越界返回 0。
// @return_type 整数型
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
// @param_name position 位置
// @param_type position 整数型
// @param position 位置，默认为 1
std::int32_t ExtSupport1BytesToInt(const std::vector<std::uint8_t> &data,
                              std::int32_t position = 1);

// @name 字节集_反转Asm
// @description 反转字节序。
// @return_type 字节集
// @param_name data 数据的字节集
// @param_type data 字节集
// @param data 数据的字节集
std::vector<std::uint8_t> ExtSupport1BytesReverseAsm(const std::vector<std::uint8_t> &data);

// @name 字节集_取空白字节集
// @description 返回指定长度的全零字节集。
// @return_type 字节集
// @param_name count 字节集长度
// @param_type count 整数型
// @param count 字节集长度
std::vector<std::uint8_t> ExtSupport1BytesBlankEx(std::int32_t count);

// @name 字节集_取指针
// @description 返回字节集数据缓冲区的内存地址；空字节集返回 0。
// @return_type 长整数型
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
std::intptr_t ExtSupport1BytesPointer(const std::vector<std::uint8_t> &data);

// @name 字节集_取中间_批量
// @description 批量取出左右标识之间的字节集，返回取出数量。
// @return_type 整数型
// @param_name data 欲取其部分的字节集
// @param_type data 字节集
// @param data 欲取其部分的字节集
// @param_name left 左侧字节数
// @param_type left 字节集
// @param left 欲取出字节的左边
// @param_name right 右侧字节数
// @param_type right 字节集
// @param right 欲取出字节的右边
// @param_name results 字节数组
// @param_type results 字节集数组
// @param results 存放取出的字节数组
// @param_name start 起始取出位置
// @param_type start 整数型
// @param start 起始取出位置，默认为 1
std::int32_t ExtSupport1BytesBetweenBatch(const std::vector<std::uint8_t> &data,
                                     const std::vector<std::uint8_t> &left,
                                     const std::vector<std::uint8_t> &right,
                                     std::vector<std::vector<std::uint8_t>> &results,
                                     std::int32_t start = 1);

// @name 字节集_十六进制到字节集2
// @description 将十六进制文本还原为字节集，忽略非十六进制字符。
// @return_type 字节集
// @param_name text 原始十六进制文本
// @param_type text 文本型
// @param text 原始十六进制文本
std::vector<std::uint8_t> ExtSupport1HexToBytes2(const std::string &text);

// @name 字节集_文本转字节集ex
// @description 将文本按 UTF-8 编码为字节集。
// @return_type 字节集
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
std::vector<std::uint8_t> ExtSupport1TextToBytesEx(const std::string &text);

// @name 字节集_寻找取右
// @description 查找字节集并返回关键字右侧的内容。
// @return_type 字节集
// @param_name data 被查找的字节集
// @param_type data 字节集
// @param data 被查找的字节集
// @param_name needle 欲寻找的字节集
// @param_type needle 字节集
// @param needle 欲寻找的字节集
// @param_name start 起始寻找位置
// @param_type start 整数型
// @param start 起始寻找位置，默认为 1
std::vector<std::uint8_t> ExtSupport1BytesFindRight(const std::vector<std::uint8_t> &data,
                                               const std::vector<std::uint8_t> &needle,
                                               std::int32_t start = 1);

// @name 字节集_寻找取中
// @description 查找左右字节集并返回两者之间的内容。
// @return_type 字节集
// @param_name data 要操作的字节集
// @param_type data 字节集
// @param data 要操作的字节集
// @param_name left 前面字节集
// @param_type left 字节集
// @param left 前面字节集
// @param_name right 后面字节集
// @param_type right 字节集
// @param right 后面字节集
// @param_name start 起始搜寻位置
// @param_type start 整数型
// @param start 起始搜寻位置，默认为 1
std::vector<std::uint8_t> ExtSupport1BytesFindMiddle(const std::vector<std::uint8_t> &data,
                                                const std::vector<std::uint8_t> &left,
                                                const std::vector<std::uint8_t> &right,
                                                std::int32_t start = 1);

// @name 字节集_寻找取左
// @description 查找字节集并返回关键字左侧的内容。
// @return_type 字节集
// @param_name data 被查找的字节集
// @param_type data 字节集
// @param data 被查找的字节集
// @param_name needle 欲寻找的字节集
// @param_type needle 字节集
// @param needle 欲寻找的字节集
// @param_name start 起始寻找位置
// @param_type start 整数型
// @param start 起始寻找位置，默认为 1
std::vector<std::uint8_t> ExtSupport1BytesFindLeft(const std::vector<std::uint8_t> &data,
                                              const std::vector<std::uint8_t> &needle,
                                              std::int32_t start = 1);

// @name 字节集_寻找子
// @description 返回关键字在字节集中全部出现的位置数组，位置从 1 开始。
// @return_type 整数型
// @param_name data 被搜寻的字节集
// @param_type data 字节集
// @param data 被搜寻的字节集
// @param_name needle 欲寻找的字节集
// @param_type needle 字节集
// @param needle 欲寻找的字节集
// @param_name results 结果数组
// @param_type results 整数型数组
// @param results 结果数组
// @param_name start 开始偏移
// @param_type start 整数型
// @param start 开始偏移，默认为 1
std::int32_t ExtSupport1BytesFindAll(const std::vector<std::uint8_t> &data,
                                const std::vector<std::uint8_t> &needle,
                                std::vector<std::int32_t> &results,
                                std::int32_t start = 1);

// @name 字节集_字节集到十六进制2
// @description 将字节集转换为大写十六进制文本。
// @return_type 文本型
// @param_name data 原始字节集
// @param_type data 字节集
// @param data 原始字节集
std::string ExtSupport1BytesToHex2(const std::vector<std::uint8_t> &data);

// @name 字节集_字节集转文本
// @description 将字节集按 UTF-8 解码为文本。
// @return_type 文本型
// @param_name data 原始字节集
// @param_type data 字节集
// @param data 原始字节集
std::string ExtSupport1BytesToText2(const std::vector<std::uint8_t> &data);

// @name 字节集_字节集转文本ex
// @description 将字节集按 UTF-8 解码为文本。
// @return_type 文本型
// @param_name data 字节集
// @param_type data 字节集
// @param data 字节集
std::string ExtSupport1BytesToTextEx(const std::vector<std::uint8_t> &data);