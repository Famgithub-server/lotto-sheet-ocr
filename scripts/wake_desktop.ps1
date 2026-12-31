param(
    [Parameter(Mandatory=$true)]
    [string]$MacAddress,

    [Parameter(Mandatory=$true)]
    [string]$DesktopIp,

    [int]$Port = 8000,
    [int]$TimeoutSeconds = 120,
    [string]$BroadcastIp = "255.255.255.255",
    [int]$WolPort = 9
)

$ErrorActionPreference = "Stop"

# Normalize and validate MAC address (accepts AA:BB:CC:DD:EE:FF, AA-BB-..., AABB...)
$cleanMac = ($MacAddress -replace "[:\-.\s]", "").ToUpper()
if ($cleanMac -notmatch "^[0-9A-F]{12}$") {
    Write-Host "[ERROR] Invalid MAC address: '$MacAddress'. Expected 12 hex digits (e.g. AA:BB:CC:DD:EE:FF)." -ForegroundColor Red
    exit 1
}

$macBytes = for ($i = 0; $i -lt 12; $i += 2) {
    [Convert]::ToByte($cleanMac.Substring($i, 2), 16)
}

# Build Wake-on-LAN Magic Packet: 6 bytes of 0xFF followed by 16 repetitions of MAC address
$packet = [byte[]](,0xFF * 6) + ($macBytes * 16)

Write-Host "Sending Wake-on-LAN Magic Packet to $MacAddress ($BroadcastIp`:$WolPort)..." -ForegroundColor Cyan
$udp = New-Object System.Net.Sockets.UdpClient
$udp.EnableBroadcast = $true
try {
    $null = $udp.Send($packet, $packet.Length, $BroadcastIp, $WolPort)
    # Also send to UDP port 7 as a compatibility fallback
    $null = $udp.Send($packet, $packet.Length, $BroadcastIp, 7)
} finally {
    $udp.Close()
}

$healthUrl = "http://${DesktopIp}:${Port}/api/health"
$appUrl = "http://${DesktopIp}:${Port}/"

Write-Host "Waiting for Desktop PC server at $healthUrl (timeout: ${TimeoutSeconds}s)..." -ForegroundColor Yellow
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)

while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -eq 200) {
            Write-Host "[OK] Desktop server is online! Opening $appUrl ..." -ForegroundColor Green
            Start-Process $appUrl
            exit 0
        }
    } catch {
        # Desktop is still booting or server is starting
    }
    Write-Host "." -NoNewline
    Start-Sleep -Seconds 2
}

Write-Host ""
Write-Host "[TIMEOUT] Desktop server did not respond within ${TimeoutSeconds}s." -ForegroundColor Red
Write-Host "Check BIOS/Device Manager WoL settings, Ethernet cable, MAC/IP config, and autostart." -ForegroundColor Yellow
exit 2
