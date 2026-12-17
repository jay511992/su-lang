#pragma once
#include "ext_support_1_types.h"

// @name 编码_BASE64编码
// @description 使用标准 Base64 字母表编码字节集，不插入换行。
// @return_type 文本型
// @param_name data 待编码数据
// @param_type data 字节集
// @param data 待编码数据
std::string ExtSupport1Base64Encode(const std::vector<std::uint8_t> &data);

// @name 编码_BASE64解码
// @description 解码标准 Base64 文本；忽略空白和非法字符，遇到填充符停止，空输入返回空字节集。
// @return_type 字节集
// @param_name text 编码文本
// @param_type text 文本型
// @param text 编码文本
// @param_name trim_right 是否去除右侧空白
// @param_type trim_right 逻辑型
// @param trim_right 是否去除右侧空白，默认为假
std::vector<std::uint8_t> ExtSupport1Base64Decode(const std::string &text, bool trim_right = false);

// @name 编码_URL编码
// @description 对文本做百分号编码；keep_alnum 为真时保留字母、数字和 -._~，为假时字母数字也会编码。
// @return_type 文本型
// @param_name text 欲编码的文本
// @param_type text 文本型
// @param text 欲编码的文本
// @param_name keep_alnum 是否保留字母数字
// @param_type keep_alnum 逻辑型
// @param keep_alnum 是否保留字母数字，默认为假
// @param_name utf8 是否按 UTF-8 编码
// @param_type utf8 逻辑型
// @param utf8 是否按 UTF-8 编码，默认为假并使用 UTF-8 文本字节
std::string ExtSupport1UrlEncode(const std::string &text, bool keep_alnum = false, bool utf8 = false);

// @name 编码_URL解码
// @description 解码百分号编码；加号按空格处理，非法转义保持原样。
// @return_type 文本型
// @param_name text URL 文本
// @param_type text 文本型
// @param text URL 文本
// @param_name utf8 是否按 UTF-8 输出
// @param_type utf8 逻辑型
// @param utf8 是否按 UTF-8 输出，默认为假
std::string ExtSupport1UrlDecode(const std::string &text, bool utf8 = false);

// @name 编码_UTF8编码
// @description 返回文本的 UTF-8 字节集。
// @return_type 字节集
// @param_name text 文本数据
// @param_type text 文本型
// @param text 文本数据
// @param_name wide 宽文本数据
// @param_type wide 字节集
// @param wide 宽文本数据，默认为空
std::vector<std::uint8_t> ExtSupport1Utf8Encode(const std::string &text = "",
                                          const std::vector<std::uint8_t> &wide = {});

// @name 编码_UTF8解码
// @description 将 UTF-8 字节集解码为文本；非法序列替换为 U+FFFD。
// @return_type 字节集
// @param_name data UTF-8 数据
// @param_type data 字节集
// @param data UTF-8 数据
// @param_name text_data 输出文本
// @param_type text_data 文本型
// @param text_data 参考返回文本数据
std::vector<std::uint8_t> ExtSupport1Utf8Decode(const std::vector<std::uint8_t> &data,
                                           std::string text_data = "");

// @name 编码_Utf8到Unicode
// @description 将 UTF-8 字节集转换为 UTF-16LE 字节集。
// @return_type 字节集
// @param_name data UTF-8 字节集
// @param_type data 字节集
// @param data UTF-8 字节集
std::vector<std::uint8_t> ExtSupport1Utf8ToUnicode(const std::vector<std::uint8_t> &data);

// @name 编码_Unicode到Utf8
// @description 将 UTF-16LE 字节集转换为 UTF-8 字节集。
// @return_type 字节集
// @param_name data Unicode 字节集
// @param_type data 字节集
// @param data Unicode 字节集
std::vector<std::uint8_t> ExtSupport1UnicodeToUtf8(const std::vector<std::uint8_t> &data);

// @name 编码_Ansi到Unicode
// @description 将文本转换为 UTF-16LE 字节集；非标准为真时不写 BOM，否则同样不写 BOM。
// @return_type 字节集
// @param_name text Ansi 文本
// @param_type text 文本型
// @param text Ansi 文本
// @param_name non_standard 是否使用非标准编码
// @param_type non_standard 逻辑型
// @param non_standard 是否使用非标准编码，默认为假
std::vector<std::uint8_t> ExtSupport1AnsiToUnicode(const std::string &text, bool non_standard = false);

// @name 编码_Unicode到Ansi
// @description 将 UTF-16LE 字节集转换为文本。
// @return_type 文本型
// @param_name data Unicode 字节集
// @param_type data 字节集
// @param data Unicode 字节集
std::string ExtSupport1UnicodeToAnsi(const std::vector<std::uint8_t> &data);

// @name 编码_RC4加密
// @description 使用 RC4 流密码加密；密钥为空时返回原字节集。
// @return_type 字节集
// @param_name plain 明文
// @param_type plain 字节集
// @param plain 明文
// @param_name key 密钥
// @param_type key 文本型
// @param key 密钥
std::vector<std::uint8_t> ExtSupport1Rc4Encrypt(const std::vector<std::uint8_t> &plain,
                                           const std::string &key);

// @name 编码_RC4解密
// @description 使用 RC4 流密码解密，与加密使用相同算法。
// @return_type 字节集
// @param_name cipher 密文
// @param_type cipher 字节集
// @param cipher 密文
// @param_name key 密钥
// @param_type key 文本型
// @param key 密钥
std::vector<std::uint8_t> ExtSupport1Rc4Decrypt(const std::vector<std::uint8_t> &cipher,
                                           const std::string &key);

// @name 编码_八进制解码
// @description 解码 C 风格八进制转义（如 \101）和反斜杠转义，其他字符原样保留。
// @return_type 字节集
// @param_name text 欲解码的数据
// @param_type text 文本型
// @param text 欲解码的数据
std::vector<std::uint8_t> ExtSupport1OctalDecode(const std::string &text);

// @name 编码_Unicode转实体编号
// @description 将 UTF-8 文本按 Unicode 码点转换为 &#123; 或 &#123 形式的实体编号。
// @return_type 文本型
// @param_name data 欲转换的数据
// @param_type data 字节集
// @param data 欲转换的数据
// @param_name semicolon 是否以分号结尾
// @param_type semicolon 逻辑型
// @param semicolon 是否以分号结尾，默认为假
std::string ExtSupport1UnicodeEntityEncode(const std::vector<std::uint8_t> &data,
                                      bool semicolon = false);

// @name 编码_usc2到ansi
// @description 将 %uXXXX、\uXXXX 或 U+XXXX 形式的转义转换为文本。
// @return_type 文本型
// @param_name text 欲转换的文本
// @param_type text 文本型
// @param text 欲转换的文本
std::string ExtSupport1Usc2ToAnsi(const std::string &text);

// @name 编码_ansi到usc2
// @description 将文本按 Unicode 码点转换为 %uXXXX 形式。
// @return_type 文本型
// @param_name text 欲转换的文本
// @param_type text 文本型
// @param text 欲转换的文本
// @param_name keep_brackets 是否不转换括号
// @param_type keep_brackets 逻辑型
// @param keep_brackets 是否不转换括号，默认为假
// @param_name keep_symbols 是否不转换标点
// @param_type keep_symbols 逻辑型
// @param keep_symbols 是否不转换标点，默认为假
// @param_name prefix 前缀
// @param_type prefix 文本型
// @param prefix 前缀，默认为 %u
std::string ExtSupport1AnsiToUsc2(const std::string &text, bool keep_brackets = false,
                             bool keep_symbols = false, const std::string &prefix = "%u");

// @name 编码_Ansi到Utf8
// @description 将本地 ANSI 文本转换为 UTF-8 字节集。
// @return_type 字节集
// @param_name text Ansi 文本
// @param_type text 文本型
// @param text Ansi 文本
std::vector<std::uint8_t> ExtSupport1AnsiToUtf8(const std::string &text);

// @name 编码_Ansi到Utf8_对象
// @description 将本地 ANSI 文本转换为 UTF-8 字节集。
// @return_type 字节集
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
std::vector<std::uint8_t> ExtSupport1AnsiToUtf8Object(const std::string &text);

// @name 编码_Ansi到Utf8_无BOM文件
// @description 将 ANSI 文本转换为 UTF-8 并写入文件，不写 BOM。
// @return_type 逻辑型
// @param_name text 文本
// @param_type text 文本型
// @param text 文本
// @param_name path 保存路径
// @param_type path 文本型
// @param path 保存路径
bool ExtSupport1AnsiToUtf8File(const std::string &text, const std::string &path);

// @name 编码_utf8到gb2312
// @description 将 UTF-8 文本转换为 GB2312/GBK 文本。
// @return_type 文本型
// @param_name text 欲转换的源码
// @param_type text 文本型
// @param text 欲转换的源码
std::string ExtSupport1Utf8ToGbk(const std::string &text);

// @name 编码_gb2312到utf8
// @description 将 GB2312/GBK 文本转换为 UTF-8 文本。
// @return_type 文本型
// @param_name text 欲转换的源码
// @param_type text 文本型
// @param text 欲转换的源码
std::string ExtSupport1GbkToUtf8(const std::string &text);

// @name 编码_Utf8到Ansi
// @description 将 UTF-8 字节集转换为本地 ANSI 文本。
// @return_type 文本型
// @param_name data UTF-8 字节集
// @param_type data 字节集
// @param data UTF-8 字节集
std::string ExtSupport1Utf8ToAnsiEx(const std::vector<std::uint8_t> &data);

// @name 编码_Utf8到Ansi_对象
// @description 将 UTF-8 字节集转换为本地 ANSI 文本。
// @return_type 文本型
// @param_name data UTF-8 字节集
// @param_type data 字节集
// @param data UTF-8 字节集
std::string ExtSupport1Utf8ToAnsiObject(const std::vector<std::uint8_t> &data);

// @name 编码_Ansi到ASCII_文本型
// @description 删除非 ASCII 字符，仅保留 0x00-0x7F 字节。
// @return_type 文本型
// @param_name text Ansi 文本
// @param_type text 文本型
// @param text Ansi 文本
std::string ExtSupport1AnsiToAscii(const std::string &text);

// @name 编码_ASCII到Unicode
// @description 将 ASCII 文本转换为 UTF-16LE 字节集。
// @return_type 字节集
// @param_name text ASCII 文本
// @param_type text 文本型
// @param text ASCII 文本
std::vector<std::uint8_t> ExtSupport1AsciiToUnicode(const std::string &text);

// @name 编码_Base64转图片
// @description 将 Base64 文本解码为图片字节集。
// @return_type 字节集
// @param_name text Base64 文本
// @param_type text 文本型
// @param text Base64 文本
std::vector<std::uint8_t> ExtSupport1Base64ToImage(const std::string &text);

// @name 编码_BASE64编码A
// @description 使用标准 Base64 编码字节集，返回 ASCII 字节集。
// @return_type 字节集
// @param_name data 欲转换的数据
// @param_type data 字节集
// @param data 欲转换的数据
// @param_name flags 保留参数
// @param_type flags 整数型
// @param flags 保留参数，默认为 0
std::vector<std::uint8_t> ExtSupport1Base64EncodeA(const std::vector<std::uint8_t> &data,
                                             std::int32_t flags = 0);

// @name 编码_BASE64解码A
// @description 解码 Base64 ASCII 字节集，返回原始字节集。
// @return_type 字节集
// @param_name data 欲转换的数据
// @param_type data 字节集
// @param data 欲转换的数据
// @param_name flags 保留参数
// @param_type flags 整数型
// @param flags 保留参数，默认为 0
std::vector<std::uint8_t> ExtSupport1Base64DecodeA(const std::vector<std::uint8_t> &data,
                                             std::int32_t flags = 0);

// @name 编码_URL编码_快速
// @description 对字节集做百分号编码，保留字母、数字和 -._~。
// @return_type 文本型
// @param_name data 数据
// @param_type data 字节集
// @param data 数据
// @param_name upper 十六进制是否大写
// @param_type upper 逻辑型
// @param upper 百分号十六进制是否大写，默认为真
std::string ExtSupport1UrlEncodeFast(const std::vector<std::uint8_t> &data,
                                bool upper = true);

// @name 编码_URL解码_快速
// @description 解码百分号编码文本。
// @return_type 文本型
// @param_name text 解码文本
// @param_type text 文本型
// @param text 解码文本
// @param_name utf8 是否按 UTF-8 输出
// @param_type utf8 逻辑型
// @param utf8 是否按 UTF-8 输出，默认为真
// @param_name asm_mode 是否使用汇编模式
// @param_type asm_mode 逻辑型
// @param asm_mode 汇编模式开关，默认为假
std::string ExtSupport1UrlDecodeFast(const std::string &text, bool utf8 = true,
                                bool asm_mode = false);

// @name 编码_Unicode到usc2
// @description 将 UTF-16LE 字节集转换为 %uXXXX 形式。
// @return_type 文本型
// @param_name data Unicode 字节集
// @param_type data 字节集
// @param data Unicode 字节集
// @param_name keep_alnum 是否不转换字母和数字
// @param_type keep_alnum 逻辑型
// @param keep_alnum 是否不转换字母和数字，默认为假
// @param_name keep_symbols 是否不转换标点
// @param_type keep_symbols 逻辑型
// @param keep_symbols 是否不转换标点，默认为假
std::string ExtSupport1UnicodeToUsc2(const std::vector<std::uint8_t> &data,
                                bool keep_alnum = false, bool keep_symbols = false);

// @name 编码_usc2到Unicode
// @description 将 %uXXXX 转义文本转换为 UTF-16LE 字节集。
// @return_type 字节集
// @param_name text 欲转换的文本
// @param_type text 文本型
// @param text 欲转换的文本
std::vector<std::uint8_t> ExtSupport1Usc2ToUnicode(const std::string &text);

// @name 编码_繁体到简体
// @description 使用 Windows 字符映射将繁体中文转换为简体中文。
// @return_type 文本型
// @param_name text 繁体文本
// @param_type text 文本型
// @param text 繁体文本
std::string ExtSupport1TraditionalToSimplified(const std::string &text);

// @name 编码_简体到繁体
// @description 使用 Windows 字符映射将简体中文转换为繁体中文。
// @return_type 文本型
// @param_name text 简体文本
// @param_type text 文本型
// @param text 简体文本
std::string ExtSupport1SimplifiedToTraditional(const std::string &text);

// @name 编码_编码转换对象
// @description 在常见代码页之间转换字节集；编码名支持 UTF-8、GBK、GB2312、BIG5、ANSI。
// @return_type 字节集
// @param_name data 待转换数据
// @param_type data 字节集
// @param data 待转换数据
// @param_name from 转换前编码
// @param_type from 文本型
// @param from 转换前编码，默认为 ANSI
// @param_name to 转换后编码
// @param_type to 文本型
// @param to 转换后编码，默认为 UTF-8
// @param_name start 输出起始位置
// @param_type start 整数型
// @param start 转换后数据开始位置，默认为 0
std::vector<std::uint8_t> ExtSupport1ConvertEncoding(const std::vector<std::uint8_t> &data,
                                                const std::string &from = "",
                                                const std::string &to = "",
                                                std::int32_t start = 0);
