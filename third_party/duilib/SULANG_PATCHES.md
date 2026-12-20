# SuLang 本地兼容补丁

独立 LLVM-MinGW 补丁：函数指针显式转为 void*；空指针使用 nullptr；移动变量声明避免 goto 跨初始化。
支持库已同步改为独立 libc++ ABI，详见 docs/LLVM迁移验证.md。

为支持 MSVC 与 clang-cl，保留原上游接口和许可证，作以下维护调整：

- GBK/GB18030 源码及头文件机械转换为 UTF-8，保留换行和宏续行；编译统一加 `/utf-8`。
- 删除 UILabel.h 已由 GDI+ 头定义的两行限定名前置声明。
- UIGifAnim 的 DrawImage 坐标显式转 INT；UIManager 尺寸显式转 LONG。
- UIRender 渐变颜色分量显式转 COLOR16。
- UIMarkup、XUnzip 删除 C++17 不支持的 register。
- WinImplBase 消息映射显式限定 WindowImplBase::OnClick。

验证入口 `tests/test_clang_cl.py`，按需设置 `SULANG_TEST_CLANG_CL`；MSVC 原有入口继续保留。
目前上游仍有大小写 include、微软扩展及缺少 override 等告警，未统一禁用诊断，亦未将这些告警视作已整改。
