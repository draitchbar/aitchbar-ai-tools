#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Sign in to OneNote (read-only, personal Microsoft account) with the OAuth device-code flow.

.DESCRIPTION
    In a terminal:   pwsh Connect-OneNote.ps1           (shows the code, waits for you to sign in)
    From Claude:     pwsh Connect-OneNote.ps1 -Start    (prints the code and returns immediately)
                     pwsh Connect-OneNote.ps1 -Wait     (run in background; finishes when you have signed in)
    Sign out:        pwsh Connect-OneNote.ps1 -SignOut

    The refresh token is cached in token.json in a folder only you can read:
      Windows:      %LOCALAPPDATA%\onenote-graph\
      Linux/macOS:  $XDG_CONFIG_HOME/onenote-graph/ or ~/.config/onenote-graph/  (dir 700, file 600)
    Tokens are never printed.
#>
#Requires -Version 7.0
[CmdletBinding(DefaultParameterSetName = 'Both')]
param(
    [Parameter(ParameterSetName = 'Start')][switch]$Start,
    [Parameter(ParameterSetName = 'Wait')][switch]$Wait,
    [Parameter(ParameterSetName = 'SignOut')][switch]$SignOut
)
. (Join-Path $PSScriptRoot 'OneNote.Common.ps1')

function Start-DeviceCode {
    try {
        $dc = Invoke-RestMethod -Method Post -Uri "$script:AuthBase/devicecode" -Body @{
            client_id = $script:ClientId
            scope     = $script:RequestScope
        }
    } catch {
        $e = Get-ErrorBody $_
        throw "Could not start sign-in ($($e.error): $($e.error_description))"
    }
    $pending = [ordered]@{
        device_code = $dc.device_code
        interval    = [int]$dc.interval
        expires_at  = [DateTimeOffset]::UtcNow.AddSeconds([int]$dc.expires_in).ToUnixTimeSeconds()
    }
    Write-PrivateFile $script:PendingPath ($pending | ConvertTo-Json)
    Write-Output $dc.message
    Write-Output "Code expires at $([DateTimeOffset]::FromUnixTimeSeconds($pending.expires_at).ToLocalTime().ToString('HH:mm'))."
}

function Wait-DeviceCode {
    if (-not (Test-Path $script:PendingPath)) { throw 'No sign-in in progress. Run with -Start first.' }
    $pending = Get-Content $script:PendingPath -Raw | ConvertFrom-Json
    $interval = [int]$pending.interval
    try {
        while ($true) {
            if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -gt [long]$pending.expires_at) {
                throw 'Sign-in code expired. Start again.'
            }
            Start-Sleep -Seconds $interval
            try {
                $resp = Invoke-RestMethod -Method Post -Uri "$script:AuthBase/token" -Body @{
                    grant_type  = 'urn:ietf:params:oauth:grant-type:device_code'
                    client_id   = $script:ClientId
                    device_code = $pending.device_code
                }
                break
            } catch {
                $e = Get-ErrorBody $_
                if ($e.error -eq 'authorization_pending') { continue }
                if ($e.error -eq 'slow_down') { $interval += 5; continue }
                throw "Sign-in failed ($($e.error): $($e.error_description))"
            }
        }
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $script:PendingPath
    }
    $scope = Save-Token $resp
    Write-Output "Signed in. Granted scope: $scope"
    $nb = Get-GraphCollection 'me/onenote/notebooks?$select=displayName'
    Write-Output "Test OK: $($nb.Count) notebook(s): $(($nb | ForEach-Object displayName) -join ', ')"
}

switch ($PSCmdlet.ParameterSetName) {
    'SignOut' {
        Remove-Item -Force -ErrorAction SilentlyContinue $script:TokenPath, $script:PendingPath
        Write-Output 'Signed out (cached token deleted). To also revoke access: https://account.live.com/consent/Manage'
    }
    'Start' { Start-DeviceCode }
    'Wait'  { Wait-DeviceCode }
    'Both'  { Start-DeviceCode; Wait-DeviceCode }
}
