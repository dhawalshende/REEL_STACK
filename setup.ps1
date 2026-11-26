$ErrorActionPreference = "Stop"

Write-Host "=== Reel Stack Setup (Windows) ===" -ForegroundColor Cyan

# 1. Check Python 3.10+
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error "Python 3.10+ is required. Install from https://www.python.org/downloads/ and re-run."
}
python --version

# 2. Check / install ffmpeg
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "ffmpeg not found. Attempting install via winget..." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
        Write-Host "ffmpeg installed. You may need to open a new terminal after setup." -ForegroundColor Yellow
    } else {
        Write-Warning "winget not found. Please install ffmpeg manually: https://ffmpeg.org/download.html"
    }
}

# 3. Create venv & install dependencies
if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment (.venv)..."
    python -m venv .venv
}
Write-Host "Installing Python dependencies..."
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 4. Initialize config.toml & urls.txt if missing
if (-not (Test-Path "config.toml")) {
    Copy-Item "config.example.toml" "config.toml"
    $vaultInput = Read-Host "Enter your Obsidian reels folder path (or press Enter for local './reels')"
    if ($vaultInput.Trim()) {
        $escaped = $vaultInput.Trim().Replace("\", "/")
        (Get-Content "config.toml") -replace 'vault_reels_dir = "reels"', "vault_reels_dir = `"$escaped`"" | Set-Content "config.toml"
    }
    Write-Host "Created config.toml"
}

if (-not (Test-Path "urls.txt")) {
    Copy-Item "urls.example.txt" "urls.txt"
    Write-Host "Created urls.txt"
}

# 5. Optional: register global Antigravity/Gemini skill if config dir exists
$globalSkillDir = Join-Path $env:USERPROFILE ".gemini\config\skills\reel-stack"
if (Test-Path (Join-Path $env:USERPROFILE ".gemini\config\skills")) {
    New-Item -ItemType Directory -Path $globalSkillDir -Force | Out-Null
    Copy-Item ".agent\skills\reel-stack\SKILL.md" (Join-Path $globalSkillDir "SKILL.md") -Force
    Write-Host "Installed global 'reel-stack' agent skill to $globalSkillDir" -ForegroundColor Green
}

Write-Host "`nSetup complete! Next:" -ForegroundColor Green
Write-Host '  1. Single reel : .\.venv\Scripts\python.exe -m pipeline.run "https://www.instagram.com/reel/<ID>/"'
Write-Host '  2. Batch reels : Paste URLs in urls.txt, then run .\.venv\Scripts\python.exe -m pipeline.run'
Write-Host '  3. Save notes  : Ask your AI agent "proceed inbox" (or run save-all)'
