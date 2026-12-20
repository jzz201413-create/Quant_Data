$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot
if (-not (Test-Path ".venv\Scripts\python.exe")) { throw "未找到 .venv，请先创建项目虚拟环境并安装 requirements.txt" }
& ".venv\Scripts\python.exe" -m pip install --upgrade pyinstaller
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败" }
& ".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --noconsole --icon="assets\quant_data.ico" --name Quant_Data launcher.py
if ($LASTEXITCODE -ne 0) { throw "EXE 构建失败" }
Copy-Item ".\dist\Quant_Data.exe" ".\Quant_Data.exe" -Force
$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $Desktop "Quant_Data.lnk"
$Wsh = New-Object -ComObject WScript.Shell
$Shortcut = $Wsh.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = Join-Path $ProjectRoot "Quant_Data.exe"
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.Description = "Quant_Data 本地量化数据平台"
$Shortcut.IconLocation = Join-Path $ProjectRoot "assets\quant_data.ico"
$Shortcut.Save()
Write-Host "完成：$ShortcutPath" -ForegroundColor Green
