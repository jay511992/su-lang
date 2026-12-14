// SuLang 内置易工程解包入口：复用 e-packager 的 e2txt 解包链路，只暴露 unpack 命令。
// 同一个可执行文件还承担窗体属性工作进程（x86 版），用于调用 32 位易语言核心库。
// 上游源码位于 third_party/e-packager，构建脚本为 tools/build_e_packager.py。
#include <Windows.h>

#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <string>

#include "EFolderCodec.h"
#include "FormControlPropertyBridge.h"
#include "PathHelper.h"
#include "WorkspaceProjectSupport.h"
#include "e2txt.h"

// 把可能含相对片段的路径转为绝对路径；失败时退回原值。
static std::filesystem::path ResolveAbsolutePath(const std::filesystem::path& path) {
	std::error_code ec;
	const std::filesystem::path absolute = std::filesystem::absolute(path, ec);
	return ec ? path : absolute.lexically_normal();
}

int wmain(int argc, wchar_t** argv) {
	SetConsoleOutputCP(CP_UTF8);
	// 主进程（x64）通过命令行拉起 32 位的本程序，由它加载支持库解析属性与事件。
	if (argc == 4 && std::wstring(argv[1]) == L"--form-control-pipe-server") {
		return e2txt::RunFormControlServer(std::filesystem::path(argv[2]),
			static_cast<std::uint32_t>(std::wcstoul(argv[3], nullptr, 10)));
	}
	if (argc == 4 && std::wstring(argv[1]) == L"--form-control-worker") {
		return e2txt::RunFormControlWorker(std::filesystem::path(argv[2]), std::filesystem::path(argv[3]));
	}
	if (argc < 4 || std::wstring(argv[1]) != L"unpack") {
		std::cout << "usage: e-packager unpack <input.e> <output-dir>" << std::endl;
		return 2;
	}
	const std::filesystem::path inputPath = ResolveAbsolutePath(std::filesystem::path(argv[2]));
	const std::filesystem::path outputDir = ResolveAbsolutePath(std::filesystem::path(argv[3]));
	if (!std::filesystem::is_regular_file(inputPath)) {
		std::cout << "unpack failed: input_not_found: " << PathToUtf8(inputPath) << std::endl;
		return 1;
	}
	std::error_code ec;
	std::filesystem::create_directories(outputDir, ec);

	e2txt::Generator generator;
	e2txt::ProjectBundle bundle;
	std::string error;
	if (!generator.GenerateBundle(PathToUtf8(inputPath), bundle, &error)) {
		std::cout << "unpack failed: " << error << std::endl;
		return 1;
	}
	e2txt::BundleDirectoryCodec codec;
	if (!codec.WriteBundle(bundle, PathToUtf8(outputDir), &error)) {
		std::cout << "unpack failed: " << error << std::endl;
		return 1;
	}
	workspace_support::WorkspaceWriteOptions options;
	options.writeAgentsMarkdown = false;
	options.copyToolExecutable = false;
	if (!workspace_support::WriteWorkspaceFiles(inputPath, outputDir, error, options)) {
		std::cout << "unpack failed: " << error << std::endl;
		return 1;
	}
	// 统计行供 SuLang 导入服务解析，格式与上游 e-packager 保持一致。
	std::cout << "unpack: source_files=" << bundle.sourceFiles.size()
		<< ", form_files=" << bundle.formFiles.size()
		<< ", resources=" << bundle.resources.size()
		<< ", ecom_modules=0, elib_files=0"
		<< ", output=" << PathToUtf8(outputDir) << std::endl;
	return 0;
}
