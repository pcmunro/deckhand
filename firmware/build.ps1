# Builds the firmware and copies it into the manager app, which can then send it to the board.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install --quiet --disable-pip-version-check platformio
if (-not $env:PLATFORMIO_WORKSPACE_DIR) { $env:PLATFORMIO_WORKSPACE_DIR = "$PSScriptRoot\.pio" }
python -m platformio run
if ($LASTEXITCODE) { throw 'The build failed.' }
$from = "$env:PLATFORMIO_WORKSPACE_DIR\build\deckhand"; $to = "$PSScriptRoot\..\manager\firmware"
Copy-Item "$from\bootloader.bin", "$from\partitions.bin", "$from\firmware.bin" $to
Write-Host 'Done. Restart Deckhand, then choose Board > Firmware > Update.'
