#include "eide_debug_output.hpp"
int main() {
    eide_debug_output::text("", std::string("文本 | 内容"), std::string_view("123"));
    eide_debug_output::any(std::string("文本"), 123, -12, 3.5, false);
    eide_debug_output::any(std::any(std::string("泛型文本")), std::any(123),
                           std::any("文本常量"), std::any(std::string_view("视图")));
    eide_debug_output::any("单个文本");
    eide_debug_output::any(123);
    eide_debug_output::any("含\"引号\"\n换行\t制表\\路径", static_cast<unsigned char>(7));
}
