# Builds the standalone app into dist\Deckhand, or with -OneFile into the single file dist\Deckhand.exe.
# Needs Python 3.11 or newer.
param([string]$Out = "$PSScriptRoot\dist", [string]$Work = "$PSScriptRoot\build", [switch]$OneFile)
$shape = if ($OneFile) { '--onefile' } else { '--onedir' }
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install --quiet --disable-pip-version-check -r requirements.txt "pyinstaller>=6.11"
if ($LASTEXITCODE) { throw 'Could not install the libraries.' }
python -m PyInstaller --noconfirm --clean --log-level WARN --windowed $shape --name Deckhand `
    --icon "$PSScriptRoot\web\icon.ico" `
    --add-data "$PSScriptRoot\web;web" --add-data "$PSScriptRoot\firmware;firmware" `
    --collect-data esptool --hidden-import esptool --hidden-import pystray._win32 --collect-submodules winrt `
    --exclude-module tkinter --distpath $Out --workpath $Work --specpath $Work deckhand.pyw
if ($LASTEXITCODE) { throw 'The build failed.' }
# Without this, the app won't start from a downloaded zip: .NET refuses files marked as coming from the internet.
if (-not $OneFile) { Copy-Item "$PSScriptRoot\Deckhand.exe.config" "$Out\Deckhand" }
$made = if ($OneFile) { 'Deckhand.exe' } else { 'Deckhand\Deckhand.exe' }
Write-Host "Done: $Out\$made"
