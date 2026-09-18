param([string]$Output = "dist")
$ErrorActionPreference = "Stop"
$ProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$OutputPath = if ([IO.Path]::IsPathRooted($Output)) {
    [IO.Path]::GetFullPath($Output)
} else {
    [IO.Path]::GetFullPath((Join-Path (Get-Location) $Output))
}
$ToolSource = Join-Path $ProjectRoot "tools"
$RequiredTools = @(
    "cmake/bin/cmake.exe",
    "ninja/ninja.exe",
    "mingw64/bin/g++.exe",
    "mingw64/bin/gdb.exe",
    "msvc/compiler/bin/HostX64/x64/cl.exe",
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
# 脚本须保留 UTF-8 BOM 供 Windows PowerShell 5.1 识别；码点写法避免资源名受编辑器编码影响。
$SyntaxDirectory = ([char]0x7CFB).ToString() + ([char]0x7EDF).ToString() + ([char]0x8BED).ToString() + ([char]0x6CD5).ToString()
$SyntaxSource = Join-Path $ProjectRoot $SyntaxDirectory
if ([string]::IsNullOrWhiteSpace($SyntaxDirectory) -or
    -not (Test-Path -LiteralPath $SyntaxSource -PathType Container)) {
    throw "Runtime syntax directory was not found: $SyntaxSource (name length: $($SyntaxDirectory.Length))."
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
foreach ($RelativeTool in $RequiredTools) {
    $ToolPath = Join-Path $ToolSource $RelativeTool
    if (-not (Test-Path -LiteralPath $ToolPath -PathType Leaf)) {
        throw "IDE build/debug tool is missing: $ToolPath"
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
$Files = "app.py", "requirements.txt", "requirements-dev.txt", "README.md", "pyproject.toml"
    foreach ($Item in $Files) {
        Copy-Item -LiteralPath (Join-Path $ProjectRoot $Item) -Destination $StagePath
    }
    $Directories = "compiler", "converter", "debug", "model", "modules", "services", "state", "storage", "ui", "docs", "templates", "lib", "tools"
    foreach ($Item in $Directories) {
        Copy-Item -LiteralPath (Join-Path $ProjectRoot $Item) -Destination $StagePath -Recurse
    }
    Copy-Item -LiteralPath $SyntaxSource -Destination $StagePath -Recurse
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
