<#
.SYNOPSIS
    Turnkey Windows bootstrapper, offline-safe GitHub auto-updater, and server launcher
    for Lotto Sheet OCR & Calculation System (PowerShell 5.1+ compatible).

.PARAMETER SkipUpdate
    Skip checking GitHub (origin/main) for updates.

.PARAMETER CheckOnly
    Run setup/update/dependency checks without starting the uvicorn server.

.PARAMETER InstallOllama
    Install Ollama (via winget) if missing and pull qwen2.5vl:3b for GTX 1650 4 GB VRAM.

.PARAMETER SkipPython
    Skip Python prerequisite check and .venv dependency sync (Phase C).
    Automatically enabled when both -InstallOllama and -CheckOnly are passed
    unless explicitly overridden with -SkipPython:$false.
#>
param(
    [switch]$SkipUpdate,
    [switch]$CheckOnly,
    [switch]$InstallOllama,
    [switch]$SkipPython
)

$ErrorActionPreference = "Stop"

# --- Helpers -----------------------------------------------------------------

function Write-Status {
    param(
        [string]$Tag,
        [string]$Message,
        [string]$Color = "Gray"
    )
    Write-Host ("[{0}] {1}" -f $Tag, $Message) -ForegroundColor $Color
}

function Refresh-EnvironmentPath {
    $machinePath = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @()
    if (-not [string]::IsNullOrWhiteSpace($machinePath)) {
        $parts += $machinePath.Split(";")
    }
    if (-not [string]::IsNullOrWhiteSpace($userPath)) {
        $parts += $userPath.Split(";")
    }
    $seen = New-Object "System.Collections.Generic.HashSet[string]" ([System.StringComparer]::OrdinalIgnoreCase)
    $unique = @()
    foreach ($p in $parts) {
        $trimmed = $p.Trim()
        if ($trimmed.Length -gt 0 -and $seen.Add($trimmed)) {
            $unique += $trimmed
        }
    }
    $env:Path = ($unique -join ";")
}

function Invoke-NativeQuiet {
    param(
        [string]$Exe,
        [string[]]$Arguments = @()
    )
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & $Exe @Arguments 2>&1
        $code = $LASTEXITCODE
        return @{
            ExitCode = $code
            Output   = ($output | ForEach-Object { $_.ToString() }) -join "`n"
        }
    } catch {
        return @{
            ExitCode = 1
            Output   = $_.Exception.Message
        }
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Invoke-NativePassthrough {
    param(
        [string]$Exe,
        [string[]]$Arguments = @()
    )
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @Arguments | Out-Host
        return [int]$LASTEXITCODE
    } catch {
        Write-Status "ERROR" $_.Exception.Message "Red"
        return 1
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Test-WingetAvailable {
    $cmd = Get-Command winget -ErrorAction SilentlyContinue
    if ($null -ne $cmd) {
        return $true
    }
    return $false
}

function Test-TcpConnectivity {
    param(
        [string]$HostName,
        [int]$Port,
        [int]$TimeoutMs = 2000
    )
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $async = $client.BeginConnect($HostName, $Port, $null, $null)
        $connected = $async.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $connected) {
            return $false
        }
        $client.EndConnect($async)
        return $true
    } catch {
        return $false
    } finally {
        if ($null -ne $client) {
            $client.Close()
            $client.Dispose()
        }
    }
}

function Find-GitExe {
    $cmd = Get-Command git -ErrorAction SilentlyContinue
    if ($null -ne $cmd -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    $candidates = @(
        "C:\Program Files\Git\cmd\git.exe",
        "C:\Program Files (x86)\Git\cmd\git.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Git\cmd\git.exe")
    )
    foreach ($path in $candidates) {
        if (-not [string]::IsNullOrWhiteSpace($path) -and (Test-Path $path)) {
            return $path
        }
    }
    return $null
}

function Test-PythonCandidate {
    param(
        [string]$Exe,
        [string[]]$PrefixArgs = @()
    )
    $pyArgs = @()
    $pyArgs += $PrefixArgs
    $pyArgs += @("-c", "import sys; print('%d.%d' % (sys.version_info[0], sys.version_info[1]))")
    $res = Invoke-NativeQuiet -Exe $Exe -Arguments $pyArgs
    if ($res.ExitCode -ne 0) {
        return $null
    }
    $text = $res.Output.Trim()
    # Ignore any trailing lines if wrapper emitted warnings
    $lines = $text -split "`r?`n"
    foreach ($line in $lines) {
        $clean = $line.Trim()
        if ($clean -match "^(\d+)\.(\d+)$") {
            return @{
                Exe        = $Exe
                PrefixArgs = $PrefixArgs
                Major      = [int]$Matches[1]
                Minor      = [int]$Matches[2]
                Version    = $clean
            }
        }
    }
    return $null
}

function Find-PythonInvocation {
    $preferredMinor = @(12, 11)

    # 1. Prefer Windows Python Launcher (py -3.12, py -3.11)
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $pyCmd) {
        foreach ($minor in $preferredMinor) {
            $info = Test-PythonCandidate -Exe $pyCmd.Source -PrefixArgs @("-3.$minor")
            if ($null -ne $info -and $info.Major -eq 3 -and $info.Minor -eq $minor) {
                $info.Preferred = $true
                return $info
            }
        }
    }

    # 2. Check python on PATH for 3.12 or 3.11
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    $fallbackCandidate = $null
    if ($null -ne $pythonCmd) {
        $info = Test-PythonCandidate -Exe $pythonCmd.Source
        if ($null -ne $info -and $info.Major -eq 3) {
            if ($info.Minor -eq 12 -or $info.Minor -eq 11) {
                $info.Preferred = $true
                return $info
            }
            if ($info.Minor -ge 10) {
                $info.Preferred = $false
                $fallbackCandidate = $info
            }
        }
    }

    # 3. Check standard per-user / system install paths for 3.12 / 3.11
    $installCandidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        "C:\Program Files\Python312\python.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        "C:\Program Files\Python311\python.exe"
    )
    foreach ($candidate in $installCandidates) {
        if (-not [string]::IsNullOrWhiteSpace($candidate) -and (Test-Path $candidate)) {
            $info = Test-PythonCandidate -Exe $candidate
            if ($null -ne $info -and $info.Major -eq 3 -and ($info.Minor -eq 12 -or $info.Minor -eq 11)) {
                $info.Preferred = $true
                return $info
            }
        }
    }

    # 4. Fallback to py -3 if 3.10+
    if ($null -ne $pyCmd) {
        $info = Test-PythonCandidate -Exe $pyCmd.Source -PrefixArgs @("-3")
        if ($null -ne $info -and $info.Major -eq 3 -and $info.Minor -ge 10) {
            $info.Preferred = ($info.Minor -eq 12 -or $info.Minor -eq 11)
            return $info
        }
    }

    # 5. Fallback to python 3.10+ found on PATH earlier
    if ($null -ne $fallbackCandidate) {
        return $fallbackCandidate
    }

    return $null
}

function Find-OllamaExe {
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($null -ne $cmd -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"),
        "C:\Program Files\Ollama\ollama.exe"
    )
    foreach ($path in $candidates) {
        if (-not [string]::IsNullOrWhiteSpace($path) -and (Test-Path $path)) {
            return $path
        }
    }
    return $null
}

# --- Main --------------------------------------------------------------------

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot

try {
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Lotto Sheet OCR & Calculation Server (Windows LAN Host)" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host ""

    $shouldSkipPython = $SkipPython.IsPresent -or (
        $InstallOllama.IsPresent -and $CheckOnly.IsPresent -and -not $PSBoundParameters.ContainsKey("SkipPython")
    )

    # --- Phase A: Prerequisite Auto-Installer (via winget) -------------------
    Write-Status "INFO" "Phase A: Checking prerequisites (Git, Python)..." "White"

    $gitExe = Find-GitExe
    if ($null -eq $gitExe) {
        if (Test-WingetAvailable) {
            Write-Status "INSTALL" "Git not found. Installing Git.Git via winget..." "Cyan"
            $null = Invoke-NativePassthrough -Exe "winget" -Arguments @(
                "install", "--id", "Git.Git", "-e", "--source", "winget",
                "--accept-package-agreements", "--accept-source-agreements"
            )
            Refresh-EnvironmentPath
            $gitExe = Find-GitExe
            if ($null -ne $gitExe) {
                Write-Status "OK" ("Git installed: {0}" -f $gitExe) "Green"
            } else {
                Write-Status "WARN" "Git installation did not complete. Auto-update will be skipped." "Yellow"
            }
        } else {
            Write-Status "WARN" "Git and winget were not found. Auto-update will be skipped." "Yellow"
        }
    } else {
        $gitVer = Invoke-NativeQuiet -Exe $gitExe -Arguments @("--version")
        if ($gitVer.ExitCode -eq 0) {
            Write-Status "OK" ("Git ready ({0})" -f $gitVer.Output.Trim()) "Green"
        } else {
            Write-Status "OK" ("Git found: {0}" -f $gitExe) "Green"
        }
    }

    $pythonInfo = $null
    if ($shouldSkipPython) {
        Write-Status "INFO" "Python check skipped (-SkipPython)." "Gray"
    } else {
        $pythonInfo = Find-PythonInvocation
        if ($null -eq $pythonInfo) {
            if (-not (Test-WingetAvailable)) {
                Write-Status "ERROR" "Python 3.10+ not found and winget is unavailable. Please install Python 3.12 from https://www.python.org/downloads/ (check 'Add Python to PATH')." "Red"
                exit 1
            }
            Write-Status "INSTALL" "Python 3.11/3.12 not found. Installing Python.Python.3.12 via winget..." "Cyan"
            $null = Invoke-NativePassthrough -Exe "winget" -Arguments @(
                "install", "--id", "Python.Python.3.12", "-e", "--source", "winget",
                "--accept-package-agreements", "--accept-source-agreements"
            )
            Refresh-EnvironmentPath
            $pythonInfo = Find-PythonInvocation
            if ($null -eq $pythonInfo) {
                Write-Status "ERROR" "Python installation finished but Python 3.10+ was not detected. Restart this window or install Python 3.12 manually." "Red"
                exit 1
            }
            Write-Status "OK" ("Python {0} installed ({1})" -f $pythonInfo.Version, $pythonInfo.Exe) "Green"
        } else {
            if ($pythonInfo.Preferred) {
                Write-Status "OK" ("Python {0} ready ({1})" -f $pythonInfo.Version, $pythonInfo.Exe) "Green"
            } else {
                Write-Status "WARN" ("Using Python {0} ({1}). Python 3.11 or 3.12 is recommended for rapidocr-onnxruntime wheels." -f $pythonInfo.Version, $pythonInfo.Exe) "Yellow"
            }
        }
    }

    # --- Phase B: Offline-Safe Auto-Updater (GitHub origin/main) -------------
    Write-Host ""
    Write-Status "INFO" "Phase B: Checking for updates from GitHub (origin/main)..." "White"

    $gitDir = Join-Path $RepoRoot ".git"
    if ($SkipUpdate) {
        Write-Status "INFO" "Auto-update skipped (-SkipUpdate)." "Gray"
    } elseif (-not (Test-Path $gitDir)) {
        Write-Status "INFO" "No .git repository detected. Skipping auto-update." "Gray"
    } elseif ($null -eq $gitExe) {
        Write-Status "WARN" "Git executable unavailable. Skipping auto-update." "Yellow"
    } else {
        $isOnline = Test-TcpConnectivity -HostName "github.com" -Port 443 -TimeoutMs 2000
        if (-not $isOnline) {
            Write-Status "WARN" "GitHub is unreachable (offline or timeout). Skipping update and starting locally." "Yellow"
        } else {
            $prevPrompt = $env:GIT_TERMINAL_PROMPT
            $env:GIT_TERMINAL_PROMPT = "0"
            try {
                $fetchRes = Invoke-NativeQuiet -Exe $gitExe -Arguments @(
                    "-c", "http.lowSpeedLimit=1000",
                    "-c", "http.lowSpeedTime=10",
                    "fetch", "origin", "main", "--quiet"
                )
                if ($fetchRes.ExitCode -ne 0) {
                    Write-Status "WARN" "Could not fetch origin/main (offline or auth required). Continuing with local version." "Yellow"
                } else {
                    $localRes = Invoke-NativeQuiet -Exe $gitExe -Arguments @("rev-parse", "HEAD")
                    $remoteRes = Invoke-NativeQuiet -Exe $gitExe -Arguments @("rev-parse", "origin/main")
                    if ($localRes.ExitCode -eq 0 -and $remoteRes.ExitCode -eq 0) {
                        $localHash = $localRes.Output.Trim()
                        $remoteHash = $remoteRes.Output.Trim()
                        $localShort = $localHash.Substring(0, [Math]::Min(7, $localHash.Length))
                        $remoteShort = $remoteHash.Substring(0, [Math]::Min(7, $remoteHash.Length))

                        if ($localHash -eq $remoteHash) {
                            Write-Status "OK" ("Already up to date ({0})." -f $localShort) "Green"
                        } else {
                            $ancRes = Invoke-NativeQuiet -Exe $gitExe -Arguments @("merge-base", "--is-ancestor", "HEAD", "origin/main")
                            if ($ancRes.ExitCode -eq 0) {
                                $dirtyRes = Invoke-NativeQuiet -Exe $gitExe -Arguments @("status", "--porcelain")
                                if ($dirtyRes.ExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($dirtyRes.Output)) {
                                    Write-Status "WARN" ("Update available ({0} -> {1}), but local uncommitted changes exist. Skipping pull." -f $localShort, $remoteShort) "Yellow"
                                } else {
                                    Write-Status "UPDATE" ("Pulling update {0} -> {1} from origin/main..." -f $localShort, $remoteShort) "Cyan"
                                    $pullCode = Invoke-NativePassthrough -Exe $gitExe -Arguments @(
                                        "-c", "http.lowSpeedLimit=1000",
                                        "-c", "http.lowSpeedTime=10",
                                        "pull", "--ff-only", "origin", "main"
                                    )
                                    if ($pullCode -eq 0) {
                                        $logRes = Invoke-NativeQuiet -Exe $gitExe -Arguments @("log", "-1", "--oneline")
                                        Write-Status "UPDATE" ("Updated successfully: {0}" -f $logRes.Output.Trim()) "Green"
                                    } else {
                                        Write-Status "WARN" "Fast-forward pull failed. Continuing with current local version." "Yellow"
                                    }
                                }
                            } else {
                                Write-Status "INFO" ("Local HEAD ({0}) is ahead of or diverged from origin/main ({1}). Skipping pull." -f $localShort, $remoteShort) "Gray"
                            }
                        }
                    } else {
                        Write-Status "WARN" "Could not compare HEAD with origin/main. Continuing locally." "Yellow"
                    }
                }
            } finally {
                if ($null -eq $prevPrompt) {
                    Remove-Item Env:GIT_TERMINAL_PROMPT -ErrorAction SilentlyContinue
                } else {
                    $env:GIT_TERMINAL_PROMPT = $prevPrompt
                }
            }
        }
    }

    # --- Phase C: Virtualenv & Missing Dependency Auto-Sync ------------------
    Write-Host ""
    Write-Status "INFO" "Phase C: Checking virtual environment and Python packages..." "White"

    $venvDir = Join-Path $RepoRoot ".venv"
    $venvPython = Join-Path $venvDir "Scripts\python.exe"

    if ($shouldSkipPython) {
        Write-Status "INFO" "Phase C: Skipping virtual environment and Python package checks (-SkipPython)." "Gray"
    } else {
        $requirementsFile = Join-Path $RepoRoot "requirements.txt"
        $hashFile = Join-Path $venvDir ".requirements.sha256"

        if (-not (Test-Path $venvPython)) {
            Write-Status "INSTALL" "Creating virtual environment (.venv)..." "Cyan"
            $venvArgs = @()
            $venvArgs += $pythonInfo.PrefixArgs
            $venvArgs += @("-m", "venv", $venvDir)
            $venvCode = Invoke-NativePassthrough -Exe $pythonInfo.Exe -Arguments $venvArgs
            if ($venvCode -ne 0 -or -not (Test-Path $venvPython)) {
                Write-Status "ERROR" "Failed to create .venv virtual environment." "Red"
                exit 1
            }
            Write-Status "OK" "Virtual environment created." "Green"
        }

        if (-not (Test-Path $requirementsFile)) {
            Write-Status "ERROR" ("Missing requirements file: {0}" -f $requirementsFile) "Red"
            exit 1
        }

        $currentHash = (Get-FileHash -Path $requirementsFile -Algorithm SHA256).Hash.ToUpper()
        $storedHash = ""
        if (Test-Path $hashFile) {
            $storedHash = (Get-Content -Path $hashFile -Raw).Trim().ToUpper()
        }

        $importCheck = Invoke-NativeQuiet -Exe $venvPython -Arguments @(
            "-c", "import fastapi, uvicorn, cv2, openpyxl, rapidocr_onnxruntime"
        )
        $importsOk = ($importCheck.ExitCode -eq 0)
        $hashMatches = ($currentHash -eq $storedHash)

        if (-not $hashMatches -or -not $importsOk) {
            if (-not $importsOk) {
                Write-Status "INSTALL" "Missing core Python packages detected. Installing requirements..." "Cyan"
            } else {
                Write-Status "UPDATE" "requirements.txt changed. Syncing dependencies..." "Cyan"
            }

            $pipUpgradeCode = Invoke-NativePassthrough -Exe $venvPython -Arguments @("-m", "pip", "install", "--upgrade", "pip")
            if ($pipUpgradeCode -ne 0) {
                Write-Status "WARN" "Could not upgrade pip (possibly offline). Continuing with existing pip..." "Yellow"
            }

            $pipInstallCode = Invoke-NativePassthrough -Exe $venvPython -Arguments @("-m", "pip", "install", "-r", $requirementsFile)
            if ($pipInstallCode -eq 0) {
                Set-Content -Path $hashFile -Value $currentHash -Encoding ASCII -NoNewline
                Write-Status "OK" "All Python dependencies are installed and synced." "Green"
            } else {
                if ($importsOk) {
                    Write-Status "WARN" "Failed to sync requirements.txt (possibly offline), but core packages are already installed. Continuing." "Yellow"
                } else {
                    Write-Status "ERROR" "Failed to install required Python packages. Check internet connection or Python version." "Red"
                    exit 1
                }
            }
        } else {
            Write-Status "OK" "Virtual environment and core packages are up to date." "Green"
        }
    }

    # --- Phase D: Optional Ollama GPU Setup (-InstallOllama) -----------------
    if ($InstallOllama) {
        Write-Host ""
        Write-Status "INFO" "Phase D: Setting up Ollama + qwen2.5vl:3b (GTX 1650 4 GB VRAM)..." "White"

        $ollamaExe = Find-OllamaExe
        if ($null -eq $ollamaExe) {
            if (-not (Test-WingetAvailable)) {
                Write-Status "ERROR" "Ollama not found and winget is unavailable. Download from https://ollama.com/download/windows" "Red"
                exit 1
            }
            Write-Status "INSTALL" "Ollama not found. Installing Ollama.Ollama via winget..." "Cyan"
            $null = Invoke-NativePassthrough -Exe "winget" -Arguments @(
                "install", "--id", "Ollama.Ollama", "-e", "--source", "winget",
                "--accept-package-agreements", "--accept-source-agreements"
            )
            Refresh-EnvironmentPath
            $ollamaExe = Find-OllamaExe
            if ($null -eq $ollamaExe) {
                Write-Status "ERROR" "Ollama installation finished but ollama.exe was not found. Restart your terminal or install from https://ollama.com/" "Red"
                exit 1
            }
            Write-Status "OK" ("Ollama installed: {0}" -f $ollamaExe) "Green"
        } else {
            Write-Status "OK" ("Ollama ready: {0}" -f $ollamaExe) "Green"
        }

        # Ensure Ollama daemon is listening before pulling the model
        if (-not (Test-TcpConnectivity -HostName "127.0.0.1" -Port 11434 -TimeoutMs 1000)) {
            Write-Status "INFO" "Starting Ollama service in the background..." "Gray"
            Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
            $ready = $false
            for ($i = 0; $i -lt 15; $i++) {
                Start-Sleep -Seconds 1
                if (Test-TcpConnectivity -HostName "127.0.0.1" -Port 11434 -TimeoutMs 1000) {
                    $ready = $true
                    break
                }
            }
            if (-not $ready) {
                Write-Status "WARN" "Ollama service did not respond on port 11434 yet; attempting pull anyway." "Yellow"
            }
        }

        Write-Status "INSTALL" "Pulling model qwen2.5vl:3b (~2.4 GB VRAM)..." "Cyan"
        $pullCode = Invoke-NativePassthrough -Exe $ollamaExe -Arguments @("pull", "qwen2.5vl:3b")
        if ($pullCode -ne 0) {
            Write-Status "ERROR" "Failed to pull qwen2.5vl:3b. Check internet connection and try again." "Red"
            exit 1
        }
        Write-Status "OK" "Ollama model qwen2.5vl:3b is ready." "Green"
    }

    # --- Phase E: Launch Server ----------------------------------------------
    if ($CheckOnly) {
        Write-Host ""
        Write-Status "OK" "All checks finished (-CheckOnly). Server was not started." "Green"
        exit 0
    }

    if (-not (Test-Path $venvPython)) {
        Write-Status "ERROR" ("Virtual environment Python not found at {0}. Run without -SkipPython first." -f $venvPython) "Red"
        exit 1
    }

    $lanIp = "127.0.0.1"
    $ipRes = Invoke-NativeQuiet -Exe $venvPython -Arguments @(
        "-c", "from backend.config import get_local_lan_ip; print(get_local_lan_ip())"
    )
    if ($ipRes.ExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($ipRes.Output)) {
        $lines = $ipRes.Output.Trim() -split "`r?`n"
        $candidateIp = $lines[$lines.Length - 1].Trim()
        if ($candidateIp.Length -gt 0) {
            $lanIp = $candidateIp
        }
    }

    $inboxPath = Join-Path $RepoRoot "data\inbox"

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host ("  Local URL   : http://127.0.0.1:8000") -ForegroundColor White
    Write-Host ("  Notebook URL: http://{0}:8000" -f $lanIp) -ForegroundColor Cyan
    Write-Host ("  API Docs    : http://{0}:8000/docs" -f $lanIp) -ForegroundColor White
    Write-Host ("  Inbox Folder: {0}" -f $inboxPath) -ForegroundColor White
    Write-Host ""
    Write-Host "Keep this window open while scanning or reviewing on the Notebook." -ForegroundColor Gray
    Write-Host "Press Ctrl+C to stop the server." -ForegroundColor Gray
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host ""

    $serverCode = Invoke-NativePassthrough -Exe $venvPython -Arguments @(
        "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"
    )
    exit $serverCode
} finally {
    Pop-Location
}
