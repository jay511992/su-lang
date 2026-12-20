// 设计态使用隐藏窗口离屏绘制，交互预览时使用 Qt 容器的原生子窗口。
// 只装载内置 SDK 控件，不加载项目 DLL，也不执行用户事件代码。
// 设计位图使用 96 DPI，嵌入预览按 Qt 传入的设备像素比换算。
static int designer_dpi = 96;
#define SULANG_DESIGNER_DPI designer_dpi
#include "dui_component_sdk.h"
#include <cstdio>
#include <fcntl.h>
#include <io.h>
#include <stdexcept>

using namespace DuiLib;
namespace sdk = sulang::dui;

namespace {
uint32_t number() {
    uint32_t n;
    if (fread(&n, sizeof(n), 1, stdin) != 1) throw std::runtime_error("输入已关闭");
    return n;
}

std::string field() {
    auto size = number();
    if (size > 16 * 1024 * 1024) throw std::runtime_error("输入字段过大");
    std::string text(size, '\0');
    if (fread(text.data(), 1, size, stdin) != size) throw std::runtime_error("数据不完整");
    return text;
}

std::wstring wide() { return sdk::utf8_to_wide(field().c_str()); }

class Frame final : public CWindowWnd {
    CPaintManagerUI manager;
    LPCTSTR GetWindowClassName() const override { return L"SuDuiDesigner"; }
    LRESULT HandleMessage(UINT msg, WPARAM w, LPARAM l) override {
        if (msg == WM_CREATE) {
            manager.Init(m_hWnd);
            return 0;
        }
        LRESULT result = 0;
        if (manager.MessageHandler(msg, w, l, result)) return result;
        return CWindowWnd::HandleMessage(msg, w, l);
    }

public:
    ~Frame() override {
        if (IsWindow(m_hWnd)) DestroyWindow(m_hWnd);
    }

    void load(HWND parent, int width, int height) {
        auto path = wide();
        CPaintManagerUI::SetResourcePath(path.c_str());
        if (!Create(parent, L"", parent ? WS_CHILD | WS_CLIPCHILDREN : WS_POPUP,
                    WS_EX_TOOLWINDOW, 0, 0, width, height)) throw std::runtime_error("创建窗口失败");
        sdk::ControlFactory factory;
        CDialogBuilder builder;
        auto xml = wide();
        auto root = builder.Create(xml.c_str(), nullptr, &factory, &manager);
        if (!root) throw std::runtime_error("解析布局失败");
        manager.AttachDialog(root);
        RECT bounds{0, 0, width, height};
        root->SetPos(bounds);
        for (auto count = number(); count; --count) {
            auto name = wide();
            auto alias = wide();
            auto control = manager.FindControl(name.c_str());
            if (!control) throw std::runtime_error("找不到控件");
            sdk::register_control(control, alias);
        }
        for (auto count = number(); count; --count) {
            auto name = wide();
            auto control = manager.FindControl(name.c_str());
            if (!control) throw std::runtime_error("找不到属性目标");
            auto key = field();
            auto value = field();
            sdk::set_property_json(*control, key.c_str(), value.c_str());
        }
        for (auto count = number(); count; --count) {
            auto name = wide();
            auto child = wide();
            auto tabs = dynamic_cast<sdk::ChoiceControl*>(manager.FindControl(name.c_str()));
            auto page = number();
            if (tabs) tabs->bind_page(manager.FindControl(child.c_str()), page);
        }
        sdk::refresh_grid_bindings();
        root->SetPos(bounds);
    }

    void layout(int width, int height) {
        // 拖动只同步相对坐标，不反复创建控件或重新载入图片。
        for (auto count = number(); count; --count) {
            auto name = wide();
            auto control = manager.FindControl(name.c_str());
            if (!control) throw std::runtime_error("找不到布局控件");
            RECT bounds{LONG(number()), LONG(number()), LONG(number()), LONG(number())};
            control->SetPos(bounds, false);
        }
        manager.GetRoot()->SetPos(RECT{0, 0, width, height}, false);
    }

    void render(int width, int height, const std::wstring& mapping) {
        BITMAPINFO info{};
        info.bmiHeader = {sizeof(BITMAPINFOHEADER), width, -height, 1, 32, BI_RGB};
        void* pixels = nullptr;
        HDC dc = CreateCompatibleDC(nullptr);
        // 直接在 Qt 创建的共享内存上绘制，管道只需返回一字节完成通知。
        HANDLE section = OpenFileMappingW(FILE_MAP_WRITE | FILE_MAP_READ, FALSE, mapping.c_str());
        if (!section) throw std::runtime_error("打开画布共享内存失败");
        HBITMAP bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &pixels, section, 0);
        if (!dc || !bitmap) throw std::runtime_error("创建位图失败");
        auto old = SelectObject(dc, bitmap);
        PatBlt(dc, 0, 0, width, height, WHITENESS);
        SendMessage(WM_PRINTCLIENT, reinterpret_cast<WPARAM>(dc), PRF_CLIENT | PRF_CHILDREN | PRF_ERASEBKGND);
        GdiFlush();
        // GDI 通常把保留字节置零，Qt 合成半透明图层时要求不透明像素为 255。
        auto data = static_cast<DWORD*>(pixels);
        for (size_t i = 0; i < size_t(width) * height; ++i) data[i] |= 0xFF000000;
        SelectObject(dc, old);
        DeleteObject(bitmap);
        CloseHandle(section);
        DeleteDC(dc);
        if (putchar(1) == EOF || fflush(stdout)) throw std::runtime_error("通知画布失败");
    }
};
}

int main(int argc, char** argv) {
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    if (argc != 1 && argc != 3) return 2;
    HWND parent = nullptr;
    if (argc == 3) {
        // 与 Qt 的逐显示器 DPI 模式一致，避免系统再次缩放子窗口。
        using SetAwareness = BOOL(WINAPI*)(HANDLE);
        auto setAwareness = reinterpret_cast<SetAwareness>(
            GetProcAddress(GetModuleHandleW(L"user32.dll"), "SetProcessDpiAwarenessContext"));
        if (setAwareness) setAwareness(reinterpret_cast<HANDLE>(-4));
        parent = reinterpret_cast<HWND>(strtoull(argv[1], nullptr, 10));
        designer_dpi = atoi(argv[2]);
        if (!IsWindow(parent) || designer_dpi < 1 || designer_dpi > 1536) return 2;
    }
    CPaintManagerUI::SetInstance(GetModuleHandle(nullptr));
    try {
        std::unique_ptr<Frame> frame;
        for (;;) {
            auto width = number(), height = number();
            if (!width || !height || width > 10000 || height > 10000 ||
                uint64_t(width) * height > 16777216) return 2;
            auto mapping = wide();
            if (number() == 1) {
                if (!frame || parent) return 2;
                frame->layout(width, height);
            } else {
                frame.reset();
                frame = std::make_unique<Frame>();
                frame->load(parent, width, height);
            }
            if (parent) {
                frame->ShowWindow(true, false);
                putchar(1);
                fflush(stdout);
                MSG msg{};
                while (IsWindow(frame->GetHWND()) && GetMessage(&msg, nullptr, 0, 0) > 0) {
                    // 原生编辑框取得焦点时，仍允许使用 IDE 的快捷键退出预览。
                    if (msg.message == WM_KEYDOWN && msg.wParam == VK_RETURN &&
                        (GetKeyState(VK_CONTROL) & 0x8000)) {
                        putchar(2);
                        fflush(stdout);
                        continue;
                    }
                    if (!CPaintManagerUI::TranslateMessage(&msg)) {
                        TranslateMessage(&msg);
                        DispatchMessage(&msg);
                    }
                }
                return 0;
            }
            frame->render(width, height, mapping);
        }
    } catch (const std::exception& error) {
        if (!feof(stdin)) fprintf(stderr, "%s\n", error.what());
        return feof(stdin) ? 0 : 1;
    }
}
