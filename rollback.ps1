#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Restores the RZ616 Wi-Fi 6E 160MHz adapter advanced properties, RSC, TCP/IP,
    MMCSS, WLAN AutoConfig, and Power Plan wireless settings from wifi_backup.json.
.NOTES
    Generated on 2026-12-02 before applying any CS2 latency optimizations.
    Run from an elevated (Administrator) PowerShell prompt:
        powershell -ExecutionPolicy Bypass -File .\rollback.ps1
#>

$ErrorActionPreference = "Continue"

$backupPath = Join-Path $PSScriptRoot "wifi_backup.json"
if (-not (Test-Path $backupPath)) {
    Write-Error "Backup file not found at: $backupPath"
    exit 1
}

$backup = [System.IO.File]::ReadAllText($backupPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
$adapterName = $backup.Adapter.Name

Write-Host "Restoring Wi-Fi adapter settings for '$adapterName' ($($backup.Adapter.InterfaceDescription))..." -ForegroundColor Cyan

# 1. Restore all 17 adapter advanced properties by RegistryKeyword/RegistryValue (locale-safe)
foreach ($prop in $backup.AdvancedProperties) {
    $regVal = if ($prop.RegistryValue -is [System.Array]) { $prop.RegistryValue[0] } else { $prop.RegistryValue }
    try {
        Set-NetAdapterAdvancedProperty -Name $adapterName -RegistryKeyword $prop.RegistryKeyword -RegistryValue $regVal -NoRestart -ErrorAction Stop
        Write-Host "  [OK] $($prop.RegistryKeyword) -> $regVal ($($prop.DisplayValue))"
    } catch {
        Write-Warning "  [WARN] Could not restore $($prop.RegistryKeyword): $($_.Exception.Message)"
    }
}

# 2. Restore Receive Segment Coalescing (RSC) on adapter and global TCP stack
Write-Host "Restoring Receive Segment Coalescing (RSC)..." -ForegroundColor Cyan
if ($backup.Rsc.IPv4Enabled) { Enable-NetAdapterRsc -Name $adapterName -IPv4 -NoRestart -ErrorAction SilentlyContinue } else { Disable-NetAdapterRsc -Name $adapterName -IPv4 -NoRestart -ErrorAction SilentlyContinue }
if ($backup.Rsc.IPv6Enabled) { Enable-NetAdapterRsc -Name $adapterName -IPv6 -NoRestart -ErrorAction SilentlyContinue } else { Disable-NetAdapterRsc -Name $adapterName -IPv6 -NoRestart -ErrorAction SilentlyContinue }
netsh int tcp set global rsc=$($backup.TcpGlobal.ReceiveSegmentCoalescing) | Out-Null

# 3. Restore global TCP/IP settings
Write-Host "Restoring Windows TCP/IP global settings..." -ForegroundColor Cyan
netsh int tcp set global autotuninglevel=$($backup.TcpGlobal.AutoTuningLevel) | Out-Null
netsh int tcp set global ecncapability=$($backup.TcpGlobal.EcnCapability) | Out-Null
netsh int tcp set global timestamps=$($backup.TcpGlobal.Timestamps) | Out-Null
netsh int tcp set global nonsackrttresiliency=$($backup.TcpGlobal.NonSackRttResiliency) | Out-Null
netsh int tcp set global rss=$($backup.TcpGlobal.ReceiveSideScaling) | Out-Null
netsh int tcp set global pacingprofile=$($backup.TcpGlobal.PacingProfile) | Out-Null
Set-NetTCPSetting -SettingName Internet -Timestamps Allowed -EcnCapability Disabled -AutoTuningLevelLocal Normal -ErrorAction SilentlyContinue
Set-NetTCPSetting -SettingName InternetCustom -Timestamps Allowed -EcnCapability Disabled -AutoTuningLevelLocal Normal -ErrorAction SilentlyContinue

# 4. Restore per-interface TCP Nagle registry keys (originally absent -> remove if created)
Write-Host "Restoring per-interface TCP/IP registry keys..." -ForegroundColor Cyan
$ifPath = $backup.TcpipInterface.RegistryPath
if (Test-Path $ifPath) {
    foreach ($name in @("TcpAckFrequency", "TCPNoDelay", "TcpDelAckTicks")) {
        $origVal = $backup.TcpipInterface.$name
        if ($null -eq $origVal) {
            Remove-ItemProperty -Path $ifPath -Name $name -ErrorAction SilentlyContinue
        } else {
            Set-ItemProperty -Path $ifPath -Name $name -Value $origVal -Type DWord
        }
    }
}

# 5. Restore MMCSS (Multimedia Class Scheduler Service) registry values
Write-Host "Restoring MMCSS registry settings..." -ForegroundColor Cyan
$sysProfPath = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
$gamesPath   = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games"
Set-ItemProperty -Path $sysProfPath -Name "NetworkThrottlingIndex" -Value ([int]$backup.Mmcss.SystemProfile.NetworkThrottlingIndex) -Type DWord
Set-ItemProperty -Path $sysProfPath -Name "SystemResponsiveness"   -Value ([int]$backup.Mmcss.SystemProfile.SystemResponsiveness)   -Type DWord
Set-ItemProperty -Path $gamesPath   -Name "GPU Priority"           -Value ([int]$backup.Mmcss.Games.'GPU Priority')                 -Type DWord
Set-ItemProperty -Path $gamesPath   -Name "Priority"               -Value ([int]$backup.Mmcss.Games.Priority)                       -Type DWord
Set-ItemProperty -Path $gamesPath   -Name "Scheduling Category"    -Value ([string]$backup.Mmcss.Games.'Scheduling Category')       -Type String
Set-ItemProperty -Path $gamesPath   -Name "SFIO Priority"          -Value ([string]$backup.Mmcss.Games.'SFIO Priority')             -Type String

# 6. Restore WLAN AutoConfig & Power Plan Wireless Adapter settings
Write-Host "Restoring WLAN AutoConfig and Power Plan wireless settings..." -ForegroundColor Cyan
$autoCfg = if ($backup.WlanConnection.AutoConfigEnabled) { "yes" } else { "no" }
netsh wlan set autoconfig enabled=$autoCfg interface="$adapterName" | Out-Null

$scheme = $backup.PowerPlan.ActiveSchemeGuid
$sub    = $backup.PowerPlan.WirelessPowerSubgroupGuid
$set    = $backup.PowerPlan.WirelessPowerSettingGuid
powercfg /setacvalueindex $scheme $sub $set $backup.PowerPlan.ACIndex | Out-Null
powercfg /setdcvalueindex $scheme $sub $set $backup.PowerPlan.DCIndex | Out-Null
powercfg /setactive $scheme | Out-Null

# 7. Restart adapter once so all driver-level changes take effect cleanly
Write-Host "Restarting adapter '$adapterName'..." -ForegroundColor Cyan
Restart-NetAdapter -Name $adapterName -ErrorAction SilentlyContinue

Write-Host "`nRollback complete! A reboot is recommended for MMCSS and per-interface TCP registry changes to fully revert." -ForegroundColor Green
