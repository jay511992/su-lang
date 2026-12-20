#pragma once

/**
 * @file su_win32_resources.h
 * Win32 SDK 资源定义 — 字体、位图、图标、manifest 等资源的 RAII 包装。
 *
 * 当前版本作为资源 ID 常量定义，高级图片/字体管理后续扩展。
 */

#include <windows.h>

namespace su {
namespace win32 {

// 资源 ID 常量区 — 生成器和 SDK 共用
// 具体 ID 值在运行时由模块统一定义，避免与用户资源冲突

// 系统共享资源（禁止删除）
inline HFONT system_default_font() { return static_cast<HFONT>(GetStockObject(DEFAULT_GUI_FONT)); }
inline HBRUSH system_window_brush() { return GetSysColorBrush(COLOR_WINDOW); }
inline HBRUSH system_btn_face_brush() { return GetSysColorBrush(COLOR_BTNFACE); }

}  // namespace win32
}  // namespace su
