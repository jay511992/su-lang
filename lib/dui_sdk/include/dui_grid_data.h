#pragma once

#include <windows.h>

#include <string>
#include <vector>

namespace sulang::dui {

// 表格和绑定控件通过同一份二维文本数据交换当前行。
struct GridData {
    std::vector<std::wstring> columns;
    std::vector<std::vector<std::wstring>> rows;
};

class GridDataSource {
public:
    virtual ~GridDataSource() = default;
    virtual GridData& grid_data() = 0;
    virtual int grid_current_row() const { return 0; }
    // 调用方释放打印 DC，数据源可预先配置纸张和打印份数。
    virtual HDC create_grid_printer_dc() { return nullptr; }
    virtual const wchar_t* grid_print_output() const { return nullptr; }
};

}  // namespace sulang::dui
