# Installs VM Wholesale for this Windows user:
#   program -> %LOCALAPPDATA%\VM Wholesale\app   (replaced on every update)
#   data    -> %LOCALAPPDATA%\VM Wholesale\data  (never touched by updates)
# and adds Desktop, Start menu and start-with-Windows shortcuts.
$ErrorActionPreference = 'Stop'
$src  = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$dest = Join-Path $env:LOCALAPPDATA 'VM Wholesale'
$app  = Join-Path $dest 'app'
$data = Join-Path $dest 'data'
$venv = Join-Path $app '.venv'

function Say($t) { Write-Host "  $t" -ForegroundColor Cyan }

Write-Host ""
Write-Host "  Installing VM Wholesale..." -ForegroundColor White
Write-Host ""

# 1. Find Python 3
$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $py = @('py', '-3') }
else {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd -and $cmd.Source -notlike '*WindowsApps*') { $py = @($cmd.Source) }
}
if (-not $py) {
  Write-Host "  Python is not installed." -ForegroundColor Yellow
  Write-Host "  1. Install Python 3 from https://www.python.org/downloads/"
  Write-Host "  2. On the first screen, tick 'Add python.exe to PATH'."
  Write-Host "  3. Run install-windows.bat again."
  Start-Process 'https://www.python.org/downloads/'
  exit 1
}

# 2. Stop the running copy (if any) so files can be replaced
$oldPy = Join-Path $venv 'Scripts\python.exe'
if (Test-Path $oldPy) { try { & $oldPy (Join-Path $app 'launcher.py') --stop } catch {} }
Start-Sleep -Milliseconds 800

# 3. Copy the program (keeps the existing .venv; data lives elsewhere)
Say "Copying program files..."
New-Item -ItemType Directory -Force -Path $app, $data | Out-Null
robocopy $src $app /MIR /XD data .venv .git __pycache__ /XF *.pyc install.json /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying files failed (robocopy code $LASTEXITCODE)." }
'{"data_dir": ' + (ConvertTo-Json $data) + '}' | Set-Content -Encoding UTF8 (Join-Path $app 'install.json')

# 4. Move data from an older "unzip and run" copy, only the first time
$srcDb = Join-Path $src 'data\business.db'
if (-not (Test-Path (Join-Path $data 'business.db')) -and (Test-Path $srcDb)) {
  Say "Moving your existing data into the safe data folder..."
  Copy-Item (Join-Path $src 'data\*') $data -Recurse -Force
}

# 5. Private Python environment with the needed packages
if (-not (Test-Path $oldPy)) {
  Say "Setting up Python (first time only, about a minute)..."
  $pyArgs = @($py | Select-Object -Skip 1)
  & $py[0] @pyArgs -m venv $venv
}
Say "Installing packages..."
& (Join-Path $venv 'Scripts\python.exe') -m pip install --disable-pip-version-check -q -r (Join-Path $app 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw "Installing packages failed. Check the internet connection and try again." }

# 6. Shortcuts with the app icon
Say "Adding shortcuts..."
$ws = New-Object -ComObject WScript.Shell
$pyw = Join-Path $venv 'Scripts\pythonw.exe'
$icon = Join-Path $app 'static\icons\app.ico'
function New-Shortcut($path, $arguments, $desc) {
  $s = $ws.CreateShortcut($path)
  $s.TargetPath = $pyw
  $s.Arguments = '"' + (Join-Path $app 'launcher.py') + '" ' + $arguments
  $s.WorkingDirectory = $app
  $s.IconLocation = $icon
  $s.Description = $desc
  $s.Save()
}
$desktop  = [Environment]::GetFolderPath('Desktop')
$programs = Join-Path ([Environment]::GetFolderPath('Programs')) 'VM Wholesale'
$startup  = [Environment]::GetFolderPath('Startup')
New-Item -ItemType Directory -Force -Path $programs | Out-Null
New-Shortcut (Join-Path $desktop 'VM Wholesale.lnk') '' 'Open VM Wholesale'
New-Shortcut (Join-Path $programs 'VM Wholesale.lnk') '' 'Open VM Wholesale'
New-Shortcut (Join-Path $programs 'Stop VM Wholesale.lnk') '--stop' 'Stop VM Wholesale running in the background'
New-Shortcut (Join-Path $startup 'VM Wholesale (background).lnk') '--server' 'Start VM Wholesale when Windows starts'

# 7. Open it
Say "Starting..."
Start-Process $pyw -ArgumentList ('"' + (Join-Path $app 'launcher.py') + '"')
Write-Host ""
Write-Host "  Done! Use the 'VM Wholesale' icon on your Desktop from now on." -ForegroundColor Green
Write-Host "  Your data is kept in: $data"
Write-Host "  To update later: download the new ZIP and run install-windows.bat again. Your data stays."
Write-Host ""
