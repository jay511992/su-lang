#pragma once
// 与现有工程光标格式兼容，系统共享光标与自定义句柄分别管理。

#include <windows.h>
#include <wincrypt.h>

#include <cstdint>
#include <limits>
#include <string>
#include <utility>
#include <vector>

#pragma comment(lib, "crypt32.lib")

namespace su::win32 {

class ComponentCursor final {
public:
    ComponentCursor() = default;
    ComponentCursor(const ComponentCursor&) = delete;
    ComponentCursor& operator=(const ComponentCursor&) = delete;
    ~ComponentCursor() { replace_handle(nullptr); }

    bool assign(std::vector<std::uint8_t> bytes) {
        if (bytes == bytes_) return true;
        const bool numeric = bytes.size() == 4;
        const auto index = numeric ? read_number(bytes.data(), 4) : 0;
        if (numeric && index > 14) return false;
        const bool use_default = bytes.empty() || (numeric && index == 0);
        const HCURSOR next = use_default ? nullptr : numeric ? load_system(index) : load(bytes);
        if (!use_default && !next) return false;
        replace_handle(next, !numeric && next != nullptr);
        bytes_ = std::move(bytes);
        return true;
    }

    bool assign_base64(const std::wstring& encoded) {
        if (encoded.empty()) return assign({});
        if (encoded.size() > (std::numeric_limits<DWORD>::max)()) return false;
        constexpr DWORD flags = CRYPT_STRING_BASE64 | CRYPT_STRING_STRICT;
        const auto length = static_cast<DWORD>(encoded.size());
        DWORD size = 0;
        if (!::CryptStringToBinaryW(encoded.c_str(), length, flags, nullptr, &size, nullptr, nullptr)) return false;
        std::vector<std::uint8_t> bytes(size);
        if (!::CryptStringToBinaryW(encoded.c_str(), length, flags, bytes.data(), &size, nullptr, nullptr)) return false;
        bytes.resize(size);
        return assign(std::move(bytes));
    }

    const std::vector<std::uint8_t>& bytes() const { return bytes_; }
    bool has_cursor() const { return handle_ != nullptr; }

    bool apply() const {
        if (!handle_) return false;
        ::SetCursor(handle_);
        return true;
    }

private:
    void replace_handle(HCURSOR next, bool owns_next = false) {
        if (handle_ && handle_ != next) {
            if (::GetCursor() == handle_) ::SetCursor(next ? next : ::LoadCursor(nullptr, IDC_ARROW));
            if (owns_handle_) ::DestroyCursor(handle_);
        }
        handle_ = next;
        owns_handle_ = owns_next;
    }

    static HCURSOR load_system(std::uint32_t index) {
        // LoadCursor 返回共享句柄，释放时只销毁自定义光标。
        const LPCTSTR shapes[] = {
            IDC_ARROW, IDC_CROSS, IDC_IBEAM, IDC_WAIT, IDC_HELP, IDC_APPSTARTING, IDC_NO,
            IDC_SIZEALL, IDC_SIZENESW, IDC_SIZENS, IDC_SIZENWSE, IDC_SIZEWE, IDC_UPARROW, IDC_HAND,
        };
        return ::LoadCursor(nullptr, shapes[index - 1]);
    }

    static std::uint32_t read_number(const std::uint8_t* data, unsigned size) {
        std::uint32_t result = 0;
        for (unsigned i = 0; i < size; ++i) result |= static_cast<std::uint32_t>(data[i]) << (i * 8);
        return result;
    }

    static bool dib_header(const std::uint8_t* data, size_t size) {
        if (size < 16) return false;
        const auto header = read_number(data, 4);
        const auto width = read_number(data + 4, 4);
        const auto height = read_number(data + 8, 4);
        return (header == 40 || header == 52 || header == 56 || header == 108 || header == 124)
            && header <= size && width > 0 && width <= 256 && height > 0 && height <= 512
            && height % 2 == 0 && read_number(data + 12, 2) == 1;
    }

    static HCURSOR from_icon(const std::uint8_t* image, DWORD size) {
        // ICO 的条目偏移不一定按 DWORD 对齐，复制后再交给 Win32。
        std::vector<std::uint8_t> resource(image, image + size);
        const auto icon = ::CreateIconFromResourceEx(resource.data(), size, TRUE, 0x00030000, 0, 0, 0);
        if (!icon) return nullptr;
        ICONINFO info{};
        HCURSOR result = nullptr;
        if (::GetIconInfo(icon, &info)) {
            info.fIcon = FALSE;
            result = static_cast<HCURSOR>(::CreateIconIndirect(&info));
            if (info.hbmMask) ::DeleteObject(info.hbmMask);
            if (info.hbmColor) ::DeleteObject(info.hbmColor);
        }
        ::DestroyIcon(icon);
        return result;
    }

    static HCURSOR load(const std::vector<std::uint8_t>& bytes) {
        const size_t size = bytes.size();
        if (size < 16 || size > (std::numeric_limits<DWORD>::max)()) return nullptr;
        const auto* data = bytes.data();
        const unsigned kind = read_number(data + 2, 2);
        if (read_number(data, 2) == 0 && (kind == 1 || kind == 2)) {
            const size_t count = read_number(data + 4, 2);
            const size_t directory_end = 6 + count * 16;
            if (count == 0 || directory_end > size) return nullptr;
            for (size_t index = 0; index < count; ++index) {
                const auto* entry = data + 6 + index * 16;
                const DWORD length = read_number(entry + 8, 4);
                const size_t offset = read_number(entry + 12, 4);
                if (!length || offset < directory_end || offset > size || length > size - offset) continue;
                if (kind == 1) {
                    if (auto cursor = from_icon(data + offset, length)) return cursor;
                    continue;
                }
                const auto x = read_number(entry + 4, 2);
                const auto y = read_number(entry + 6, 2);
                if (x >= (entry[0] ? entry[0] : 256u) || y >= (entry[1] ? entry[1] : 256u)
                    || length > (std::numeric_limits<DWORD>::max)() - 4) continue;
                // Win32 光标资源在图片数据前包含热点坐标。
                std::vector<std::uint8_t> resource(entry + 4, entry + 8);
                resource.insert(resource.end(), data + offset, data + offset + length);
                if (auto cursor = ::CreateIconFromResourceEx(
                    resource.data(), static_cast<DWORD>(resource.size()), FALSE, 0x00030000, 0, 0, 0)) return cursor;
            }
            return nullptr;
        }
        // 易工程直接保存图标资源，也兼容包含热点前缀的光标资源。
        if (dib_header(data, size)) return from_icon(data, static_cast<DWORD>(size));
        if (dib_header(data + 4, size - 4) && read_number(data, 2) < read_number(data + 8, 4)
            && read_number(data + 2, 2) < read_number(data + 12, 4) / 2) {
            return ::CreateIconFromResourceEx(const_cast<BYTE*>(data), static_cast<DWORD>(size), FALSE, 0x00030000, 0, 0, 0);
        }
        return nullptr;
    }

    HCURSOR handle_ = nullptr;
    bool owns_handle_ = false;
    std::vector<std::uint8_t> bytes_;
};

} // namespace su::win32
