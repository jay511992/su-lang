#pragma once
#include "ext_support_1_types.h"

// @name 文本_取长度
// @description 按易语言文本长度规则计数：ASCII 字符算 1，其他字符按 GBK 双字节算 2；目标代码页无法表示的字符按 UTF-8 字节数计算。
// @return_type 整数型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
std::int32_t ExtSupport1TextLength(const std::string &text);

// @name 文本_取长度ex
// @description 按 Unicode 字符计数，全角汉字和半角字符都算 1。
// @return_type 整数型
// @param_name text 待计算文本
// @param_type text 文本型
// @param text 被计算文本
std::int32_t ExtSupport1TextLengthEx(const std::string &text);

// @name 文本_取左边
// @description 查找关键字并返回其左侧文本；起始位置从 1 开始，负数表示从右向左查找。未找到返回空文本。
// @return_type 文本型
// @param_name text 被查找的文本
// @param_type text 文本型
// @param text 被查找的文本
// @param_name needle 欲寻找的文本
// @param_type needle 文本型
// @param needle 欲寻找的文本
// @param_name start 起始寻找位置
// @param_type start 整数型
// @param start 起始寻找位置，默认为 1
// @param_name ignore_case 是否不区分大小写
// @param_type ignore_case 逻辑型
// @param ignore_case 是否不区分大小写，默认为假
std::string ExtSupport1TextLeft(const std::string &text, const std::string &needle,
                           std::int32_t start = 1, bool ignore_case = false);

// @name 文本_取右边
// @description 查找关键字并返回其右侧文本；起始位置从 1 开始，默认从右向左查找，负数表示从左向右查找。未找到返回空文本。
// @return_type 文本型
// @param_name text 被查找的文本
// @param_type text 文本型
// @param text 被查找的文本
// @param_name needle 欲寻找的文本
// @param_type needle 文本型
// @param needle 欲寻找的文本
// @param_name start 起始寻找位置
// @param_type start 整数型
// @param start 起始寻找位置，默认为 1
// @param_name ignore_case 是否不区分大小写
// @param_type ignore_case 逻辑型
// @param ignore_case 是否不区分大小写，默认为假
std::string ExtSupport1TextRight(const std::string &text, const std::string &needle,
                            std::int32_t start = 1, bool ignore_case = false);

// @name 文本_取出中间文本
// @description 先查找前面文本，再在其后查找后面文本，返回两者之间的内容；未找到返回空文本。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 欲取全文本
// @param_name prefix 前面文本
// @param_type prefix 文本型
// @param prefix 前面文本
// @param_name suffix 后面文本
// @param_type suffix 文本型
// @param suffix 后面文本
// @param_name start 起始搜寻位置
// @param_type start 整数型
// @param start 起始搜寻位置，默认为 1
// @param_name ignore_case 是否不区分大小写
// @param_type ignore_case 逻辑型
// @param ignore_case 是否不区分大小写，默认为假
std::string ExtSupport1TextBetween(const std::string &text, const std::string &prefix,
                              const std::string &suffix, std::int32_t start = 1,
                              bool ignore_case = false);

// @name 文本_取出现次数
// @description 返回指定内容在文本中出现的非重叠次数；空关键字返回 0。
// @return_type 整数型
// @param_name text 被搜索文本
// @param_type text 文本型
// @param text 被搜索文本
// @param_name needle 欲搜索文本
// @param_type needle 文本型
// @param needle 欲搜索文本
// @param_name case_sensitive 是否区分大小写
// @param_type case_sensitive 逻辑型
// @param case_sensitive 是否区分大小写，默认为假
std::int32_t ExtSupport1TextOccurrences(const std::string &text, const std::string &needle,
                                   bool case_sensitive = false);

// @name 文本_删除空行
// @description 删除仅含空格或制表符的空白行，保留原有换行符风格。
// @return_type 文本型
// @param_name text 要操作的文本
// @param_type text 文本型
// @param text 要操作的文本
std::string ExtSupport1TextRemoveEmptyLines(const std::string &text);

// @name 文本_到大写
// @description 将 ASCII 字母转换为大写，其他字符保持不变。
// @return_type 文本型
// @param_name text 要转换的文本
// @param_type text 文本型
// @param text 要转换的文本
std::string ExtSupport1TextUpper(const std::string &text);

// @name 文本_到小写
// @description 将 ASCII 字母转换为小写，其他字符保持不变。
// @return_type 文本型
// @param_name text 要转换的文本
// @param_type text 文本型
// @param text 要转换的文本
std::string ExtSupport1TextLower(const std::string &text);

// @name 文本_颠倒
// @description 反转文本；带中文为真时按 Unicode 字符反转，否则按字节反转。
// @return_type 文本型
// @param_name text 欲转换文本
// @param_type text 文本型
// @param text 欲转换文本
// @param_name with_chinese 按 Unicode 字符反转
// @param_type with_chinese 逻辑型
// @param with_chinese 是否按 Unicode 字符反转，默认为假
std::string ExtSupport1TextReverse(const std::string &text, bool with_chinese = false);

// @name 文本_取行数
// @description 返回文本行数；空文本返回 0。
// @return_type 整数型
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
std::int32_t ExtSupport1TextLineCount(const std::string &text);

// @name 文本_取文本所在行
// @description 查找关键字首次出现的行号，从 1 开始；未找到返回 0。
// @return_type 整数型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name needle 欲查找的文本
// @param_type needle 文本型
// @param needle 欲查找的文本
// @param_name case_sensitive 是否区分大小写
// @param_type case_sensitive 逻辑型
// @param case_sensitive 是否区分大小写，默认为假
std::int32_t ExtSupport1TextLineOf(const std::string &text, const std::string &needle,
                              bool case_sensitive = false);

// @name 文本_取某位置文本
// @description 按 Unicode 字符位置取一个字符，位置从 1 开始；越界返回空文本。
// @return_type 文本型
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
// @param_name position 位置
// @param_type position 整数型
// @param position 位置
// @param_name full_width 是否全角
// @param_type full_width 逻辑型
// @param full_width 是否全角，默认为假
std::string ExtSupport1TextAt(const std::string &text, std::int32_t position,
                         bool full_width = false);

// @name 文本_插入文本到某位置
// @description 在指定 Unicode 字符位置前插入文本，位置从 1 开始；位置越界时追加到末尾。
// @return_type 文本型
// @param_name text 原文本
// @param_type text 文本型
// @param text 原文本
// @param_name inserted 欲插入的文本
// @param_type inserted 文本型
// @param inserted 欲插入的文本
// @param_name position 插入位置
// @param_type position 整数型
// @param position 插入位置
std::string ExtSupport1TextInsertAt(const std::string &text, const std::string &inserted,
                               std::int32_t position);

// @name 文本_删除指定文本行
// @description 删除指定行及其换行符，行号从 1 开始；越界时返回原文。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name line 行数
// @param_type line 整数型
// @param line 行数
std::string ExtSupport1TextDeleteLine(const std::string &text, std::int32_t line);

// @name 文本_取文本行出现次数
// @description 统计与指定行内容相同的行数；指定行越界返回 -1。
// @return_type 整数型
// @param_name text 被搜寻的文本
// @param_type text 文本型
// @param text 被搜寻的文本
// @param_name line 行数
// @param_type line 整数型
// @param line 行数
std::int32_t ExtSupport1TextLineOccurrences(const std::string &text, std::int32_t line);

// @name 文本_去重复文本
// @description 删除完全相同的重复行，保留首次出现的行。
// @return_type 文本型
// @param_name text 原文本
// @param_type text 文本型
// @param text 原文本
// @param_name delimiter 分隔符
// @param_type delimiter 文本型
// @param delimiter 分隔符，默认为空表示逐行
std::string ExtSupport1TextDeduplicate(const std::string &text, const std::string &delimiter = "");

// @name 文本_删首尾空
// @description 删除文本首尾的空格、制表符和换行符。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
std::string ExtSupport1TextTrim(const std::string &text);

// @name 文本_删左边
// @description 从左侧删除指定数量的 Unicode 字符。
// @return_type 文本型
// @param_name text 欲处理文本
// @param_type text 文本型
// @param text 欲处理文本
// @param_name count 删除长度
// @param_type count 整数型
// @param count 删除长度
std::string ExtSupport1TextRemoveLeft(const std::string &text, std::int32_t count);

// @name 文本_删右边
// @description 从右侧删除指定数量的 Unicode 字符。
// @return_type 文本型
// @param_name text 欲处理文本
// @param_type text 文本型
// @param text 欲处理文本
// @param_name count 删除长度
// @param_type count 整数型
// @param count 删除长度
std::string ExtSupport1TextRemoveRight(const std::string &text, std::int32_t count);

// @name 文本_删中间
// @description 从 1 起始位置删除指定数量的 Unicode 字符。
// @return_type 文本型
// @param_name text 欲处理文本
// @param_type text 文本型
// @param text 欲处理文本
// @param_name start 起始位置
// @param_type start 整数型
// @param start 起始位置
// @param_name count 删除长度
// @param_type count 整数型
// @param count 删除长度
std::string ExtSupport1TextRemoveMiddle(const std::string &text, std::int32_t start,
                                   std::int32_t count);

// @name 文本_取空白文本
// @description 返回指定数量的半角空格。
// @return_type 文本型
// @param_name count 文本长度
// @param_type count 整数型
// @param count 文本长度
std::string ExtSupport1TextSpaces(std::int32_t count);

// @name 文本_取指定变量文本行
// @description 返回指定行内容，行号从 1 开始；越界返回空文本。
// @return_type 文本型
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
// @param_name line 行号
// @param_type line 整数型
// @param line 行号
std::string ExtSupport1TextLine(const std::string &text, std::int32_t line);

// @name 文本_取指定文件文本行
// @description 读取文本文件并返回指定行内容；文件不存在或行号越界返回空文本。
// @return_type 文本型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
// @param_name line 行号
// @param_type line 整数型
// @param line 行号
std::string ExtSupport1TextFileLine(const std::string &path, std::int32_t line);

// @name 文本_删除指定变量文本行1
// @description 删除指定行及其换行符，行号从 1 开始；越界返回原文。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name line 行号
// @param_type line 整数型
// @param line 行号
std::string ExtSupport1TextDeleteVariableLine(const std::string &text, std::int32_t line);

// @name 文本_替换行内容
// @description 用新内容替换指定行，保留原有换行风格；行号越界返回原文。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name line 行号
// @param_type line 整数型
// @param line 行号
// @param_name content 替换内容
// @param_type content 文本型
// @param content 替换内容
std::string ExtSupport1TextReplaceLine(const std::string &text, std::int32_t line,
                                  const std::string &content);

// @name 文本_插入文本到某行前
// @description 在指定行前插入一行；行号越界时追加到末尾。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name line 行号
// @param_type line 整数型
// @param line 行号
// @param_name content 插入内容
// @param_type content 文本型
// @param content 插入内容
std::string ExtSupport1TextInsertLineBefore(const std::string &text, std::int32_t line,
                                       const std::string &content);

// @name 文本_插入文本到某行后
// @description 在指定行后插入一行；行号越界时追加到末尾。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name line 行号
// @param_type line 整数型
// @param line 行号
// @param_name content 插入内容
// @param_type content 文本型
// @param content 插入内容
std::string ExtSupport1TextInsertLineAfter(const std::string &text, std::int32_t line,
                                      const std::string &content);

// @name 文本_取文本所在行_优化版
// @description 从指定行开始查找关键字，返回首次出现的行号；未找到返回 0。
// @return_type 整数型
// @param_name text 源文本
// @param_type text 文本型
// @param text 源文本
// @param_name needle 欲查找的文本
// @param_type needle 文本型
// @param needle 欲查找的文本
// @param_name start_line 起始行
// @param_type start_line 整数型
// @param start_line 起始行，默认为 1
// @param_name case_sensitive 是否区分大小写
// @param_type case_sensitive 逻辑型
// @param case_sensitive 是否区分大小写，默认为真
std::int32_t ExtSupport1TextLineOfOptimized(const std::string &text, const std::string &needle,
                                       std::int32_t start_line = 1,
                                       bool case_sensitive = true);

// @name 文本_寻找文本
// @description 查找文本，返回 1 起始的 Unicode 字符位置；未找到返回 -1。
// @return_type 整数型
// @param_name text 原始文本
// @param_type text 文本型
// @param text 原始文本
// @param_name needle 查找文本
// @param_type needle 文本型
// @param needle 查找文本
// @param_name start 搜寻位置
// @param_type start 整数型
// @param start 搜寻位置，默认为 1
// @param_name ignore_case 是否不区分大小写
// @param_type ignore_case 逻辑型
// @param ignore_case 是否不区分大小写，默认为假
std::int32_t ExtSupport1TextFind(const std::string &text, const std::string &needle,
                            std::int32_t start = 1, bool ignore_case = false);

// @name 文本_是否为数字
// @description 文本非空且全部由 ASCII 数字组成时返回真。
// @return_type 逻辑型
// @param_name text 待判断文本
// @param_type text 文本型
// @param text 待判断文本
bool ExtSupport1TextIsNumeric(const std::string &text);

// @name 文本_是否为字母
// @description 文本非空且全部由 ASCII 字母组成时返回真。
// @return_type 逻辑型
// @param_name text 文本字符
// @param_type text 文本型
// @param text 文本字符
bool ExtSupport1TextIsAlpha(const std::string &text);

// @name 文本_是否大写字母
// @description 文本非空且全部由 ASCII 大写字母组成时返回真。
// @return_type 逻辑型
// @param_name text 字符串
// @param_type text 文本型
// @param text 字符串
bool ExtSupport1TextIsUpper(const std::string &text);

// @name 文本_是否小写字母
// @description 文本非空且全部由 ASCII 小写字母组成时返回真。
// @return_type 逻辑型
// @param_name text 字符串
// @param_type text 文本型
// @param text 字符串
bool ExtSupport1TextIsLower(const std::string &text);

// @name 文本_是否为汉字
// @description 文本非空且全部为 CJK 汉字时返回真。
// @return_type 逻辑型
// @param_name text 欲判断文本
// @param_type text 文本型
// @param text 欲判断文本
// @param_name regex_mode 是否使用正则方式
// @param_type regex_mode 逻辑型
// @param regex_mode 是否使用正则方式，默认为假
bool ExtSupport1TextIsChinese(const std::string &text, bool regex_mode = false);

// @name 文本_首字母改大写
// @description 将第一个 ASCII 字母改为大写，其余字符保持不变。
// @return_type 文本型
// @param_name text 英文文本
// @param_type text 文本型
// @param text 英文文本
std::string ExtSupport1TextCapitalize(const std::string &text);

// @name 文本_自动补零
// @description 文本长度不足时在左侧补零。
// @return_type 文本型
// @param_name text 欲补齐文本
// @param_type text 文本型
// @param text 欲补齐文本
// @param_name length 补齐长度
// @param_type length 整数型
// @param length 补齐长度
std::string ExtSupport1TextPadZero(const std::string &text, std::int32_t length);

// @name 文本_数字字符串格式化
// @description 将连续数字按指定每组位数插入逗号。
// @return_type 文本型
// @param_name text 数字字符串
// @param_type text 文本型
// @param text 数字字符串
// @param_name group 每组位数
// @param_type group 整数型
// @param group 每组位数，默认为 3
std::string ExtSupport1TextGroupDigits(const std::string &text, std::int32_t group = 3);

// @name 文本_倒取出中间文本
// @description 从右向左查找右边文本，再查找其左侧的左边文本，返回两者之间的内容。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 欲取全文本
// @param_name right 右边文本
// @param_type right 文本型
// @param right 右边文本
// @param_name left 左边文本
// @param_type left 文本型
// @param left 左边文本
// @param_name start 倒数搜寻位置
// @param_type start 整数型
// @param start 倒数搜寻位置，默认为 -1 表示从末尾开始
// @param_name ignore_case 是否不区分大小写
// @param_type ignore_case 逻辑型
// @param ignore_case 是否不区分大小写，默认为假
std::string ExtSupport1TextBetweenReverse(const std::string &text, const std::string &right,
                                     const std::string &left, std::int32_t start = -1,
                                     bool ignore_case = false);

// @name 文本_删中间2
// @description 删除一对前后文本之间的内容，可选择保留前文本和后文本。
// @return_type 文本型
// @param_name text 原文本
// @param_type text 文本型
// @param text 原文本
// @param_name prefix 前面文本
// @param_type prefix 文本型
// @param prefix 前面文本
// @param_name suffix 后面文本
// @param_type suffix 文本型
// @param suffix 后面文本
// @param_name ignore_case 是否不区分大小写
// @param_type ignore_case 逻辑型
// @param ignore_case 是否不区分大小写，默认为假
// @param_name keep_prefix 是否保留前面文本
// @param_type keep_prefix 逻辑型
// @param keep_prefix 是否保留前面文本，默认为真
// @param_name keep_suffix 是否保留后面文本
// @param_type keep_suffix 逻辑型
// @param keep_suffix 是否保留后面文本，默认为真
std::string ExtSupport1TextRemoveBetween(const std::string &text, const std::string &prefix,
                                    const std::string &suffix, bool ignore_case = false,
                                    bool keep_prefix = true, bool keep_suffix = true);

// @name 文本_寻找出文本并删除
// @description 查找前后文本并删除其间的全部内容。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 欲寻找的全文本
// @param_name prefix 前面文本
// @param_type prefix 文本型
// @param prefix 前面文本
// @param_name suffix 后面文本
// @param_type suffix 文本型
// @param suffix 后面文本
// @param_name keep_both 是否保留前后文本
// @param_type keep_both 逻辑型
// @param keep_both 是否保留前后文本，默认为假
std::string ExtSupport1TextRemoveFound(const std::string &text, const std::string &prefix,
                                  const std::string &suffix, bool keep_both = false);

// @name 文本_逐字分割
// @description 按 Unicode 字符分割文本，返回字符数量。
// @return_type 整数型
// @param_name text 需要分割的文本
// @param_type text 文本型
// @param text 需要分割的文本
// @param_name characters 分割结果数组
// @param_type characters 文本型数组
// @param characters 保存分割结果的数组
std::int32_t ExtSupport1TextSplitCharacters(const std::string &text,
                                       std::vector<std::string> &characters);

// @name 文本_取文本起始位置
// @description 返回关键字在文本中全部出现位置的数组，位置从 1 开始。
// @return_type 无返回值
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
// @param_name needle 欲搜寻的文本
// @param_type needle 文本型
// @param needle 欲搜寻的文本
// @param_name positions 起始位置数组
// @param_type positions 整数型数组
// @param positions 起始位置数组
void ExtSupport1TextPositions(const std::string &text, const std::string &needle,
                         std::vector<std::int32_t> &positions);

// @name 文本_取文本行起始位置
// @description 返回指定行内容在文本中全部出现位置的数组，位置从 1 开始。
// @return_type 无返回值
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
// @param_name line 行数
// @param_type line 整数型
// @param line 行数
// @param_name positions 起始位置数组
// @param_type positions 整数型数组
// @param positions 起始位置数组
void ExtSupport1TextLinePositions(const std::string &text, std::int32_t line,
                             std::vector<std::int32_t> &positions);

// @name 文本_取代码1
// @description 返回指定 Unicode 字符位置的码点；越界返回 0。
// @return_type 整数型
// @param_name text 源文本
// @param_type text 文本型
// @param text 欲取字符代码的文本
// @param_name position 字符位置
// @param_type position 整数型
// @param position 字符位置，从 1 开始
std::int32_t ExtSupport1TextCode(const std::string &text, std::int32_t position);

// @name 文本_取代码
// @description 返回指定位置的 Unicode 码点低 8 位；越界返回 0。
// @return_type 字节型
// @param_name text 源文本
// @param_type text 文本型
// @param text 欲取字符代码的文本
// @param_name position 字符位置
// @param_type position 整数型
// @param position 字符位置，从 1 开始
std::uint8_t ExtSupport1TextCodeByte(const std::string &text, std::int32_t position);

// @name 文本_取代码W
// @description 从 UTF-16LE 字节集中返回指定位置的代码单元；越界返回 0。
// @return_type 整数型
// @param_name data Unicode 字节集
// @param_type data 字节集
// @param data Unicode 字节集
// @param_name position 字符位置
// @param_type position 整数型
// @param position 字符位置，从 1 开始
std::int32_t ExtSupport1TextCodeWide(const std::vector<std::uint8_t> &data,
                                std::int32_t position);

// @name 文本_取长度W
// @description 返回 UTF-16LE 字节集的代码单元数量。
// @return_type 整数型
// @param_name data Unicode 字节集
// @param_type data 字节集
// @param data Unicode 字节集
std::int32_t ExtSupport1TextLengthWide(const std::vector<std::uint8_t> &data);

// @name 文本_是否UTF8_汇编
// @description 判断字节集是否为合法 UTF-8 序列。
// @return_type 逻辑型
// @param_name data 待判断字节集
// @param_type data 字节集
// @param data 待判断字节集
bool ExtSupport1TextIsUtf8(const std::vector<std::uint8_t> &data);

// @name 文本_取出文本中汉字
// @description 仅保留 CJK 汉字，删除其他字符。
// @return_type 文本型
// @param_name text 字符串
// @param_type text 文本型
// @param text 字符串
std::string ExtSupport1TextExtractChinese(const std::string &text);

// @name 文本_均分文本1
// @description 按指定的 Unicode 字符数插入换行符。
// @return_type 文本型
// @param_name text 源文本
// @param_type text 文本型
// @param text 欲均分的文本
// @param_name width 每行文本长度
// @param_type width 整数型
// @param width 每行文本长度
std::string ExtSupport1TextWrapFixed(const std::string &text, std::int32_t width);

// @name 文本_取随机数字
// @description 生成指定长度的随机数字；parity 为 1 取奇数，为 2 取偶数。
// @return_type 文本型
// @param_name count 字符数
// @param_type count 整数型
// @param count 字符数
// @param_name parity 单双选择
// @param_type parity 整数型
// @param parity 单双选择，默认为 0 不限
std::string ExtSupport1TextRandomDigits(std::int32_t count, std::int32_t parity = 0);

// @name 文本_取随机字母
// @description 生成指定长度的随机 ASCII 字母；letter_type 为 1 大写、2 小写。
// @return_type 文本型
// @param_name count 要取的字符数
// @param_type count 整数型
// @param count 要取的字符数
// @param_name letter_type 字母类型
// @param_type letter_type 整数型
// @param letter_type 字母类型，默认为 0 混合
std::string ExtSupport1TextRandomLetters(std::int32_t count, std::int32_t letter_type = 0);

// @name 文本_取随机字符
// @description 生成指定长度的可打印 ASCII 随机字符。
// @return_type 文本型
// @param_name count 要取的字符数
// @param_type count 整数型
// @param count 要取的字符数
// @param_name mode 获取模式
// @param_type mode 整数型
// @param mode 获取模式，默认为 0
std::string ExtSupport1TextRandomChars(std::int32_t count, std::int32_t mode = 0);

// @name 文本_取随机范围数字
// @description 返回指定闭区间内的随机整数文本。
// @return_type 文本型
// @param_name start 起始数
// @param_type start 整数型
// @param start 起始数
// @param_name end 结束数
// @param_type end 整数型
// @param end 结束数
// @param_name parity 单双选择
// @param_type parity 整数型
// @param parity 单双选择，默认为 0 不限
std::string ExtSupport1TextRandomRange(std::int32_t start, std::int32_t end,
                                  std::int32_t parity = 0);
