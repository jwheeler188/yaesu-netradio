# yaesu-netradio on Windows: the whole station on one PC (radio, Digirig and headset on it). In PowerShell, not as administrator:
#   irm https://raw.githubusercontent.com/jwheeler188/yaesu-netradio/windows-test/windows/install.ps1 | iex
# Puts everything into %LOCALAPPDATA%\yaesu-netradio and two icons on the desktop. Run it again to update: settings stay.
# Asks before it installs Python. Never transmits.
& {
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = Join-Path $env:LOCALAPPDATA 'yaesu-netradio'; $app = Join-Path $root 'app'; $venv = Join-Path $root 'python'
$zip = if ($env:NETRADIO_ZIP) { $env:NETRADIO_ZIP } else { 'https://github.com/jwheeler188/yaesu-netradio/archive/refs/heads/windows-test.zip' }
$hamVer = '4.7.2'; $ham = "https://github.com/Hamlib/Hamlib/releases/download/$hamVer/hamlib-w64-$hamVer.zip"
$hamSha = '8553BC6C5C6032E8DEBF99C017E98F58FED7E07E7C25D04815DC3E8BBE3304C7'
function Say($t) { Write-Host "==> $t" -ForegroundColor Cyan }
function Find-Python {        # 64-bit x64 Python 3.10-3.13 (PyAudio has no package for others, nor for ARM)
    $c = @()
    foreach ($k in 'HKCU:\Software\Python\PythonCore', 'HKLM:\Software\Python\PythonCore') {
        if (Test-Path $k) { Get-ChildItem $k | ForEach-Object { $p = (Get-ItemProperty (Join-Path $_.PSPath 'InstallPath') -ErrorAction SilentlyContinue).ExecutablePath; if ($p) { $c += $p } } }
    }
    foreach ($p in $c | Select-Object -Unique) {
        if (-not (Test-Path $p)) { continue }
        $v = & $p -c "import sys,sysconfig; print(sysconfig.get_platform(), sys.version_info[1] if sys.version_info[0]==3 else 0)"
        if ($v -match '^win-amd64 (1[0-3])$') { return $p }
    }
}
if (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*ft897-netbridge.py*' }) { Write-Host 'Net Radio is running: close its window first, then run this again.' -ForegroundColor Yellow; return }
$py = Find-Python
if (-not $py) {
    if ((Read-Host 'Python 3.12 is needed. Install it now with winget? [Y/n]') -match '^[nN]') { return }
    winget install -e --id Python.Python.3.12 --architecture x64 --scope user --accept-source-agreements --accept-package-agreements
    $py = Find-Python
    if (-not $py) { Write-Host 'Python was not found. Install Python 3.12 (Windows installer, 64-bit) from python.org, then run this again.' -ForegroundColor Yellow; return }
}
Say "Python: $py"
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('netradio-' + [guid]::NewGuid()); New-Item -ItemType Directory $tmp | Out-Null
try {
    Say 'Net Radio'
    if (Test-Path $zip) { Copy-Item $zip "$tmp\app.zip" } else { Invoke-WebRequest $zip -OutFile "$tmp\app.zip" -UseBasicParsing }
    Expand-Archive "$tmp\app.zip" "$tmp\app"
    $src = (Get-ChildItem "$tmp\app" -Directory | Select-Object -First 1).FullName
    New-Item -ItemType Directory -Force $app | Out-Null
    if (Test-Path "$app\pi\repeaters.json") { Remove-Item "$src\pi\repeaters.json" -ErrorAction SilentlyContinue }     # yours stays
    foreach ($d in 'pi', 'client', 'windows', 'docs') { if (Test-Path "$src\$d") { Copy-Item "$src\$d" $app -Recurse -Force } }     # (over the old one: your settings files are not in the package)
    Copy-Item "$src\LICENSE", "$src\README.md" $app -Force
    if (-not (Test-Path "$app\hamlib\bin\rigctld.exe") -or -not (Test-Path "$app\hamlib\$hamVer.txt")) {     # (none yet, or an older one)
        Say "Hamlib $hamVer (radio control)"
        Invoke-WebRequest $ham -OutFile "$tmp\hamlib.zip" -UseBasicParsing
        if ((Get-FileHash "$tmp\hamlib.zip" -Algorithm SHA256).Hash -ne $hamSha) { throw 'The Hamlib download is not the expected file: nothing was installed from it.' }
        Expand-Archive "$tmp\hamlib.zip" "$tmp\hamlib"
        if (Test-Path "$app\hamlib") { Remove-Item "$app\hamlib" -Recurse -Force }
        Copy-Item "$tmp\hamlib\hamlib-w64-$hamVer" "$app\hamlib" -Recurse; Set-Content "$app\hamlib\$hamVer.txt" $hamVer
    }
    Say 'Python packages (pyserial, PyAudio)'
    if (-not (Test-Path "$venv\Scripts\python.exe")) { & $py -m venv $venv; if ($LASTEXITCODE) { throw 'Python could not make its folder.' } }
    & "$venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check --only-binary :all: pyserial pyaudio
    if ($LASTEXITCODE) { throw 'pyserial and PyAudio could not be installed.' }
    if (-not (Test-Path "$app\server.txt")) { [IO.File]::WriteAllText("$app\server.txt", "127.0.0.1`n") }
    if (-not (Test-Path "$app\settings.txt")) { Copy-Item "$app\windows\settings-example.txt" "$app\settings.txt" }
    Say 'Icons on the desktop'
    $sh = New-Object -ComObject WScript.Shell
    foreach ($x in @(@('Net Radio', 'Start Net Radio.bat'), @('Net Radio Voice', 'Start FT-897 Voice.bat'))) {
        $l = $sh.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) ($x[0] + '.lnk'))); $l.TargetPath = "$app\windows\$($x[1])"; $l.WorkingDirectory = "$app\windows"; $l.Save()
    }
    Say 'What this PC has'
    & "$venv\Scripts\python.exe" -X utf8 "$app\pi\ft897_win.py"
    Write-Host ''
    Write-Host 'Done. Before you start:'
    Write-Host '  1. Radio menus: 019 CAT RATE 38400, 020 CAT/LIN/TUN on CAT (FT-857D), 038 DIG MODE USER-U. Then switch it off and on.'
    Write-Host '  2. Windows Settings, System, Sound: output AND input = your headset, not the USB PnP Sound Device (that is the Digirig).'
    Write-Host '  3. Dummy load on, low power. Double-click Net Radio, then Net Radio Voice.'
} finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}
