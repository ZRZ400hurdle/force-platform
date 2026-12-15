# Reuse the local interpreter for an existing installation.
param([string]$Pythonw, [switch]$WebOnly)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$lnkPath = Join-Path $root '力台数据解读工作台.lnk'
$icon = Join-Path $root 'app\frontend\coach.ico'
$launcher = Join-Path $root 'app\launcher.pyw'
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
if (-not $Pythonw -and $sc.TargetPath -and (Test-Path -LiteralPath $sc.TargetPath -PathType Leaf) -and
    ((Split-Path -Leaf $sc.TargetPath) -eq 'pythonw.exe')) {
    $Pythonw = $sc.TargetPath
}
if (-not $Pythonw) {
    $Pythonw = python -c "import sys, pathlib; print(pathlib.Path(sys.executable).with_name('pythonw.exe'))"
}
if (-not $Pythonw -or -not (Test-Path -LiteralPath $Pythonw -PathType Leaf)) {
    throw '找不到 pythonw.exe，请检查 Python 安装或通过 -Pythonw 指定路径。'
}
foreach ($file in @($icon, $launcher)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "找不到 $file" }
}
function Write-WorkbenchShortcut($path, $options, $description) {
    $shortcut = $ws.CreateShortcut($path)
    $shortcut.TargetPath = $Pythonw
    $shortcut.Arguments = '"{0}" {1}' -f $launcher, $options
    $shortcut.WorkingDirectory = $root
    $shortcut.IconLocation = "$icon,0"
    $shortcut.Description = $description
    $shortcut.WindowStyle = 1
    $shortcut.Save()
    Write-Host "已更新 $path"
}
if (-not $WebOnly) {
    Write-WorkbenchShortcut $lnkPath '--coach' '教练看板 · 训练安排、详细解读与专业分析'
}
Write-WorkbenchShortcut (Join-Path $root '打开离线网页.lnk') '--web --coach' '浏览器打开教练看板与详细解读'

if (-not $WebOnly) {
    Write-WorkbenchShortcut (Join-Path $root '科研工作台.lnk') '--research --web --lab' '内部版 · 原教练看板、科研分析、队员档案及离线导出'
}
