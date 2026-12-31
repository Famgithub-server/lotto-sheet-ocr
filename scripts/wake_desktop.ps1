param(
    [Parameter(Mandatory=$true)]
    [string]$MacAddress,

    [Parameter(Mandatory=$true)]
    [string]$DesktopIp,

    [int]$Port = 8000,
    [int]$TimeoutSeconds = 90,
    [string]$BroadcastIp = "255.255.255.255",
    [int]$WolPort = 9,
    [string]$TaskName = "LottoOCRServer"
)

$ErrorActionPreference = "Stop"

# Ensure Thai text renders cleanly in Windows PowerShell 5.1 console windows
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
    # Ignore if host does not allow changing OutputEncoding
}

function Show-ThaiAlert {
    param(
        [string]$Message,
        [string]$Title = "Lotto Sheet OCR",
        [string]$Severity = "Warning"
    )
    $color = if ($Severity -eq "Error") { "Red" } else { "Yellow" }
    Write-Host ""
    Write-Host "[$Severity] $Message" -ForegroundColor $color

    if ([Environment]::UserInteractive) {
        try {
            Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
            $icon = [System.Windows.Forms.MessageBoxIcon]::Warning
            if ($Severity -eq "Error") {
                $icon = [System.Windows.Forms.MessageBoxIcon]::Error
            } elseif ($Severity -eq "Info") {
                $icon = [System.Windows.Forms.MessageBoxIcon]::Information
            }
            $null = [System.Windows.Forms.MessageBox]::Show(
                $Message,
                $Title,
                [System.Windows.Forms.MessageBoxButtons]::OK,
                $icon
            )
        } catch {
            # Fallback to console output only (already printed above)
        }
    }
}

function Test-ServerHealth {
    param([string]$Url)
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Test-DesktopPing {
    param([string]$Ip)
    try {
        return [bool](Test-Connection -ComputerName $Ip -Count 1 -Quiet -ErrorAction SilentlyContinue)
    } catch {
        return $false
    }
}

function Start-RemoteServerTask {
    param(
        [string]$Ip,
        [string]$Name
    )
    Write-Host "Attempting to start remote task '$Name' on $Ip ..." -ForegroundColor Cyan
    $prevPref = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $output = & schtasks.exe /run /S $Ip /TN $Name 2>&1
        $exitCode = $LASTEXITCODE
        if ($exitCode -eq 0) {
            Write-Host "[OK] Remote start command sent successfully." -ForegroundColor Green
            return $true
        } else {
            Write-Host "[WARN] Remote schtasks returned exit code ${exitCode}: $output" -ForegroundColor Yellow
            return $false
        }
    } catch {
        Write-Host "[WARN] Could not invoke remote schtasks: $($_.Exception.Message)" -ForegroundColor Yellow
        return $false
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

# Normalize and validate MAC address (accepts AA:BB:CC:DD:EE:FF, AA-BB-..., AABB...)
$cleanMac = ($MacAddress -replace "[:\-.\s]", "").ToUpper()
if ($cleanMac -notmatch "^[0-9A-F]{12}$") {
    Write-Host "[ERROR] Invalid MAC address: '$MacAddress'. Expected 12 hex digits (e.g. AA:BB:CC:DD:EE:FF)." -ForegroundColor Red
    exit 1
}

$healthUrl = "http://${DesktopIp}:${Port}/api/health"
$appUrl = "http://${DesktopIp}:${Port}/"

# ============================================================================
# STEP 1: Check if Lotto OCR Server is ALREADY running
# ============================================================================
Write-Host "Step 1/3: Checking if server is already running ($healthUrl)..." -ForegroundColor Cyan
if (Test-ServerHealth -Url $healthUrl) {
    Write-Host "[OK] Server is already online! Opening $appUrl ..." -ForegroundColor Green
    Start-Process $appUrl
    exit 0
}

# ============================================================================
# STEP 2: Check if Desktop PC is ALREADY ON (Ping succeeds, server stopped)
# ============================================================================
Write-Host "Step 2/3: Checking if Desktop PC ($DesktopIp) is already powered on..." -ForegroundColor Cyan
if (Test-DesktopPing -Ip $DesktopIp) {
    Write-Host "[INFO] Desktop PC is ON, but the Lotto OCR server is not running." -ForegroundColor Yellow
    $null = Start-RemoteServerTask -Ip $DesktopIp -Name $TaskName

    $remoteWaitSeconds = 25
    Write-Host "Waiting up to ${remoteWaitSeconds}s for server to come online..." -ForegroundColor Yellow
    $remoteDeadline = (Get-Date).AddSeconds($remoteWaitSeconds)
    while ((Get-Date) -lt $remoteDeadline) {
        if (Test-ServerHealth -Url $healthUrl) {
            Write-Host ""
            Write-Host "[OK] Desktop server is online! Opening $appUrl ..." -ForegroundColor Green
            Start-Process $appUrl
            exit 0
        }
        Write-Host "." -NoNewline
        Start-Sleep -Seconds 2
    }

    Show-ThaiAlert -Severity "Warning" -Title "Lotto Sheet OCR - Server Offline" -Message "เครื่อง Desktop เปิดอยู่แล้ว แต่ไม่สามารถสั่งเปิดเซิร์ฟเวอร์จากระยะไกลได้ — กรุณาดับเบิลคลิก scripts\start_server.bat บนเครื่อง Desktop (หรือรัน install_autostart.bat ไว้ครั้งเดียว)"
    exit 3
}

# ============================================================================
# STEP 3: Desktop PC is OFF -> Send Wake-on-LAN Magic Packet & wait
# ============================================================================
$macBytes = for ($i = 0; $i -lt 12; $i += 2) {
    [Convert]::ToByte($cleanMac.Substring($i, 2), 16)
}
# Magic Packet: 6 bytes of 0xFF followed by 16 repetitions of MAC address
$packet = [byte[]](,0xFF * 6) + ($macBytes * 16)

Write-Host "Step 3/3: Desktop PC is OFF. Sending Wake-on-LAN Magic Packet to $MacAddress ($BroadcastIp`:$WolPort)..." -ForegroundColor Cyan
$udp = New-Object System.Net.Sockets.UdpClient
$udp.EnableBroadcast = $true
try {
    $null = $udp.Send($packet, $packet.Length, $BroadcastIp, $WolPort)
    # Also send to UDP port 7 as a compatibility fallback
    $null = $udp.Send($packet, $packet.Length, $BroadcastIp, 7)
} finally {
    $udp.Close()
}

Write-Host "Waiting for Desktop PC & server at $healthUrl (timeout: ${TimeoutSeconds}s)..." -ForegroundColor Yellow
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$desktopRespondedToPing = $false
$pingFirstSeenAt = $null
$remoteStartAttempted = $false

while ((Get-Date) -lt $deadline) {
    if (Test-ServerHealth -Url $healthUrl) {
        Write-Host ""
        Write-Host "[OK] Desktop server is online! Opening $appUrl ..." -ForegroundColor Green
        Start-Process $appUrl
        exit 0
    }

    if (Test-DesktopPing -Ip $DesktopIp) {
        if (-not $desktopRespondedToPing) {
            $desktopRespondedToPing = $true
            $pingFirstSeenAt = Get-Date
            Write-Host ""
            Write-Host "[INFO] Desktop PC responded to ping! Waiting for server startup..." -ForegroundColor Cyan
        } elseif ((-not $remoteStartAttempted) -and (((Get-Date) - $pingFirstSeenAt).TotalSeconds -ge 20)) {
            $remoteStartAttempted = $true
            Write-Host ""
            Write-Host "[INFO] Server not up 20s after ping. Trying remote task fallback..." -ForegroundColor Yellow
            $null = Start-RemoteServerTask -Ip $DesktopIp -Name $TaskName
        }
    }

    Write-Host "." -NoNewline
    Start-Sleep -Seconds 2
}

if (-not $desktopRespondedToPing) {
    Show-ThaiAlert -Severity "Error" -Title "Lotto Sheet OCR - Wake Failed" -Message "เปิดคอม Desktop ไม่สำเร็จ! กรุณาเปิดสวิตช์ปลั๊กไฟคอม Desktop หน่อยครับ (และตรวจสอบสาย LAN / การตั้งค่า Wake-on-LAN ใน BIOS)"
    exit 2
} else {
    Show-ThaiAlert -Severity "Warning" -Title "Lotto Sheet OCR - Server Timeout" -Message "คอม Desktop เปิดติดแล้ว แต่เซิร์ฟเวอร์ยังไม่พร้อมใช้งาน กรุณาตรวจสอบหน้าต่าง start_server.bat บนเครื่อง Desktop"
    exit 3
}
