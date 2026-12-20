#include "su_win32_interfaces.h"
#include <commdlg.h>
#include <algorithm>

namespace su::win32 {
namespace {
struct Timer {
    UINT_PTR id;
    int interval;
    EventSinkCallback callback;
    int previous = 1000;
};
std::unordered_map<std::string, Timer> timers;
std::unordered_map<std::string, std::unordered_map<std::string, std::string>> files;
}

int timer_interval(const char* name, int interval) {
    auto& timer = timers.at(name);
    if (interval >= 0) {
        auto parent = Win32Application::instance_ptr()->main_window();
        if (timer.interval) KillTimer(parent, timer.id);
        if (interval) timer.previous = interval;
        timer.interval = interval && SetTimer(parent, timer.id, interval, nullptr) ? interval : 0;
    }
    return timer.interval;
}

bool add_service(const char* kind, const char* name, int interval, const char* file, EventSinkCallback callback) {
    if (!strcmp(kind, "common_dialog")) {
        if (!files.try_emplace(name).second) return false;
        files.at(name)["file_name"] = file;
        return true;
    }
    if (strcmp(kind, "timer") || interval < 0) return false;
    Timer timer{timers.size()+1, 0, std::move(callback)};
    return timers.emplace(name, std::move(timer)).second && timer_interval(name, interval) == interval;
}

void timer_tick(UINT_PTR id) {
    for (const auto& [name, timer] : timers) {
        if (timer.id == id && timer.interval && timer.callback) {
            auto callback = timer.callback;
            callback(id, "tick", 0, 0);
            return;
        }
    }
}

void stop_services(HWND parent) {
    for (const auto& [name, timer] : timers) KillTimer(parent, timer.id);
    timers.clear();
    files.clear();
}

void start_timer(const char* name) { timer_interval(name, timers.at(name).previous); }
std::string& dialog_field(const char* name, const char* field) { return files.at(name)[field]; }
}

namespace su::win32 {
bool show_dialog(const char* name, const char* method) {
    if (strcmp(method, "open") && strcmp(method, "save")) return false;
    std::wstring path = wide(dialog_field(name, "file_name").c_str());
    path.resize(32768);
    OPENFILENAMEW options{sizeof(options)};
    options.hwndOwner = Win32Application::instance_ptr()->main_window();
    auto title = wide(dialog_field(name, "title").c_str());
    auto directory = wide(dialog_field(name, "initial_directory").c_str());
    auto extension = wide(dialog_field(name, "default_extension").c_str());
    auto filter = wide(dialog_field(name, "filter").c_str());
    if (filter.empty() || std::count(filter.begin(), filter.end(), L'|') % 2 == 0) filter = L"所有文件|*.*";
    std::replace(filter.begin(), filter.end(), L'|', wchar_t(0));
    filter.push_back(0);
    options.lpstrFilter = filter.c_str();
    options.lpstrTitle = title.empty() ? nullptr : title.c_str();
    options.lpstrInitialDir = directory.empty() ? nullptr : directory.c_str();
    options.lpstrDefExt = extension.empty() ? nullptr : extension.c_str();
    options.lpstrFile = path.data();
    options.nMaxFile = DWORD(path.size());
    bool save = !strcmp(method, "save");
    options.Flags = OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST | (save ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST);
    if (!(save ? GetSaveFileNameW(&options) : GetOpenFileNameW(&options))) return false;
    int size = WideCharToMultiByte(CP_UTF8, 0, path.data(), -1, nullptr, 0, nullptr, nullptr);
    if (!size) return false;
    std::string file(size, 0);
    WideCharToMultiByte(CP_UTF8, 0, path.data(), -1, file.data(), size, nullptr, nullptr);
    file.pop_back();
    if (!IsWindow(options.hwndOwner)) return false;
    dialog_field(name, "file_name") = std::move(file);
    return true;
}
}
