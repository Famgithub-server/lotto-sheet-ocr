param(
    [switch]$ListDevices,
    [string]$OutputPath = "",
    [int]$Dpi = 300,
    [ValidateSet("Grayscale", "Color")]
    [string]$ColorMode = "Grayscale",
    [string]$DeviceId = ""
)

$ErrorActionPreference = "Stop"

function Write-ErrLine {
    param([string]$Message)
    [Console]::Error.WriteLine($Message)
}

function Set-WiaProperty {
    param(
        $Properties,
        [int]$PropertyId,
        $Value
    )
    try {
        $prop = $Properties.Item([string]$PropertyId)
        if ($null -ne $prop) {
            $prop.Value = $Value
        }
    } catch {
        # Some scanner drivers do not support or expose every WIA property.
    }
}

try {
    $deviceManager = New-Object -ComObject WIA.DeviceManager
} catch {
    Write-ErrLine "Failed to initialize WIA.DeviceManager: $($_.Exception.Message)"
    exit 1
}

# Collect connected WIA Scanner devices (Type -eq 1)
$scanners = @()
foreach ($info in $deviceManager.DeviceInfos) {
    if ($info.Type -eq 1) {
        $name = ""
        try {
            $nameProp = $info.Properties.Item("Name")
            if ($null -ne $nameProp) {
                $name = [string]$nameProp.Value
            }
        } catch {
            $name = ""
        }
        if ([string]::IsNullOrWhiteSpace($name)) {
            $name = [string]$info.DeviceID
        }
        $scanners += [pscustomobject]@{
            id   = [string]$info.DeviceID
            name = $name
            info = $info
        }
    }
}

if ($ListDevices) {
    if ($scanners.Count -eq 0) {
        Write-Output "[]"
        exit 0
    }
    $publicList = @()
    foreach ($s in $scanners) {
        $publicList += [pscustomobject]@{
            id   = $s.id
            name = $s.name
        }
    }
    if ($publicList.Count -eq 1) {
        $singleJson = $publicList[0] | ConvertTo-Json -Compress
        Write-Output "[$singleJson]"
    } else {
        Write-Output (ConvertTo-Json -InputObject $publicList -Compress)
    }
    exit 0
}

if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    Write-ErrLine "OutputPath is required when -ListDevices is not specified."
    exit 1
}

if ($Dpi -lt 75 -or $Dpi -gt 1200) {
    Write-ErrLine "Dpi must be between 75 and 1200 (got $Dpi)."
    exit 1
}

if ($scanners.Count -eq 0) {
    Write-ErrLine "No WIA scanner device found. Please check power and USB/network connection."
    exit 2
}

$selected = $null
if (-not [string]::IsNullOrWhiteSpace($DeviceId)) {
    foreach ($s in $scanners) {
        if ($s.id -eq $DeviceId) {
            $selected = $s
            break
        }
    }
    if ($null -eq $selected) {
        Write-ErrLine "Requested scanner DeviceId '$DeviceId' was not found."
        exit 2
    }
} else {
    $selected = $scanners[0]
}

try {
    $device = $selected.info.Connect()
    if ($null -eq $device -or $device.Items.Count -lt 1) {
        Write-ErrLine "Scanner '$($selected.name)' returned no scannable items."
        exit 3
    }
    $item = $device.Items.Item(1)

    # WIA Item Properties:
    # 6146 (Current Intent): 2 = Grayscale, 1 = Color
    # 6147 (Horizontal Resolution): DPI
    # 6148 (Vertical Resolution): DPI
    $intent = if ($ColorMode -eq "Color") { 1 } else { 2 }
    Set-WiaProperty -Properties $item.Properties -PropertyId 6146 -Value $intent
    Set-WiaProperty -Properties $item.Properties -PropertyId 6147 -Value $Dpi
    Set-WiaProperty -Properties $item.Properties -PropertyId 6148 -Value $Dpi

    $jpegFormatId = "{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}"
    $image = $null
    try {
        $image = $item.Transfer($jpegFormatId)
    } catch {
        # Fallback to device default transfer format and convert to JPEG via WIA.ImageProcess
        $image = $item.Transfer()
    }

    if ($null -eq $image) {
        Write-ErrLine "Scanner transfer returned no image data."
        exit 3
    }

    if ($image.FormatID -ne $jpegFormatId) {
        try {
            $imgProc = New-Object -ComObject WIA.ImageProcess
            $imgProc.Filters.Add($imgProc.FilterInfos.Item("Convert").FilterID) | Out-Null
            $imgProc.Filters.Item(1).Properties.Item("FormatID").Value = $jpegFormatId
            $imgProc.Filters.Item(1).Properties.Item("Quality").Value = 92
            $image = $imgProc.Apply($image)
        } catch {
            # Keep original format if Convert filter fails on this system
        }
    }

    $resolvedOut = [System.IO.Path]::GetFullPath($OutputPath)
    $parentDir = [System.IO.Path]::GetDirectoryName($resolvedOut)
    if (-not [string]::IsNullOrWhiteSpace($parentDir) -and -not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
    }
    if (Test-Path -LiteralPath $resolvedOut) {
        Remove-Item -LiteralPath $resolvedOut -Force
    }

    $image.SaveFile($resolvedOut)
    if (-not (Test-Path -LiteralPath $resolvedOut)) {
        Write-ErrLine "Scan completed but output file was not created: $resolvedOut"
        exit 3
    }

    Write-Output $resolvedOut
    exit 0
} catch {
    Write-ErrLine "WIA scan failed on '$($selected.name)': $($_.Exception.Message)"
    exit 3
}
