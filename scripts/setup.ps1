<#
.SYNOPSIS
  One-command setup for Windows (PowerShell 5.1 or newer).
.DESCRIPTION
  .\scripts\setup.ps1 [-Check] [-SkipTests] [-SkipDocker]
  -Check        only check prerequisites and print what is missing
  -SkipTests    do not run pytest -m "not docker" at the end
  -SkipDocker   do not pull sandbox images or build the factory image
  Exit codes: 0 all done, 1 a prerequisite is missing or a step failed, 2 done but Docker steps skipped.
#>
param([switch]$Check, [switch]$SkipTests, [switch]$SkipDocker)
$ErrorActionPreference = 'Continue'
Set-Location (Join-Path $PSScriptRoot '..')

$script:Missing = 0
function Ok($m) { Write-Host "  [ok]      $m" }
function Miss($m) { Write-Host "  [MISSING] $m"; $script:Missing++ }
function Step($m) { Write-Host ""; Write-Host "== $m ==" }
function Has($name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

Step 'Checking prerequisites'
$python = $null
foreach ($candidate in @('python', 'python3', 'py')) {
    if (-not (Has $candidate)) { continue }
    $args = @('-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)')
    if ($candidate -eq 'py') { $args = @('-3') + $args }
    & $candidate @args 2>$null
    if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
}
if ($python) {
    $v = if ($python -eq 'py') { & py -3 -c 'import platform; print(platform.python_version())' } else { & $python -c 'import platform; print(platform.python_version())' }
    Ok "Python $v"
} else { Miss 'Python 3.11 or newer: install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH")' }

if (Has 'git') { Ok (& git --version) } else { Miss 'Git: install it from https://git-scm.com/download/win' }

$noDocker = $false
if ($SkipDocker) { Write-Host '  [skipped] Docker (-SkipDocker)'; $noDocker = $true }
elseif (-not (Has 'docker')) {
    Miss 'Docker: install Docker Desktop from https://docs.docker.com/desktop/setup/install/windows-install/'; $noDocker = $true
} else {
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) { Miss 'Docker is installed but the daemon does not answer: start Docker Desktop and wait until it says "running"'; $noDocker = $true }
    else { Ok ("Docker " + (& docker version --format '{{.Server.Version}}')) }
}

$requiredMissing = (-not $python) -or (-not (Has 'git'))
if ($Check) {
    Write-Host ""
    if ($script:Missing -eq 0) { Write-Host 'All prerequisites found.'; exit 0 }
    Write-Host "$($script:Missing) prerequisite(s) missing (see above)."; exit 1
}
if ($requiredMissing) { Write-Host ""; Write-Host 'Stopping: install the missing prerequisites above, then run this script again.'; exit 1 }

Step 'Environment file'
if (Test-Path .env) { Write-Host '  .env exists, left as it is' }
else { Copy-Item .env.example .env; Write-Host '  created .env from .env.example (LLM_PROVIDER=mock; add keys later)' }

Step 'Python environment'
if (-not (Test-Path .venv)) {
    if ($python -eq 'py') { & py -3 -m venv .venv } else { & $python -m venv .venv }
    if ($LASTEXITCODE -ne 0) { Write-Host 'could not create .venv'; exit 1 }
}
$vpy = '.venv\Scripts\python.exe'
& $vpy -m pip install --quiet --upgrade pip
& $vpy -m pip install --quiet -e '.[dev]'
if ($LASTEXITCODE -ne 0) { Write-Host 'pip install failed (see the error above)'; exit 1 }
Write-Host '  installed the package and the dev tools'

if (-not $noDocker) {
    Step 'Sandbox images for the enabled language profiles'
    & $vpy scripts/pull_images.py
    if ($LASTEXITCODE -ne 0) { Write-Host '  some images could not be pulled; the sandbox pulls them on first use' }
    Step 'Factory image'
    & docker build -f docker/factory.Dockerfile -t factory:latest .
    if ($LASTEXITCODE -ne 0) { Write-Host 'docker build failed'; exit 1 }
}

Step 'Database'
& $vpy -m factory.storage.migrate
if ($LASTEXITCODE -ne 0) { Write-Host 'migration failed'; exit 1 }

if (-not $SkipTests) {
    Step 'Tests (pytest -m "not docker")'
    & $vpy -m pytest -m 'not docker' -q
    if ($LASTEXITCODE -ne 0) { Write-Host 'tests failed (see above)'; exit 1 }
}

Step 'Done'
Write-Host '  Start the stack:   docker compose up --build'
Write-Host '  Open:              http://127.0.0.1:8000'
if ($noDocker) { Write-Host '  Docker steps were skipped: install or start Docker, then run this script again.'; exit 2 }
exit 0
