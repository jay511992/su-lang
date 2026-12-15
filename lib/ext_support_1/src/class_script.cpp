#include "ext_support_1_class_script.h"

#include "ext_support_1_class_internal.h"

#include <cmath>
#include <cctype>
#include <cstdio>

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
    std::string error;
    std::int32_t timeout = 0;
    std::int32_t language = 0;
};

struct Parser {
    const std::string &text;
    std::size_t position = 0;
    bool failed = false;

    void Skip() {
        while (position < text.size() && std::isspace(static_cast<unsigned char>(text[position]))) {
            ++position;
        }
    }

    double Factor() {
        Skip();
        if (position >= text.size()) {
            failed = true;
            return 0;
        }
        if (text[position] == '(') {
            ++position;
            const double value = Expression();
            Skip();
            if (position < text.size() && text[position] == ')') {
                ++position;
            } else {
                failed = true;
            }
            return value;
        }
        if (text[position] == '+' || text[position] == '-') {
            const int sign = text[position] == '-' ? -1 : 1;
            ++position;
            return sign * Factor();
        }
        const std::size_t start = position;
        while (position < text.size() &&
               (std::isdigit(static_cast<unsigned char>(text[position])) || text[position] == '.')) {
            ++position;
        }
        if (start == position) {
            failed = true;
            return 0;
        }
        return std::stod(text.substr(start, position - start));
    }

    double Term() {
        double value = Factor();
        for (;;) {
            Skip();
            if (position >= text.size() || (text[position] != '*' && text[position] != '/' && text[position] != '%')) {
                break;
            }
            const char op = text[position++];
            const double right = Factor();
            if (op == '*') {
                value *= right;
            } else if (op == '/' && right != 0) {
                value /= right;
            } else if (op == '%' && right != 0) {
                value = std::fmod(value, right);
            } else {
                failed = true;
            }
        }
        return value;
    }

    double Expression() {
        double value = Term();
        for (;;) {
            Skip();
            if (position >= text.size() || (text[position] != '+' && text[position] != '-')) {
                break;
            }
            const char op = text[position++];
            const double right = Term();
            value = op == '+' ? value + right : value - right;
        }
        return value;
    }
};

std::string FormatNumber(double value) {
    char buffer[64]{};
    std::snprintf(buffer, sizeof(buffer), "%.15g", value);
    return buffer;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1ScriptHandle ExtSupport1ScriptCreate() {
    return Table().Create();
}

bool ExtSupport1ScriptRelease(ExtSupport1ScriptHandle self) {
    return Table().Release(self);
}

// @class 类_脚本组件
// @method 计算表达式
std::string ExtSupport1ScriptM01(ExtSupport1ScriptHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    Parser parser{p1};
    const double value = parser.Expression();
    if (parser.failed || parser.position != p1.size()) {
        state->error = "表达式解析失败";
        return {};
    }
    state->error.clear();
    return FormatNumber(value);
}

// @class 类_脚本组件
// @method 清除
void ExtSupport1ScriptM02(ExtSupport1ScriptHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (state) {
        state->error.clear();
    }
}

// @class 类_脚本组件
// @method 取错误
std::string ExtSupport1ScriptM03(ExtSupport1ScriptHandle self) {
    (void)self;
    auto state = Table().Get(self);
    return state ? state->error : std::string();
}

// @class 类_脚本组件
// @method 取脚本对象
std::intptr_t ExtSupport1ScriptM04(ExtSupport1ScriptHandle self) {
    (void)self;
    return 0;
}

// @class 类_脚本组件
// @method 属性_超时
std::int32_t ExtSupport1ScriptM05(ExtSupport1ScriptHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return 0;
    }
    if (p1 >= 0) {
        state->timeout = p1;
    }
    return state->timeout;
}

// @class 类_脚本组件
// @method 属性_语言
std::string ExtSupport1ScriptM06(ExtSupport1ScriptHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    if (p1 >= 0) {
        state->language = p1;
    }
    return state->language == 1 ? "VBScript" : "JScript";
}

// @class 类_脚本组件
// @method 运行
std::string ExtSupport1ScriptM07(ExtSupport1ScriptHandle self, const std::string & p1, const std::string & p2, const std::string & p3, const std::string & p4, const std::string & p5, const std::string & p6, const std::string & p7) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    (void)p5;
    (void)p6;
    (void)p7;
    auto state = Table().Get(self);
    if (state) {
        state->error = "内置脚本宿主不可用：本支持库不附带外部脚本引擎";
    }
    return {};
}

// @class 类_脚本组件
// @method 执行
bool ExtSupport1ScriptM08(ExtSupport1ScriptHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (state) {
        state->error = "内置脚本宿主不可用：本支持库不附带外部脚本引擎";
    }
    return false;
}
