# Shared helpers for read-only OneNote access via Microsoft Graph (personal Microsoft account).
# Dot-source this file. It defines variables and functions only.
#
# Read-only guarantees enforced here:
#   1. Only Notes.Read (+ offline_access) is requested.
#   2. A token response is accepted only if its scopes are exactly Notes.Read plus OIDC/offline scopes.
#   3. Invoke-Graph only issues HTTP GET, and only to https://graph.microsoft.com/.
# Tokens are never written to stdout/stderr.
#
# Runs on PowerShell 7+ on Windows, Linux and macOS.
# Token cache: Windows %LOCALAPPDATA%\onenote-graph (ACL: current user only);
#              Linux/macOS $XDG_CONFIG_HOME/onenote-graph or ~/.config/onenote-graph (dir 700, files 600).

#Requires -Version 7.0
$ErrorActionPreference = 'Stop'

# UTF-8 on stdout everywhere, so note titles such as "Møde" survive a pipe on Windows too.
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$script:ClientId    = '14d82eec-204b-4c2f-b7e8-296a70dab67e'   # Microsoft Graph Command Line Tools (public client)
$script:AuthBase    = 'https://login.microsoftonline.com/consumers/oauth2/v2.0'
$script:RequestScope = 'https://graph.microsoft.com/Notes.Read offline_access'
$script:GraphRoot   = 'https://graph.microsoft.com/v1.0'

$script:StateDir    = Join-Path $(
    if ($IsWindows)               { $env:LOCALAPPDATA }
    elseif ($env:XDG_CONFIG_HOME) { $env:XDG_CONFIG_HOME }
    else                          { Join-Path $HOME '.config' }
) 'onenote-graph'
$script:TokenPath   = Join-Path $script:StateDir 'token.json'
$script:PendingPath = Join-Path $script:StateDir 'pending.json'
$script:ConnectScript = Join-Path $PSScriptRoot 'Connect-OneNote.ps1'
$script:SignInHint  = "Not signed in. Sign in with: pwsh `"$script:ConnectScript`" -Start (then -Wait), or run 'pwsh `"$script:ConnectScript`"' in a terminal."

$script:MaxRetryWaitSeconds = 30

function Protect-StateDir {
    # Make the token folder readable by the current user only.
    New-Item -ItemType Directory -Force -Path $script:StateDir | Out-Null
    if ($IsWindows) {
        # Drop inherited permissions and grant only the current user (by SID); new files inherit this.
        $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $out = & icacls.exe $script:StateDir /inheritance:r /grant:r "*${sid}:(OI)(CI)F" 2>&1
        if ($LASTEXITCODE -ne 0) { throw "Could not restrict permissions on $($script:StateDir): $out" }
    } else {
        chmod 700 -- $script:StateDir
    }
}

function Write-PrivateFile([string]$Path, [string]$Content) {
    Protect-StateDir
    # Write to a private temp file in the same directory, then rename over the target (atomic).
    $tmp = Join-Path $script:StateDir ".tmp-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType File -Path $tmp | Out-Null
    try {
        if (-not $IsWindows) { chmod 600 -- $tmp }
        Set-Content -Path $tmp -Value $Content -NoNewline
        [System.IO.File]::Move($tmp, $Path, $true)
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmp
    }
}

function Assert-ReadOnlyScopes([string]$ScopeString) {
    $scopes = @($ScopeString -split '\s+' | Where-Object { $_ } | ForEach-Object { $_ -replace '^https://graph\.microsoft\.com/', '' })
    $extra = @($scopes | Where-Object { $_ -notin 'Notes.Read', 'offline_access', 'openid', 'profile', 'email' })
    if ('Notes.Read' -notin $scopes -or $extra.Count) {
        throw "Refusing token: expected only Notes.Read, got [$($scopes -join ', ')]. " +
              'Review granted app permissions at https://account.live.com/consent/Manage.'
    }
}

function Save-Token($Response, [string]$FallbackRefreshToken) {
    Assert-ReadOnlyScopes $Response.scope
    $tok = [ordered]@{
        access_token  = $Response.access_token
        refresh_token = $Response.refresh_token ?? $FallbackRefreshToken
        scope         = $Response.scope
        expires_at    = [DateTimeOffset]::UtcNow.AddSeconds([int]$Response.expires_in - 120).ToUnixTimeSeconds()
    }
    Write-PrivateFile $script:TokenPath ($tok | ConvertTo-Json)
    $tok.scope
}

function Get-ErrorBody($ErrorRecord) {
    $msg = $ErrorRecord.ErrorDetails.Message
    if ($msg) { try { return $msg | ConvertFrom-Json } catch { } }
    [pscustomobject]@{ error = 'unknown'; error_description = ($msg ?? $ErrorRecord.Exception.Message) }
}

function Get-AccessToken([switch]$ForceRefresh) {
    if (-not (Test-Path $script:TokenPath)) { throw $script:SignInHint }
    $tok = Get-Content $script:TokenPath -Raw | ConvertFrom-Json
    if (-not $ForceRefresh -and [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt [long]$tok.expires_at) {
        return $tok.access_token
    }
    try {
        $resp = Invoke-RestMethod -Method Post -Uri "$script:AuthBase/token" -Body @{
            client_id     = $script:ClientId
            grant_type    = 'refresh_token'
            refresh_token = $tok.refresh_token
            scope         = $script:RequestScope
        }
    } catch {
        $e = Get-ErrorBody $_
        throw "Token refresh failed ($($e.error): $($e.error_description)). $script:SignInHint"
    }
    Save-Token $resp $tok.refresh_token | Out-Null
    $resp.access_token
}

function Get-StatusCode($ErrorRecord) {
    $r = $ErrorRecord.Exception.Response
    if ($r) { [int]$r.StatusCode } else { 0 }
}

function Get-RetryWait($ErrorRecord, [int]$Attempt) {
    $wait = [math]::Pow(2, $Attempt)
    $ra = $ErrorRecord.Exception.Response.Headers.RetryAfter
    if ($ra.Delta)   { $wait = $ra.Delta.TotalSeconds }
    elseif ($ra.Date) { $wait = ($ra.Date - [DateTimeOffset]::UtcNow).TotalSeconds }
    [int][math]::Ceiling([math]::Max(1, $wait))
}

function Invoke-Graph {
    <# HTTP GET a Graph URL (absolute, or relative to v1.0). -OutFile saves the body; -Raw returns it as a string. #>
    param(
        [Parameter(Mandatory)][string]$Uri,
        [string]$OutFile,
        [switch]$Raw
    )
    if ($Uri -notmatch '^https://') { $Uri = "$script:GraphRoot/$($Uri.TrimStart('/'))" }
    if ($Uri -notmatch '^https://graph\.microsoft\.com/') { throw "Refusing to send token to non-Graph URL: $Uri" }

    $refreshed = $false
    for ($attempt = 1; ; $attempt++) {
        $headers = @{ Authorization = "Bearer $(Get-AccessToken -ForceRefresh:$refreshed)" }
        try {
            if ($OutFile) { Invoke-WebRequest -Method Get -Uri $Uri -Headers $headers -OutFile $OutFile | Out-Null; return }
            if ($Raw)     { return [string](Invoke-WebRequest -Method Get -Uri $Uri -Headers $headers).Content }
            return Invoke-RestMethod -Method Get -Uri $Uri -Headers $headers
        } catch {
            $status = Get-StatusCode $_
            if ($status -eq 401 -and -not $refreshed) { $refreshed = $true; continue }
            if ($status -in 0, 429, 500, 502, 503, 504 -and $attempt -lt 4) {
                $wait = Get-RetryWait $_ $attempt
                if ($wait -gt $script:MaxRetryWaitSeconds) {
                    throw "Graph is throttling (HTTP $status, retry after ${wait}s). Try again later."
                }
                Start-Sleep -Seconds $wait
                continue
            }
            $e = Get-ErrorBody $_
            $detail = $e.error.message ?? $e.error_description ?? $_.Exception.Message
            throw "Graph GET $Uri failed (HTTP $status): $detail"
        }
    }
}

function Get-GraphCollection([string]$Uri, [int]$Max = [int]::MaxValue) {
    $items = [System.Collections.Generic.List[object]]::new()
    while ($Uri -and $items.Count -lt $Max) {
        $r = Invoke-Graph $Uri
        foreach ($v in $r.value) {
            if ($items.Count -ge $Max) { break }
            $items.Add($v)
        }
        $Uri = $r.'@odata.nextLink'
    }
    , $items.ToArray()
}

function ConvertTo-Query([System.Collections.Specialized.OrderedDictionary]$Params) {
    '?' + (($Params.GetEnumerator() | ForEach-Object { "$($_.Key)=$([uri]::EscapeDataString([string]$_.Value))" }) -join '&')
}

function Get-FirstNonNull {
    # Like PowerShell 7's ?? operator; used in the entry scripts so they still parse under 5.1
    # and reach their #Requires -Version 7.0 message instead of a syntax error.
    foreach ($v in $args) { if ($null -ne $v) { return $v } }
}
