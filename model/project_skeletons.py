from __future__ import annotations


WINDOW_SOURCE = """#include <windows.h>

LRESULT CALLBACK EideWindowProc(HWND window, UINT message, WPARAM wordParam, LPARAM longParam) {
    if (message == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(window, message, wordParam, longParam);
}

void EideRunWindow() {
    HINSTANCE instance = GetModuleHandleW(nullptr);
    const wchar_t* className = L"EideMainWindow";
    WNDCLASSW windowClass{};
    windowClass.lpfnWndProc = EideWindowProc;
    windowClass.hInstance = instance;
    windowClass.lpszClassName = className;
    windowClass.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));
    windowClass.hbrBackground = reinterpret_cast<HBRUSH>(COLOR_WINDOW + 1);
    if (!RegisterClassW(&windowClass)) {
        return;
    }
    HWND window = CreateWindowExW(0, className, L"SuLang 窗口程序", WS_OVERLAPPEDWINDOW,
                                 CW_USEDEFAULT, CW_USEDEFAULT, 960, 640,
                                 nullptr, nullptr, instance, nullptr);
    if (!window) {
        UnregisterClassW(className, instance);
        return;
    }
    ShowWindow(window, SW_SHOWDEFAULT);
    UpdateWindow(window);
    MSG message{};
    while (GetMessageW(&message, nullptr, 0, 0) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    UnregisterClassW(className, instance);
}
"""
