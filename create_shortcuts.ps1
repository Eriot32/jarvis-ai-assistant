$desktop = [Environment]::GetFolderPath([Environment+SpecialFolder]::Desktop)
$startup = [Environment]::GetFolderPath([Environment+SpecialFolder]::Startup)
$projectRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$distDir = Join-Path $projectRoot "dist\Jarvis"
$appDir = "$env:LOCALAPPDATA\JarvisApp"
$target = "$appDir\Jarvis.exe"

if (Test-Path $distDir) {
    Stop-Process -Name "Jarvis*" -Force -ErrorAction SilentlyContinue
    # Unblock all files in case the repository or release ZIP was downloaded from the internet
    Get-ChildItem -Path $distDir -Recurse -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
    if (Test-Path $appDir) {
        Remove-Item -Recurse -Force $appDir -ErrorAction SilentlyContinue
    }
    Copy-Item -Recurse -Force $distDir $appDir
    Get-ChildItem -Path $appDir -Recurse -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
}

# Ensure Jarvis is NOT in Windows Startup
Get-ChildItem -Path $startup -Filter "*Jarvis*" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $startup -Filter "*J.A.R.V.I.S*" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $startup -Filter "*ya-e*" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

$wsh = New-Object -ComObject WScript.Shell

$scDesk = $wsh.CreateShortcut("$desktop\J.A.R.V.I.S..lnk")
$scDesk.TargetPath = $target
$scDesk.WorkingDirectory = $appDir
$scDesk.Description = "J.A.R.V.I.S. Autonomous Desktop Assistant"
$scDesk.Save()

$scDesk2 = $wsh.CreateShortcut("$desktop\Jarvis.lnk")
$scDesk2.TargetPath = $target
$scDesk2.WorkingDirectory = $appDir
$scDesk2.Description = "J.A.R.V.I.S. Autonomous Desktop Assistant"
$scDesk2.Save()

Write-Host "Deployed JarvisApp to $appDir, removed Startup entries, and updated Desktop shortcuts."
