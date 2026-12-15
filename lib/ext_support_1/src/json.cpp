#include "ext_support_1_json.h"

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

// 「错误原因」可空引用参数省略时使用的静态接收变量。
std::string ExtSupport1JsonErrorSink;

namespace {

// ---------------------------------------------------------------------------
// JSON 值模型
// ---------------------------------------------------------------------------

struct JsonValue {
    enum class Kind { Undefined, Boolean, Number, Object, Array, String };

    Kind kind = Kind::Undefined;
    bool boolean = false;
    double number = 0;
    std::string text;
    std::vector<std::pair<std::string, JsonValue>> object;
    std::vector<JsonValue> array;

    static JsonValue MakeObject() {
        JsonValue value;
        value.kind = Kind::Object;
        return value;
    }

    static JsonValue MakeArray() {
        JsonValue value;
        value.kind = Kind::Array;
        return value;
    }

    static JsonValue MakeString(std::string value) {
        JsonValue result;
        result.kind = Kind::String;
        result.text = std::move(value);
        return result;
    }

    static JsonValue MakeNumber(double value) {
        JsonValue result;
        result.kind = Kind::Number;
        result.number = value;
        return result;
    }

    static JsonValue MakeBoolean(bool value) {
        JsonValue result;
        result.kind = Kind::Boolean;
        result.boolean = value;
        return result;
    }

    JsonValue *FindKey(const std::string &key) {
        if (kind != Kind::Object) {
            return nullptr;
        }
        for (auto &item : object) {
            if (item.first == key) {
                return &item.second;
            }
        }
        return nullptr;
    }

    const JsonValue *FindKey(const std::string &key) const {
        if (kind != Kind::Object) {
            return nullptr;
        }
        for (const auto &item : object) {
            if (item.first == key) {
                return &item.second;
            }
        }
        return nullptr;
    }

    JsonValue *At(std::size_t index) {
        if (kind != Kind::Array || index >= array.size()) {
            return nullptr;
        }
        return &array[index];
    }

    const JsonValue *At(std::size_t index) const {
        if (kind != Kind::Array || index >= array.size()) {
            return nullptr;
        }
        return &array[index];
    }
};

// ---------------------------------------------------------------------------
// 实例句柄表
// ---------------------------------------------------------------------------

std::recursive_mutex g_mutex;
std::map<ExtSupport1JsonHandle, std::shared_ptr<JsonValue>> g_instances;
ExtSupport1JsonHandle g_next_handle = 1;

std::shared_ptr<JsonValue> Lookup(ExtSupport1JsonHandle handle) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto found = g_instances.find(handle);
    return found == g_instances.end() ? nullptr : found->second;
}

ExtSupport1JsonHandle Attach(const std::shared_ptr<JsonValue> &value) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    if (!value) {
        return 0;
    }
    const ExtSupport1JsonHandle handle = g_next_handle++;
    g_instances.emplace(handle, value);
    return handle;
}

// ---------------------------------------------------------------------------
// UTF-8 与文本工具
// ---------------------------------------------------------------------------

void AppendUtf8(std::string &out, std::uint32_t code_point) {
    if (code_point <= 0x7F) {
        out += static_cast<char>(code_point);
    } else if (code_point <= 0x7FF) {
        out += static_cast<char>(0xC0 | (code_point >> 6));
        out += static_cast<char>(0x80 | (code_point & 0x3F));
    } else if (code_point <= 0xFFFF) {
        out += static_cast<char>(0xE0 | (code_point >> 12));
        out += static_cast<char>(0x80 | ((code_point >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (code_point & 0x3F));
    } else {
        out += static_cast<char>(0xF0 | (code_point >> 18));
        out += static_cast<char>(0x80 | ((code_point >> 12) & 0x3F));
        out += static_cast<char>(0x80 | ((code_point >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (code_point & 0x3F));
    }
}

std::string Escape(const std::string &value) {
    std::string out;
    out.reserve(value.size() + 8);
    for (unsigned char ch : value) {
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (ch < 0x20) {
                    char buffer[8];
                    std::snprintf(buffer, sizeof(buffer), "\\u%04x", ch);
                    out += buffer;
                } else {
                    out += static_cast<char>(ch);
                }
        }
    }
    return out;
}

std::string NumberText(double value) {
    if (!std::isfinite(value)) {
        return "0";
    }
    char buffer[64];
    const auto result = std::to_chars(buffer, buffer + sizeof(buffer), value,
                                      std::chars_format::general);
    if (result.ec != std::errc()) {
        return "0";
    }
    return std::string(buffer, result.ptr);
}

int HexValue(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

bool ReadHex4(const std::string &text, std::size_t &pos, std::uint32_t &code_point) {
    if (pos + 4 > text.size()) {
        return false;
    }
    code_point = 0;
    for (std::size_t index = 0; index < 4; ++index) {
        const int digit = HexValue(text[pos + index]);
        if (digit < 0) {
            return false;
        }
        code_point = (code_point << 4) | static_cast<std::uint32_t>(digit);
    }
    pos += 4;
    return true;
}

// ---------------------------------------------------------------------------
// JSON 解析与序列化
// ---------------------------------------------------------------------------

class JsonParser {
public:
    JsonParser(const std::string &text, std::string &error)
        : text_(text), error_(error) {}

    bool Parse(JsonValue &out) {
        SkipSpace();
        if (!ParseValue(out)) {
            return false;
        }
        SkipSpace();
        if (position_ != text_.size()) {
            return Fail("根节点之后存在多余内容", position_);
        }
        return true;
    }

private:
    const std::string &text_;
    std::string &error_;
    std::size_t position_ = 0;
    int depth_ = 0;

    bool Fail(const std::string &reason, std::size_t offset) {
        error_ = "位置 " + std::to_string(offset) + "：" + reason;
        return false;
    }

    void SkipSpace() {
        while (position_ < text_.size()) {
            const char ch = text_[position_];
            if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') {
                break;
            }
            ++position_;
        }
    }

    bool ParseValue(JsonValue &out) {
        if (depth_ > 128) {
            return Fail("JSON 嵌套层数超过上限", position_);
        }
        if (position_ >= text_.size()) {
            return Fail("缺少 JSON 值", position_);
        }
        const char ch = text_[position_];
        if (ch == '{') return ParseObject(out);
        if (ch == '[') return ParseArray(out);
        if (ch == '"') {
            std::string value;
            if (!ParseString(value)) return false;
            out = JsonValue::MakeString(std::move(value));
            return true;
        }
        if (ch == 't' || ch == 'f') return ParseBoolean(out);
        if (ch == 'n') return ParseNull(out);
        if (ch == '-' || (ch >= '0' && ch <= '9')) return ParseNumber(out);
        return Fail("无法识别的 JSON 值", position_);
    }

    bool ParseObject(JsonValue &out) {
        ++position_;  // '{'
        out = JsonValue::MakeObject();
        ++depth_;
        SkipSpace();
        if (position_ < text_.size() && text_[position_] == '}') {
            ++position_;
            --depth_;
            return true;
        }
        while (true) {
            SkipSpace();
            if (position_ >= text_.size() || text_[position_] != '"') {
                return Fail("对象属性名必须是双引号文本", position_);
            }
            std::string key;
            if (!ParseString(key)) return false;
            SkipSpace();
            if (position_ >= text_.size() || text_[position_] != ':') {
                return Fail("对象属性名之后缺少冒号", position_);
            }
            ++position_;
            SkipSpace();
            JsonValue value;
            if (!ParseValue(value)) return false;
            auto existing = out.FindKey(key);
            if (existing != nullptr) {
                *existing = std::move(value);
            } else {
                out.object.emplace_back(std::move(key), std::move(value));
            }
            SkipSpace();
            if (position_ >= text_.size()) {
                return Fail("对象缺少结束花括号", position_);
            }
            if (text_[position_] == '}') {
                ++position_;
                --depth_;
                return true;
            }
            if (text_[position_] != ',') {
                return Fail("对象成员之间缺少逗号", position_);
            }
            ++position_;
        }
    }

    bool ParseArray(JsonValue &out) {
        ++position_;  // '['
        out = JsonValue::MakeArray();
        ++depth_;
        SkipSpace();
        if (position_ < text_.size() && text_[position_] == ']') {
            ++position_;
            --depth_;
            return true;
        }
        while (true) {
            SkipSpace();
            JsonValue value;
            if (!ParseValue(value)) return false;
            out.array.push_back(std::move(value));
            SkipSpace();
            if (position_ >= text_.size()) {
                return Fail("数组缺少结束方括号", position_);
            }
            if (text_[position_] == ']') {
                ++position_;
                --depth_;
                return true;
            }
            if (text_[position_] != ',') {
                return Fail("数组成员之间缺少逗号", position_);
            }
            ++position_;
        }
    }

    bool ParseString(std::string &out) {
        ++position_;  // '"'
        while (position_ < text_.size()) {
            const unsigned char ch = static_cast<unsigned char>(text_[position_]);
            if (ch == '"') {
                ++position_;
                return true;
            }
            if (ch == '\\') {
                ++position_;
                if (position_ >= text_.size()) {
                    return Fail("字符串转义未结束", position_);
                }
                const char escaped = text_[position_++];
                switch (escaped) {
                    case '"': out += '"'; break;
                    case '\\': out += '\\'; break;
                    case '/': out += '/'; break;
                    case 'b': out += '\b'; break;
                    case 'f': out += '\f'; break;
                    case 'n': out += '\n'; break;
                    case 'r': out += '\r'; break;
                    case 't': out += '\t'; break;
                    case 'u': {
                        std::uint32_t code_point = 0;
                        if (!ReadHex4(text_, position_, code_point)) {
                            return Fail("Unicode 转义格式错误", position_);
                        }
                        if (code_point >= 0xD800 && code_point <= 0xDBFF
                            && position_ + 2 <= text_.size()
                            && text_[position_] == '\\' && text_[position_ + 1] == 'u') {
                            const std::size_t saved = position_;
                            position_ += 2;
                            std::uint32_t low = 0;
                            if (ReadHex4(text_, position_, low)
                                && low >= 0xDC00 && low <= 0xDFFF) {
                                code_point = 0x10000
                                    + ((code_point - 0xD800) << 10)
                                    + (low - 0xDC00);
                            } else {
                                position_ = saved;
                                code_point = 0xFFFD;
                            }
                        } else if (code_point >= 0xD800 && code_point <= 0xDFFF) {
                            code_point = 0xFFFD;
                        }
                        AppendUtf8(out, code_point);
                        break;
                    }
                    default:
                        return Fail("不支持的字符串转义", position_ - 1);
                }
                continue;
            }
            if (ch < 0x20) {
                return Fail("字符串中存在未转义的控制字符", position_);
            }
            out += static_cast<char>(ch);
            ++position_;
        }
        return Fail("字符串缺少结束引号", position_);
    }

    bool ParseBoolean(JsonValue &out) {
        const std::size_t start = position_;
        if (text_.compare(position_, 4, "true") == 0) {
            position_ += 4;
            out = JsonValue::MakeBoolean(true);
            return true;
        }
        if (text_.compare(position_, 5, "false") == 0) {
            position_ += 5;
            out = JsonValue::MakeBoolean(false);
            return true;
        }
        return Fail("布尔值格式错误", start);
    }

    bool ParseNull(JsonValue &out) {
        if (text_.compare(position_, 4, "null") == 0) {
            position_ += 4;
            out = JsonValue{};
            return true;
        }
        return Fail("null 格式错误", position_);
    }

    bool ParseNumber(JsonValue &out) {
        const std::size_t start = position_;
        if (position_ < text_.size() && text_[position_] == '-') ++position_;
        if (position_ >= text_.size()) return Fail("数值格式错误", start);
        if (text_[position_] == '0') {
            ++position_;
        } else if (text_[position_] >= '1' && text_[position_] <= '9') {
            while (position_ < text_.size() && text_[position_] >= '0'
                   && text_[position_] <= '9') {
                ++position_;
            }
        } else {
            return Fail("数值格式错误", start);
        }
        if (position_ < text_.size() && text_[position_] == '.') {
            ++position_;
            if (position_ >= text_.size() || text_[position_] < '0'
                || text_[position_] > '9') {
                return Fail("小数部分格式错误", position_);
            }
            while (position_ < text_.size() && text_[position_] >= '0'
                   && text_[position_] <= '9') {
                ++position_;
            }
        }
        if (position_ < text_.size() && (text_[position_] == 'e' || text_[position_] == 'E')) {
            ++position_;
            if (position_ < text_.size() && (text_[position_] == '+' || text_[position_] == '-')) {
                ++position_;
            }
            if (position_ >= text_.size() || text_[position_] < '0'
                || text_[position_] > '9') {
                return Fail("指数部分格式错误", position_);
            }
            while (position_ < text_.size() && text_[position_] >= '0'
                   && text_[position_] <= '9') {
                ++position_;
            }
        }
        const std::string literal = text_.substr(start, position_ - start);
        double value = 0;
        const auto result = std::from_chars(literal.data(), literal.data() + literal.size(), value);
        if (result.ec != std::errc()) {
            return Fail("数值无法表示", start);
        }
        out = JsonValue::MakeNumber(value);
        return true;
    }
};

std::string Dump(const JsonValue &value) {
    switch (value.kind) {
        case JsonValue::Kind::Undefined:
            return "null";
        case JsonValue::Kind::Boolean:
            return value.boolean ? "true" : "false";
        case JsonValue::Kind::Number:
            return NumberText(value.number);
        case JsonValue::Kind::String:
            return "\"" + Escape(value.text) + "\"";
        case JsonValue::Kind::Object: {
            std::string out = "{";
            for (std::size_t index = 0; index < value.object.size(); ++index) {
                if (index) out += ",";
                out += "\"" + Escape(value.object[index].first) + "\":";
                out += Dump(value.object[index].second);
            }
            out += "}";
            return out;
        }
        case JsonValue::Kind::Array: {
            std::string out = "[";
            for (std::size_t index = 0; index < value.array.size(); ++index) {
                if (index) out += ",";
                out += Dump(value.array[index]);
            }
            out += "]";
            return out;
        }
    }
    return "null";
}

std::string ToText(const JsonValue &value, bool as_object) {
    if (as_object || value.kind == JsonValue::Kind::Object
        || value.kind == JsonValue::Kind::Array) {
        return Dump(value);
    }
    switch (value.kind) {
        case JsonValue::Kind::String: return value.text;
        case JsonValue::Kind::Number: return NumberText(value.number);
        case JsonValue::Kind::Boolean: return value.boolean ? "true" : "false";
        default: return "";
    }
}

int TypeCode(const JsonValue &value) {
    switch (value.kind) {
        case JsonValue::Kind::Undefined: return 0;
        case JsonValue::Kind::Boolean: return 1;
        case JsonValue::Kind::Number: return 2;
        case JsonValue::Kind::Object: return 4;
        case JsonValue::Kind::Array: return 5;
        case JsonValue::Kind::String: return 6;
    }
    return -1;
}

bool ParseLoose(const std::string &text, JsonValue &out, std::string &error) {
    return JsonParser(text, error).Parse(out);
}

JsonValue ValueFromText(const std::string &text, bool as_object) {
    if (as_object) {
        JsonValue parsed;
        std::string error;
        if (ParseLoose(text, parsed, error)
            && (parsed.kind == JsonValue::Kind::Object
                || parsed.kind == JsonValue::Kind::Array)) {
            return parsed;
        }
    }
    return JsonValue::MakeString(text);
}

// ---------------------------------------------------------------------------
// 属性路径：支持 . / 分隔符、[索引] 与纯数字数组下标
// ---------------------------------------------------------------------------

struct PathSegment {
    bool is_index = false;
    std::string key;
    std::size_t index = 0;
};

bool AllDigits(const std::string &value) {
    return !value.empty()
        && std::all_of(value.begin(), value.end(),
                       [](char ch) { return ch >= '0' && ch <= '9'; });
}

std::vector<PathSegment> ParsePath(const std::string &path) {
    std::vector<PathSegment> segments;
    std::string buffer;
    auto flush = [&]() {
        if (buffer.empty()) return;
        PathSegment segment;
        if (AllDigits(buffer)) {
            segment.is_index = true;
            segment.index = static_cast<std::size_t>(std::stoull(buffer));
        } else {
            segment.key = buffer;
        }
        segments.push_back(std::move(segment));
        buffer.clear();
    };
    for (std::size_t index = 0; index < path.size(); ++index) {
        const char ch = path[index];
        if (ch == '.' || ch == '/') {
            flush();
            continue;
        }
        if (ch == '[') {
            flush();
            std::string digits;
            ++index;
            while (index < path.size() && path[index] >= '0' && path[index] <= '9') {
                digits += path[index++];
            }
            if (index >= path.size() || path[index] != ']' || digits.empty()) {
                // 非法路径不产生有效段，解析结果为空会让调用方按“当前节点”处理，
                // 因此用一个不可能匹配的对象键占位。
                segments.push_back(PathSegment{false, std::string("\x01invalid"), 0});
                return segments;
            }
            segments.push_back(PathSegment{true, "", static_cast<std::size_t>(std::stoull(digits))});
            continue;
        }
        buffer += ch;
    }
    flush();
    return segments;
}

JsonValue *Resolve(JsonValue &root, const std::string &path) {
    JsonValue *current = &root;
    for (const auto &segment : ParsePath(path)) {
        if (current == nullptr) return nullptr;
        current = segment.is_index ? current->At(segment.index)
                                   : current->FindKey(segment.key);
    }
    return current;
}

JsonValue *EnsurePath(JsonValue &root, const std::string &path) {
    const auto segments = ParsePath(path);
    if (segments.empty()) {
        return &root;
    }
    JsonValue *current = &root;
    for (const auto &segment : segments) {
        if (segment.is_index) {
            if (current->kind == JsonValue::Kind::Undefined) {
                *current = JsonValue::MakeArray();
            }
            if (current->kind != JsonValue::Kind::Array) {
                return nullptr;
            }
            while (current->array.size() <= segment.index) {
                current->array.push_back(JsonValue{});
            }
            current = &current->array[segment.index];
        } else {
            if (current->kind == JsonValue::Kind::Undefined) {
                *current = JsonValue::MakeObject();
            }
            if (current->kind != JsonValue::Kind::Object) {
                return nullptr;
            }
            JsonValue *child = current->FindKey(segment.key);
            if (child == nullptr) {
                current->object.emplace_back(segment.key, JsonValue{});
                child = &current->object.back().second;
            }
            current = child;
        }
    }
    return current;
}

bool DeletePath(JsonValue &root, const std::string &path) {
    const auto segments = ParsePath(path);
    if (segments.empty()) {
        return false;
    }
    JsonValue *parent = &root;
    for (std::size_t index = 0; index + 1 < segments.size(); ++index) {
        const auto &segment = segments[index];
        parent = segment.is_index ? parent->At(segment.index)
                                  : parent->FindKey(segment.key);
        if (parent == nullptr) return false;
    }
    const auto &last = segments.back();
    if (last.is_index) {
        if (parent->kind != JsonValue::Kind::Array || last.index >= parent->array.size()) {
            return false;
        }
        parent->array.erase(parent->array.begin() + static_cast<std::ptrdiff_t>(last.index));
        return true;
    }
    if (parent->kind != JsonValue::Kind::Object) {
        return false;
    }
    auto &items = parent->object;
    auto found = std::find_if(items.begin(), items.end(),
                              [&](const auto &item) { return item.first == last.key; });
    if (found == items.end()) {
        return false;
    }
    items.erase(found);
    return true;
}

void CollectValues(const JsonValue &value, std::vector<std::string> &out, bool recursive) {
    if (value.kind == JsonValue::Kind::Object) {
        for (const auto &item : value.object) {
            out.push_back(ToText(item.second, false));
            if (recursive) CollectValues(item.second, out, true);
        }
    } else if (value.kind == JsonValue::Kind::Array) {
        for (const auto &item : value.array) {
            out.push_back(ToText(item, false));
            if (recursive) CollectValues(item, out, true);
        }
    }
}

// 别名构造：返回指向子节点、但与父实例共享所有权的句柄。
ExtSupport1JsonHandle AttachChild(const std::shared_ptr<JsonValue> &owner, JsonValue *child) {
    if (!owner || !child) return 0;
    return Attach(std::shared_ptr<JsonValue>(owner, child));
}

}  // namespace

// ---------------------------------------------------------------------------
// 导出命令
// ---------------------------------------------------------------------------

ExtSupport1JsonHandle ExtSupport1JsonCreate() {
    return Attach(std::make_shared<JsonValue>(JsonValue::MakeObject()));
}

bool ExtSupport1JsonRelease(ExtSupport1JsonHandle self) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    return g_instances.erase(self) > 0;
}

std::int32_t ExtSupport1JsonMemberCount(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return -1;
    JsonValue *node = Resolve(*owner, property);
    if (node == nullptr || node->kind != JsonValue::Kind::Array) return -1;
    return static_cast<std::int32_t>(node->array.size());
}

bool ExtSupport1JsonAddMember(ExtSupport1JsonHandle self, const std::string &value,
                         const std::string &property, bool as_object, bool at_beginning) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return false;
    JsonValue *node = Resolve(*owner, property);
    if (node == nullptr) return false;
    if (node->kind == JsonValue::Kind::Undefined) *node = JsonValue::MakeArray();
    if (node->kind != JsonValue::Kind::Array) return false;
    JsonValue member = ValueFromText(value, as_object);
    if (at_beginning) {
        node->array.insert(node->array.begin(), std::move(member));
    } else {
        node->array.push_back(std::move(member));
    }
    return true;
}

bool ExtSupport1JsonParse(ExtSupport1JsonHandle self, const std::string &text, bool as_object,
                     std::string &error_reason) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) {
        error_reason = "对象句柄无效";
        return false;
    }
    JsonValue parsed;
    error_reason.clear();
    if (!ParseLoose(text, parsed, error_reason)) {
        return false;
    }
    if (as_object && parsed.kind != JsonValue::Kind::Object) {
        error_reason = "为对象为真时根节点必须是 JSON 对象";
        return false;
    }
    *owner = std::move(parsed);
    return true;
}

bool ExtSupport1JsonClear(ExtSupport1JsonHandle self) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return false;
    *owner = JsonValue::MakeObject();
    return true;
}

ExtSupport1JsonHandle ExtSupport1JsonGetMember(ExtSupport1JsonHandle self, std::int32_t index,
                                     const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner || index < 0) return 0;
    JsonValue *node = Resolve(*owner, property);
    if (node == nullptr || node->kind != JsonValue::Kind::Array) return 0;
    return AttachChild(owner, node->At(static_cast<std::size_t>(index)));
}

std::string ExtSupport1JsonGetMemberText(ExtSupport1JsonHandle self, std::int32_t index,
                                    const std::string &property, bool as_object) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner || index < 0) return "";
    JsonValue *node = Resolve(*owner, property);
    if (node == nullptr || node->kind != JsonValue::Kind::Array) return "";
    const JsonValue *member = node->At(static_cast<std::size_t>(index));
    return member == nullptr ? "" : ToText(*member, as_object);
}

ExtSupport1JsonHandle ExtSupport1JsonGetObject(ExtSupport1JsonHandle self) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    return Attach(Lookup(self));
}

std::int32_t ExtSupport1JsonGetType(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return -1;
    const JsonValue *node = Resolve(*owner, property);
    return node == nullptr ? -1 : TypeCode(*node);
}

ExtSupport1JsonHandle ExtSupport1JsonGetAttribute(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return 0;
    return AttachChild(owner, Resolve(*owner, property));
}

std::string ExtSupport1JsonGetAttributeObject(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return "";
    const JsonValue *node = Resolve(*owner, property);
    return node == nullptr ? "" : Dump(*node);
}

double ExtSupport1JsonGetAttributeNumber(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return 0;
    const JsonValue *node = Resolve(*owner, property);
    return node != nullptr && node->kind == JsonValue::Kind::Number ? node->number : 0;
}

std::string ExtSupport1JsonGetDataText(ExtSupport1JsonHandle self) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    return owner ? Dump(*owner) : "";
}

std::int32_t ExtSupport1JsonGetAllAttributeNames(ExtSupport1JsonHandle self,
                                            std::vector<std::string> &names,
                                            const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    names.clear();
    auto owner = Lookup(self);
    if (!owner) return -1;
    const JsonValue *node = Resolve(*owner, property);
    if (node == nullptr || node->kind != JsonValue::Kind::Object) return -1;
    for (const auto &item : node->object) names.push_back(item.first);
    return static_cast<std::int32_t>(names.size());
}

std::int32_t ExtSupport1JsonGetAllAttributeValues(ExtSupport1JsonHandle self,
                                             std::vector<std::string> &values,
                                             const std::string &property, bool recursive) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    values.clear();
    auto owner = Lookup(self);
    if (!owner) return -1;
    const JsonValue *node = Resolve(*owner, property);
    if (node == nullptr) return -1;
    CollectValues(*node, values, recursive);
    return static_cast<std::int32_t>(values.size());
}

std::string ExtSupport1JsonGetCommonAttribute(ExtSupport1JsonHandle self,
                                         const std::string &property, bool as_object) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return "";
    const JsonValue *node = Resolve(*owner, property);
    return node == nullptr ? "" : ToText(*node, as_object);
}

bool ExtSupport1JsonDeleteMember(ExtSupport1JsonHandle self, std::int32_t index,
                            const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner || index < 0) return false;
    JsonValue *node = Resolve(*owner, property);
    if (node == nullptr || node->kind != JsonValue::Kind::Array) return false;
    const auto position = static_cast<std::size_t>(index);
    if (position >= node->array.size()) return false;
    node->array.erase(node->array.begin() + static_cast<std::ptrdiff_t>(position));
    return true;
}

bool ExtSupport1JsonDeleteAttribute(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    return owner ? DeletePath(*owner, property) : false;
}

bool ExtSupport1JsonHasAttribute(ExtSupport1JsonHandle self, const std::string &property) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    return owner && Resolve(*owner, property) != nullptr;
}

bool ExtSupport1JsonSetMember(ExtSupport1JsonHandle self, std::int32_t index,
                         const std::string &property, const std::string &value,
                         bool as_object) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner || index < 0) return false;
    JsonValue *node = Resolve(*owner, property);
    if (node == nullptr || node->kind != JsonValue::Kind::Array) return false;
    const auto position = static_cast<std::size_t>(index);
    if (position >= node->array.size()) return false;
    node->array[position] = ValueFromText(value, as_object);
    return true;
}

bool ExtSupport1JsonSetAttribute(ExtSupport1JsonHandle self, const std::string &property,
                            const std::string &value, bool as_object) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return false;
    JsonValue *node = EnsurePath(*owner, property);
    if (node == nullptr) return false;
    *node = ValueFromText(value, as_object);
    return true;
}

bool ExtSupport1JsonSetAttributeObject(ExtSupport1JsonHandle self, const std::string &property,
                                  const std::string &value) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return false;
    JsonValue *node = EnsurePath(*owner, property);
    if (node == nullptr) return false;
    *node = ValueFromText(value, true);
    return true;
}

bool ExtSupport1JsonSetAttributeNumber(ExtSupport1JsonHandle self, const std::string &property,
                                  double number) {
    std::lock_guard<std::recursive_mutex> guard(g_mutex);
    auto owner = Lookup(self);
    if (!owner) return false;
    JsonValue *node = EnsurePath(*owner, property);
    if (node == nullptr) return false;
    *node = JsonValue::MakeNumber(number);
    return true;
}
