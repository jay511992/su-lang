# 默认不带专有工具链，用户按下载说明单独安装；显式包含前须核对再分发许可。
param([string]$Output = "dist", [switch]$IncludeToolchain)
$ErrorActionPreference = "Stop"
$ProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$OutputPath = if ([IO.Path]::IsPathRooted($Output)) {
    [IO.Path]::GetFullPath($Output)
} else {
    [IO.Path]::GetFullPath((Join-Path (Get-Location) $Output))
}
$ToolSource = Join-Path $ProjectRoot "tools"
$RequiredTools = @(
    "msvc/compiler/bin/HostX64/x64/cl.exe",
    "msvc/compiler/bin/HostX64/x86/cl.exe",
    "msvc/compiler/atlmfc/include/afxwin.h",
    "msvc/compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
    "msvc/compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
    "msvc/compiler/lib/x64/libcmt.lib",
    "msvc/compiler/lib/x64/libcmtd.lib",
    "msvc/windows_sdk/lib/ucrt/x64/ucrt.lib",
    "msvc/windows_sdk/lib/um/x64/kernel32.lib",
    "msvc/windows_sdk/bin/x64/rc.exe",
    "msvc/debuggers/x64/cdb.exe",
    "msvc/debuggers/x64/dbgeng.dll",
    "msvc/debuggers/x64/breakin.exe",
    "msvc/debuggers/x86/cdb.exe",
    "msvc/debuggers/x86/breakin.exe",
    "vendor/e-packager/e-packager.exe",
    "msvc/manifest.json"
)
$ForbiddenTargets = @(
    $ProjectRoot,
    [IO.Path]::GetPathRoot($OutputPath),
    [Environment]::GetFolderPath("UserProfile")
) | ForEach-Object { $_.TrimEnd('\', '/') }
if ($ForbiddenTargets -contains $OutputPath.TrimEnd('\', '/')) {
    throw "Refusing unsafe portable package output: $OutputPath"
}
# 输出目录不能位于工具源目录内部，否则复制整个 tools 时会递归复制正在生成的包。
$ToolSourcePrefix = $ToolSource.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
if ($OutputPath.Equals($ToolSource.TrimEnd('\', '/'), [StringComparison]::OrdinalIgnoreCase) -or
    $OutputPath.StartsWith($ToolSourcePrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing portable package output inside IDE tool directory: $OutputPath"
}
$MarkerName = ".sulang-portable-package"
if (Test-Path -LiteralPath $OutputPath) {
    $MarkerPath = Join-Path $OutputPath $MarkerName
    if (-not (Test-Path -LiteralPath $MarkerPath -PathType Leaf)) {
        throw "Refusing to replace an unrecognized directory: $OutputPath"
    }
}
if (-not (Test-Path -LiteralPath $ToolSource -PathType Container)) {
    throw "IDE build/debug tool directory was not found: $ToolSource"
}
if ($IncludeToolchain) {
    foreach ($RelativeTool in $RequiredTools) {
        $ToolPath = Join-Path $ToolSource $RelativeTool
        if (-not (Test-Path -LiteralPath $ToolPath -PathType Leaf)) {
            throw "IDE build/debug tool is missing: $ToolPath"
        }
    }
}

# 许可声明缺失时在创建暂存目录前失败，避免静默生成缺少授权材料的发布包。
foreach ($LegalFile in @("LICENSE", "THIRD_PARTY_NOTICES.md")) {
    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot $LegalFile) -PathType Leaf)) {
        throw "发布许可文件缺失：$LegalFile"
    }
}

$OutputParent = Split-Path -Parent $OutputPath
if (-not (Test-Path -LiteralPath $OutputParent -PathType Container)) {
    New-Item -ItemType Directory -Path $OutputParent | Out-Null
}
$Nonce = [guid]::NewGuid().ToString("N")
$StagePath = Join-Path $OutputParent ".sulang-portable-stage-$Nonce"
$BackupPath = Join-Path $OutputParent ".sulang-portable-backup-$Nonce"
New-Item -ItemType Directory -Path $StagePath | Out-Null

try {
    $Files = @(
        "app.py", "logging_config.py", "project_formats.py", "requirements.txt", "requirements-dev.txt",
        "README.md", "pyproject.toml", "LICENSE", "CONTRIBUTING.md", "SECURITY.md", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md"
    )
    foreach ($Item in $Files) {
        Copy-Item -LiteralPath (Join-Path $ProjectRoot $Item) -Destination $StagePath
    }
    $Directories = "compiler", "debug", "model", "modules", "services", "state", "storage", "ui", "ide_api", "plugins", "docs", "templates", "lib"
    if ($IncludeToolchain) {
        $Directories += "tools"
    }
    foreach ($Item in $Directories) {
        # 不把开发缓存带进发布包；robocopy 的目录排除也能避开工具目录中的受保护缓存。
        $SourcePath = Join-Path $ProjectRoot $Item
        $DestinationPath = Join-Path $StagePath $Item
        $CopyArguments = @(
            $SourcePath, $DestinationPath, "/E",
            "/XD", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
            "/XF", "*.pyc", "*.pyo"
        )
        if ($Item -eq "tools") {
            # 安装档与已解压的 MSVC 内容重复，便携包只需要后者。
            $CopyArguments += (Join-Path $ToolSource "msvc.zip")
        }
        & robocopy @CopyArguments | Out-Null
        if ($LASTEXITCODE -gt 7) {
            throw "复制发布目录失败：$Item（robocopy $LASTEXITCODE）"
        }
    }
    if (-not $IncludeToolchain) {
        # 只复制明确维护的入口，不遍历可能含数 GiB 工具链或个人文件的 tools。
        $ToolStage = Join-Path $StagePath "tools"
        New-Item -ItemType Directory -Path $ToolStage | Out-Null
        $ToolFiles = @(
            "README.md", "package_windows.ps1", "check_msvc_environment.py",
            "collect_msvc_environment.py", "generate_release_manifest.py",
            "validate_support_library.py", "probe_agent_compatibility.py",
            "benchmark_performance.py", "benchmark_editing.py", "benchmark_new_subroutine.py"
        )
        # 原生设计宿主静态链接，未附带 MSVC 的便携包也能使用。
        if (Test-Path -LiteralPath (Join-Path $ToolSource "SuDuiDesigner-v2.exe") -PathType Leaf) {
            $ToolFiles += "SuDuiDesigner-v2.exe"
        }
        foreach ($ToolFile in $ToolFiles) {
            Copy-Item -LiteralPath (Join-Path $ToolSource $ToolFile) -Destination $ToolStage
        }
    }
    Set-Content -LiteralPath (Join-Path $StagePath $MarkerName) -Value "SuLang IDE portable package"

    if (Test-Path -LiteralPath $OutputPath) {
        Move-Item -LiteralPath $OutputPath -Destination $BackupPath
    }
    try {
        Move-Item -LiteralPath $StagePath -Destination $OutputPath
    } catch {
        if (Test-Path -LiteralPath $BackupPath) {
            Move-Item -LiteralPath $BackupPath -Destination $OutputPath
        }
        throw
    }
    if (Test-Path -LiteralPath $BackupPath) {
        Remove-Item -LiteralPath $BackupPath -Recurse -Force
    }
} catch {
    if (Test-Path -LiteralPath $StagePath) {
        Remove-Item -LiteralPath $StagePath -Recurse -Force
    }
    if ((Test-Path -LiteralPath $BackupPath) -and
        -not (Test-Path -LiteralPath $OutputPath)) {
        Move-Item -LiteralPath $BackupPath -Destination $OutputPath
    }
    throw
}
Write-Host "Portable package created at $OutputPath"
if (-not $IncludeToolchain) {
    Write-Host "未包含 MSVC。请按 docs/MSVC工具链下载与配置.md 单独下载并解压到 tools/msvc。"
}
