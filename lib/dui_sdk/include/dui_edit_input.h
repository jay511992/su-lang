#pragma once

#include <imm.h>
#include <cerrno>
#include <cfloat>
#include <cstdint>
#include <cwchar>
#include <string>
#include <string_view>

namespace sulang::dui {

inline std::wstring convert_edit_input(std::wstring_view text, int mode) {
    if (!mode || text.empty()) return std::wstring(text);
    const auto length = static_cast<int>(text.size());
    const DWORD flags = mode == 1 ? LCMAP_LOWERCASE : LCMAP_UPPERCASE;
    const int size = ::LCMapStringEx(LOCALE_NAME_INVARIANT, flags, text.data(), length, nullptr, 0, nullptr, nullptr, 0);
    if (!size) return std::wstring(text);
    std::wstring mapped(size, L'\0');
    if (!::LCMapStringEx(LOCALE_NAME_INVARIANT, flags, text.data(), length, mapped.data(), size, nullptr, nullptr, 0)) {
        return std::wstring(text);
    }
    return mapped;
}

inline bool valid_edit_input(const std::wstring& text, int mode) {
    if (mode < 3 || text.empty()) return true;
    if (mode == 11) return text.find_first_not_of(L"0123456789-/: .年月日时分秒T") == std::wstring::npos;
    const bool decimal = mode == 4 || mode == 9 || mode == 10;
    size_t offset = 0;
    if (text.front() == L'-' || text.front() == L'+') {
        if (mode == 5 && text.front() == L'-') return false;
        offset = 1;
    }
    bool dot = false, digits = false;
    for (; offset < text.size(); ++offset) {
        const wchar_t ch = text[offset];
        if (decimal && ch == L'.' && !dot) dot = true;
        else if (ch >= L'0' && ch <= L'9') digits = true;
        else return false;
    }
    if (!digits || mode == 3 || mode == 4) return true;
    errno = 0;
    if (mode == 9) {
        const double value = std::wcstod(text.c_str(), nullptr);
        return value >= -FLT_MAX && value <= FLT_MAX;
    }
    if (mode == 10) {
        std::wcstod(text.c_str(), nullptr);
        return errno != ERANGE;
    }
    const auto value = std::wcstoll(text.c_str(), nullptr, 10);
    if (errno == ERANGE) return false;
    if (mode == 5) return value >= 0 && value <= 255;
    if (mode == 6) return value >= -32768 && value <= 32767;
    if (mode == 7) return value >= INT32_MIN && value <= INT32_MAX;
    return true;
}

inline std::wstring edit_clipboard_text(HWND owner) {
    if (!::OpenClipboard(owner)) return {};
    std::wstring text;
    if (const auto memory = ::GetClipboardData(CF_UNICODETEXT)) {
        if (const auto* value = static_cast<const wchar_t*>(::GlobalLock(memory))) {
            const auto capacity = ::GlobalSize(memory) / sizeof(wchar_t);
            const auto length = wcsnlen_s(value, capacity);
            if (length < capacity) text.assign(value, length);
            ::GlobalUnlock(memory);
        }
    }
    ::CloseClipboard();
    return text;
}

inline std::wstring edit_ime_commit(HWND owner) {
    const HIMC context = ::ImmGetContext(owner);
    if (!context) return {};
    const LONG size = ::ImmGetCompositionStringW(context, GCS_RESULTSTR, nullptr, 0);
    std::wstring result;
    if (size > 0) {
        result.resize(size / sizeof(wchar_t));
        if (::ImmGetCompositionStringW(context, GCS_RESULTSTR, result.data(), size) != size) result.clear();
    }
    ::ImmReleaseContext(owner, context);
    return result;
}

}  // namespace sulang::dui
