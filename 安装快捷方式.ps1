# Portable Windows Desktop Shortcut Generator
# Run this script on any Windows machine after cloning to create "力台数据解读工作台.lnk"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyExe = (python -c "import sys, pathlib; p = pathlib.Path(sys.executable); pw = p.with_name('pythonw.exe'); print(pw if pw.exists() else p)")
$lnkPath = Join-Path $root "力台数据解读工作台.lnk"

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath = $pyExe
$sc.Arguments = "`"$root\app\launcher.pyw`""
$sc.WorkingDirectory = $root
$sc.IconLocation = "$root\app\assets\workbench.ico,0"
$sc.Description = "力台神经肌肉数据解读工作台 (Force Plate Biomechanics Workbench)"
$sc.Save()
Write-Host "已生成桌面软件快捷方式: $lnkPath"
