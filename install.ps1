# Wardrobe Stylist installer for Windows.
# Run by double-clicking setup.bat. Safe to run again: anything already installed is skipped.
#   -Models small|large   force a model size instead of choosing by RAM
#   -SkipModels           do not download models

param(
    [ValidateSet("auto", "small", "large")][string]$Models = "auto",
    [switch]$SkipModels
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location -Path $PSScriptRoot

function Say($msg)  { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    $msg" -ForegroundColor Yellow }
function Fail($msg) { Write-Host "`n    $msg" -ForegroundColor Red; exit 1 }

function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
    $ollamaDir = Join-Path $env:LOCALAPPDATA "Programs\Ollama"
    if ((Test-Path $ollamaDir) -and ($env:Path -notlike "*$ollamaDir*")) { $env:Path += ";$ollamaDir" }
}

function Has-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }

function Winget-Install($id, $extra) {
    $wargs = @("install", "--id", $id, "-e", "--silent", "--accept-package-agreements",
               "--accept-source-agreements", "--scope", "user") + $extra
    & winget @wargs
    Refresh-Path
}

# ------------------------------------------------------------------ Python
function Get-Python {
    # Returns a python command that is 3.10+, or $null. Ignores the Microsoft Store stub.
    foreach ($cand in @("python", "py")) {
        $cmd = Get-Command $cand -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        if ($cmd.Source -like "*WindowsApps*") { continue }
        try {
            $out = & $cand -c "import sys; print('%d.%d' % sys.version_info[:2]); print(sys.version_info >= (3, 10))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out -and $out[-1] -eq "True") { return @{ Cmd = $cand; Ver = $out[0] } }
        } catch { }
    }
    return $null
}

Say "Checking Python"
$py = Get-Python
if ($py) {
    Ok "Found Python $($py.Ver)"
} else {
    if (-not (Has-Winget)) { Fail "Python 3.10+ not found and winget is unavailable. Install Python from python.org (tick 'Add python.exe to PATH'), then run setup.bat again." }
    Warn "Python 3.10+ not found. Installing Python 3.12 with winget..."
    Winget-Install "Python.Python.3.12" @("--override", "/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1")
    $py = Get-Python
    if (-not $py) { Fail "Python was installed but is not visible yet. Close this window and run setup.bat again." }
    Ok "Installed Python $($py.Ver)"
}

# ------------------------------------------------------------------ Ollama
Say "Checking Ollama"
Refresh-Path
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Ok "Ollama is installed"
} else {
    Warn "Ollama not found. Installing..."
    $installed = $false
    if (Has-Winget) {
        try { Winget-Install "Ollama.Ollama" @(); $installed = [bool](Get-Command ollama -ErrorAction SilentlyContinue) } catch { }
    }
    if (-not $installed) {
        Warn "Downloading the installer from ollama.com instead (about 1 GB)..."
        $exe = Join-Path $env:TEMP "OllamaSetup.exe"
        Invoke-WebRequest "https://ollama.com/download/OllamaSetup.exe" -OutFile $exe -UseBasicParsing
        Start-Process $exe -ArgumentList "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES" -Wait
        Refresh-Path
    }
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { Fail "Ollama install did not finish. Install it from ollama.com/download, then run setup.bat again." }
    Ok "Ollama installed"
}

function Ollama-Up {
    try { Invoke-RestMethod "http://localhost:11434/api/version" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}
if (-not (Ollama-Up)) {
    Warn "Starting the Ollama background service..."
    $app = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
    if (Test-Path $app) { Start-Process $app } else { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden }
    $tries = 0
    while (-not (Ollama-Up) -and $tries -lt 30) { Start-Sleep 2; $tries++ }
    if (-not (Ollama-Up)) { Fail "Ollama did not start. Open Ollama from the Start menu, then run setup.bat again." }
}
Ok "Ollama is running"

# ------------------------------------------------------------------ Models
$ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
if ($Models -eq "auto") { if ($ramGB -ge 16) { $Models = "large" } else { $Models = "small" } }
if ($Models -eq "large") { $vision = "qwen2.5vl:7b"; $text = "qwen3:8b" } else { $vision = "gemma3:4b"; $text = "gemma3:4b" }

Say "Models ($ramGB GB RAM detected, using the $Models set)"
if ($SkipModels) {
    Warn "Skipping model downloads (-SkipModels)"
} else {
    $have = (& ollama list) -join "`n"
    foreach ($m in @($vision, $text) | Select-Object -Unique) {
        if ($have -match [regex]::Escape($m)) { Ok "$m already downloaded" }
        else {
            Warn "Downloading $m (several GB, this can take a while)..."
            & ollama pull $m
            if ($LASTEXITCODE -ne 0) { Fail "Download of $m failed. Check your internet connection and run setup.bat again." }
            Ok "$m ready"
        }
    }
}

# Save model choice for the app (keeps any other settings already saved)
New-Item -ItemType Directory -Force -Path "data" | Out-Null
$settingsPath = Join-Path $PSScriptRoot "data\settings.json"
$settings = @{}
if (Test-Path $settingsPath) {
    try {
        $obj = Get-Content $settingsPath -Raw | ConvertFrom-Json
        $obj.PSObject.Properties | ForEach-Object { $settings[$_.Name] = $_.Value }
    } catch { }
}
$settings["vision_model"] = $vision
$settings["text_model"] = $text
[IO.File]::WriteAllText($settingsPath, ($settings | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))

# ------------------------------------------------------------------ Python packages
Say "Python packages"
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $py.Cmd -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the Python environment." }
}
& .venv\Scripts\python.exe -m pip install --upgrade pip --quiet
& .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) { Fail "Package install failed. Scroll up for the error." }
Ok "Packages installed"

# ------------------------------------------------------------------ Shortcut
Say "Desktop shortcut"
try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop "Wardrobe Stylist.lnk"))
    $lnk.TargetPath = Join-Path $PSScriptRoot "run.bat"
    $lnk.WorkingDirectory = $PSScriptRoot
    $lnk.Save()
    Ok "Created 'Wardrobe Stylist' on your desktop"
} catch { Warn "Could not create a shortcut; use run.bat instead." }

Write-Host "`nSetup complete. Starting the app..." -ForegroundColor Green
