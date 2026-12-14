# e-packager 上游源码说明

本目录是易工程解包器的上游源码副本，仅用于 SuLang 内置的 `.e` 导入功能。

| 项目 | 内容 |
| --- | --- |
| 上游 | https://github.com/aiqinxuancai/e-packager |
| 提交 | `11ed4da7e039114a4748e64ea307c308fe12f2ae`（2026-12-13） |
| 许可证 | MIT，见本目录 `LICENSE` |
| 保留内容 | `src/`、`elib/lib2.h`、`thirdparty/json.hpp`、`README.md`、`AGENTS.md` |
| 剔除内容 | `test.e`、`test.bak`、`test.png`、`docs/`、`scripts/`、`.github/`、`tools/` |

## 与上游的差异

- 未修改任何上游源文件。
- 解包入口使用 SuLang 自己的 `tools/e_packager_unpack_entry.cpp`，只调用
  `e2txt::Generator::GenerateBundle`、`e2txt::BundleDirectoryCodec::WriteBundle`、
  `workspace_support::WriteWorkspaceFiles`，并输出与上游一致的 `unpack: source_files=…` 统计行。
- 入口同时实现上游的 `--form-control-pipe-server` / `--form-control-worker` 工作进程模式，
  x64 主程序通过管道拉起 x86 版加载 32 位核心支持库，还原控件属性与中文事件名。
- 不编译上游 `src/compiler/`、`main.cpp`、`SelfUpdater.cpp`、`UpdateCheck.cpp` 等封包、编译和自更新模块：
  这些模块在裁剪构建中既不需要，`CppEmitter.cpp` 还会触发 MSVC 的字符串长度上限错误（C2026）。
- 因为跳过依赖模块导出，统计行中的 `ecom_modules`、`elib_files` 固定为 0；导入时 `.ec` 模块不会自动转换。

## 构建

```powershell
E:\MyProject\SuLang\.venv\Scripts\python.exe tools\build_e_packager.py
```

产物为 `tools/vendor/e-packager/e-packager.exe`（x64）与 `e-packager-x86.exe`（x86 属性工作进程），
由 `services/e_project_import.py` 的 `find_e_packager()` 自动发现。两个文件必须放在同一目录。
构建使用 `tools/msvc` 内的 MSVC 14.44 与 Windows SDK 10.0.26100，不依赖系统安装的 Visual Studio。

## 更新上游

1. 在临时目录克隆上游仓库，记录新的提交哈希。
2. 覆盖本目录的 `src/`、`elib/`、`thirdparty/`、`LICENSE`、`README.md`、`AGENTS.md`。
3. 运行构建脚本，并用真实 `.e` 工程验证 `tools/vendor/e-packager/e-packager.exe unpack`。
4. 更新本文件的提交哈希与日期。
