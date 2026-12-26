# Recreate the desktop shortcut for Mouse-To-Key Mapping
# 根据脚本所在目录自动定位项目根目录，项目文件夹改名/移动后仍可使用
$projectDir = Split-Path -Parent $PSScriptRoot
$exePath = Join-Path $projectDir 'Mouse-To-Key Mapping.exe'
$desktop = [Environment]::GetFolderPath('Desktop')
$oldLnk = Join-Path $desktop 'MoMo_Plugin.lnk'
if (Test-Path -LiteralPath $oldLnk) { Remove-Item -LiteralPath $oldLnk -Force }
$lnkPath = Join-Path $desktop 'Mouse-To-Key Mapping.lnk'
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath = $exePath
$sc.WorkingDirectory = $projectDir
$sc.IconLocation = ($exePath + ',0')
$sc.Description = 'Mouse-To-Key Mapping - Mouse Key Mapper (F1)'
$sc.WindowStyle = 1
$sc.Save()
Write-Output "Shortcut created: $lnkPath"
Write-Output "Target: $exePath"
Write-Output "Icon: $exePath,0"