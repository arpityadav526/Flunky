<#
.SYNOPSIS
Install Flunky for the current Windows user and add a Start menu shortcut.
.EXAMPLE
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/install_windows.ps1
.EXAMPLE
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/install_windows.ps1 -Voice
#>
[CmdletBinding()]
param([switch]$Voice)

$ErrorActionPreference = 'Stop'
$uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
if (-not $uv) {
    throw 'uv is required. Run winget install --id astral-sh.uv --exact, then reopen PowerShell.'
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$package = if ($Voice) { '.[voice]' } else { '.' }
Push-Location $repo
try {
    & $uv.Source tool install --force --python 3.13 $package
    if ($LASTEXITCODE -ne 0) { throw 'uv could not install Flunky.' }
} finally {
    Pop-Location
}
$toolDir = & $uv.Source tool dir --bin
if ($LASTEXITCODE -ne 0 -or -not $toolDir) { throw 'Could not locate the uv tool directory.' }
$flunky = Join-Path $toolDir.Trim() 'flunky.exe'
if (-not (Test-Path -LiteralPath $flunky -PathType Leaf)) { throw 'Could not find flunky.exe.' }
& $flunky --version
if ($LASTEXITCODE -ne 0) { throw 'Flunky did not start.' }

$programs = [Environment]::GetFolderPath('Programs')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $programs 'Flunky.lnk'))
$shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\cmd.exe'
$shortcut.Arguments = '/d /k ""{0}" project --help"' -f $flunky
$shortcut.WorkingDirectory = [Environment]::GetFolderPath('UserProfile')
$shortcut.Description = 'Inspect, start, and test a local project with Flunky'
$shortcut.Save()

& $uv.Source tool update-shell
if ($LASTEXITCODE -ne 0) {
    Write-Warning "The Start menu shortcut is ready. Add $toolDir to your user PATH for terminal use."
}
Write-Host 'Flunky is installed. Find Flunky in the Start menu or open a new terminal.'
if ($Voice) { Write-Host 'Run flunky ai voice-setup once to download the local speech model.' }
