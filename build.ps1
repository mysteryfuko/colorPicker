$ErrorActionPreference = "Stop"

# 在本脚本所在目录执行
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# 打包：不显示控制台窗口；把 color.json 一并带上
pyinstaller `
  --noconfirm `
  --clean `
  --onefile `
  --noconsole `
  --name "ColorPicker" `
  --add-data "color.json;." `
  main.py

Write-Host ""
Write-Host "完成。可执行文件在 dist\ColorPicker.exe"
