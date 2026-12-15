#include "ext_support_1_class_postdata.h"

#include "ext_support_1_class_internal.h"

#include <algorithm>

#pragma comment(lib, "kernel32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "psapi.lib")
#pragma comment(lib, "iphlpapi.lib")
#pragma comment(lib, "wininet.lib")
#pragma comment(lib, "winmm.lib")
#pragma comment(lib, "rasapi32.lib")
#pragma comment(lib, "pdh.lib")
#pragma comment(lib, "powrprof.lib")
#pragma comment(lib, "version.lib")
#pragma comment(lib, "comctl32.lib")

namespace {

struct State {
    std::vector<std::pair<std::string, std::string>> items;
};

std::string BuildPairs(const State &state, bool encode, std::string_view separator,
                       std::string_view assignment, bool header_style) {
    std::string result;
    for (const auto &item : state.items) {
        if (!result.empty()) {
            result.append(separator);
        }
        const std::string value = encode ? ext_support_1::UrlEncode(item.second) : item.second;
        if (header_style) {
            result += item.first;
            result.append(": ");
            result += value;
        } else {
            result += item.first;
            result.append(assignment);
            result += value;
        }
    }
    return result;
}

std::vector<std::pair<std::string, std::string>> ParsePairs(const std::string &text, bool decode) {
    std::vector<std::pair<std::string, std::string>> result;
    std::size_t start = 0;
    while (start < text.size()) {
        const std::size_t end = text.find('&', start);
        const std::string part = text.substr(start, end == std::string::npos ? std::string::npos : end - start);
        const std::size_t equal = part.find('=');
        if (equal != std::string::npos) {
            const std::string key = ext_support_1::UrlDecode(part.substr(0, equal));
            const std::string value = decode ? ext_support_1::UrlDecode(part.substr(equal + 1))
                                            : part.substr(equal + 1);
            result.emplace_back(key, value);
        }
        if (end == std::string::npos) {
            break;
        }
        start = end + 1;
    }
    return result;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1PostDataHandle ExtSupport1PostDataCreate() {
    return Table().Create();
}

bool ExtSupport1PostDataRelease(ExtSupport1PostDataHandle self) {
    return Table().Release(self);
}

// @class 类_POST数据类
// @method 获取JSON文本
std::string ExtSupport1PostDataM01(ExtSupport1PostDataHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    std::string result = "{";
    for (std::size_t index = 0; index < state->items.size(); ++index) {
        if (index != 0) {
            result += ",";
        }
        result += "\"" + ext_support_1::JsonEscape(state->items[index].first) + "\":\"" +
                  ext_support_1::JsonEscape(state->items[index].second) + "\"";
    }
    return result + "}";
}

// @class 类_POST数据类
// @method 获取Key数组
void ExtSupport1PostDataM02(ExtSupport1PostDataHandle self, std::vector<std::string> & p1) {
    (void)self;
    (void)p1;
    p1.clear();
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    for (const auto &item : state->items) {
        p1.push_back(item.first);
    }
}

// @class 类_POST数据类
// @method 获取Post数据
std::string ExtSupport1PostDataM03(ExtSupport1PostDataHandle self, bool p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    return BuildPairs(*state, p1, "&", "=", false);
}

// @class 类_POST数据类
// @method 获取Value数组
void ExtSupport1PostDataM04(ExtSupport1PostDataHandle self, std::vector<std::string> & p1) {
    (void)self;
    (void)p1;
    p1.clear();
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    for (const auto &item : state->items) {
        p1.push_back(item.second);
    }
}

// @class 类_POST数据类
// @method 获取协议头数据
std::string ExtSupport1PostDataM05(ExtSupport1PostDataHandle self, bool p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    return BuildPairs(*state, p1, "\r\n", ": ", true);
}

// @class 类_POST数据类
// @method 清空
void ExtSupport1PostDataM06(ExtSupport1PostDataHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (state) {
        state->items.clear();
    }
}

// @class 类_POST数据类
// @method 取值
std::string ExtSupport1PostDataM07(ExtSupport1PostDataHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    for (const auto &item : state->items) {
        if (item.first == p1) {
            return item.second;
        }
    }
    return {};
}

// @class 类_POST数据类
// @method 删除
void ExtSupport1PostDataM08(ExtSupport1PostDataHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    auto &items = state->items;
    items.erase(std::remove_if(items.begin(), items.end(),
                               [&](const auto &entry) { return entry.first == p1; }),
                items.end());
}

// @class 类_POST数据类
// @method 添加
void ExtSupport1PostDataM09(ExtSupport1PostDataHandle self, const std::string & p1, const std::string & p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    for (auto &item : state->items) {
        if (item.first == p1) {
            item.second = p3 ? ext_support_1::UrlEncode(p2) : p2;
            return;
        }
    }
    state->items.emplace_back(p1, p3 ? ext_support_1::UrlEncode(p2) : p2);
}

// @class 类_POST数据类
// @method 添加_批量
void ExtSupport1PostDataM10(ExtSupport1PostDataHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    for (const auto &item : ParsePairs(p1, p2)) {
        state->items.push_back(item);
    }
}

// @class 类_POST数据类
// @method 置值
void ExtSupport1PostDataM11(ExtSupport1PostDataHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    for (auto &item : state->items) {
        if (item.first == p1) {
            item.second = p2;
            return;
        }
    }
    state->items.emplace_back(p1, p2);
}
