/**
 * @file resources.cpp
 * ResourceManager 实现 — GDI 资源的创建、所有权和回收。
 *
 * 所有权规则：
 * - CreateFontIndirect / CreateFont → 自建字体，由 SDK 管理生命周期，release_font 删除
 * - GetStockObject (DEFAULT_GUI_FONT 等) → 系统共享资源，绝不释放
 *
 * RAII：font 由 ResourceManager 统一持有，析构时统一 DeleteObject。
 */

#include "su_win32_sdk.h"

#include <windows.h>

namespace su {
namespace win32 {

HFONT ResourceManager::create_font(int point_size, const std::string& family, bool bold, bool italic) {
    // 点数 → 逻辑单位：-MulDiv(point_size, 96, 72)
    int height = -MulDiv(point_size, 96, 72);

    LOGFONTW lf{};
    lf.lfHeight = height;
    lf.lfWidth = 0;
    lf.lfEscapement = 0;
    lf.lfOrientation = 0;
    lf.lfWeight = bold ? FW_BOLD : FW_NORMAL;
    lf.lfItalic = italic ? TRUE : FALSE;
    lf.lfUnderline = FALSE;
    lf.lfStrikeOut = FALSE;
    lf.lfCharSet = DEFAULT_CHARSET;
    lf.lfOutPrecision = OUT_DEFAULT_PRECIS;
    lf.lfClipPrecision = CLIP_DEFAULT_PRECIS;
    lf.lfQuality = CLEARTYPE_QUALITY;
    lf.lfPitchAndFamily = DEFAULT_PITCH | FF_DONTCARE;

    // family 是 UTF-8，需要转换成 UTF-16
    lf.lfFaceName[0] = L'\0';
    if (!family.empty()) {
        if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, family.c_str(), -1, lf.lfFaceName, LF_FACESIZE)) return nullptr;
    }

    HFONT font = CreateFontIndirectW(&lf);
    if (font != nullptr) {
        created_fonts_.push_back(font);
    }
    return font;
}

void ResourceManager::release_font(HFONT font) {
    if (font == nullptr) {
        return;
    }
    // 只释放当前资源管理器创建且尚未释放的字体。
    // DeleteObject 在对象被选入 DC 时会失败，调用方应先确保不在任何 DC 中
    // 从列表中移除
    auto it = std::find(created_fonts_.begin(), created_fonts_.end(), font);
    if (it != created_fonts_.end()) {
        DeleteObject(font);
        created_fonts_.erase(it);
    }
}

// ResourceManager 析构 — 统一回收所有自建字体
// （由 C++ 自动调用 unique_ptr，这里显式写以便看清楚所有权边界）
ResourceManager::~ResourceManager() {
    for (HFONT font : created_fonts_) {
        if (font) DeleteObject(font);
    }
    created_fonts_.clear();
}

}  // namespace win32
}  // namespace su
