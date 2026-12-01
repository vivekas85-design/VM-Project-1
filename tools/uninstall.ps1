# Removes the VM Wholesale program and shortcuts. Your data folder is kept unless you choose to delete it.
$dest = Join-Path $env:LOCALAPPDATA 'VM Wholesale'
$app  = Join-Path $dest 'app'
$py   = Join-Path $app '.venv\Scripts\python.exe'
if (Test-Path $py) { try { & $py (Join-Path $app 'launcher.py') --stop } catch {} }
Start-Sleep -Milliseconds 800
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Desktop')) 'VM Wholesale.lnk')
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Startup')) 'VM Wholesale (background).lnk')
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Programs')) 'VM Wholesale')
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $app
Write-Host "VM Wholesale was removed. Your data is still in: $(Join-Path $dest 'data')"
$a = Read-Host "Type DELETE to also delete all your data, or just press Enter to keep it"
if ($a -eq 'DELETE') { Remove-Item -Recurse -Force (Join-Path $dest 'data'); Write-Host "Data deleted." }
