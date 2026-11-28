#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Read-only OneNote access via Microsoft Graph. Output is compact JSON on stdout.

.EXAMPLE
    onenote.ps1 status
    onenote.ps1 notebooks
    onenote.ps1 sections [-Id <notebookId>]
    onenote.ps1 pages -Id <sectionId> [-Top 50]
    onenote.ps1 recent [-Top 20]
    onenote.ps1 search -Query "meeting" [-Top 50]
    onenote.ps1 page -Id <pageId> -OutDir <dir> [-NoAttachments] [-NoImages]
    onenote.ps1 section-export -Id <sectionId> -OutDir <dir> [-NoAttachments] [-NoImages]
#>
#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('status', 'notebooks', 'sections', 'pages', 'recent', 'search', 'page', 'section-export')]
    [string]$Command,
    [string]$Id,
    [string]$Query,
    [int]$Top = 0,
    [string]$OutDir,
    [switch]$NoAttachments,
    [switch]$NoImages
)
. (Join-Path $PSScriptRoot 'OneNote.Common.ps1')

$PageSelect = 'id,title,createdDateTime,lastModifiedDateTime'
$PageExpand = 'parentSection($select=displayName),parentNotebook($select=displayName)'

$MimeExt = @{
    'image/png' = 'png'; 'image/jpeg' = 'jpg'; 'image/jpg' = 'jpg'; 'image/gif' = 'gif'
    'image/bmp' = 'bmp'; 'image/tiff' = 'tiff'; 'image/svg+xml' = 'svg'; 'image/webp' = 'webp'
    'image/emf' = 'emf'; 'image/x-emf' = 'emf'; 'application/pdf' = 'pdf'
}

function Out-Json($Value) { ConvertTo-Json -InputObject $Value -Depth 8 -Compress }

function Get-Max([int]$Default) { if ($Top -gt 0) { $Top } else { $Default } }

function Assert-Param([string]$Name, $Value) { if (-not $Value) { throw "-$Name is required for '$Command'" } }

function Format-Page($p) {
    [ordered]@{
        id       = $p.id
        title    = $p.title
        created  = $p.createdDateTime
        modified = $p.lastModifiedDateTime
        section  = $p.parentSection.displayName
        notebook = $p.parentNotebook.displayName
    }
}

function Get-SafeName([string]$Name, [int]$MaxLength = 80) {
    # Strip any directory part, path separators, control chars and leading dots: names come from note content.
    $n = ($Name -replace '\\', '/').Split('/')[-1]
    $n = ($n -replace '[:*?"<>|\x00-\x1f]', '_').Trim().TrimStart('.').Trim()
    if (-not $n) { $n = 'untitled' }
    if ($n.Length -gt $MaxLength) {
        $ext = [IO.Path]::GetExtension($n)
        if ($ext.Length -gt 10) { $ext = '' }
        $n = $n.Substring(0, $MaxLength - $ext.Length).Trim() + $ext
    }
    # Windows: no trailing dots/spaces, and no reserved device names (CON, NUL, COM1, ...), with or without extension.
    $n = $n.TrimEnd('. ')
    if (-not $n) { $n = 'untitled' }
    if ($n -match '^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|$)') { $n = "_$n" }
    $n
}

function Get-Attr([string]$Tag, [string]$Name) {
    # Returns the raw (still HTML-encoded) attribute value.
    if ($Tag -match "\s$([regex]::Escape($Name))=`"([^`"]*)`"") { $Matches[1] }
}

function Decode([string]$s) { if ($s) { [System.Net.WebUtility]::HtmlDecode($s) } }

function ConvertTo-PlainText([string]$Html, [string]$Title) {
    $t = $Html -replace '(?is)<(script|style|head)\b.*?</\1>', ''
    $t = $t -replace '(?i)<img\b[^>]*>', {
        $alt = Decode (Get-Attr $_.Value 'alt')
        "[image: $(Decode (Get-Attr $_.Value 'src'))$(if ($alt) { " - $alt" })]"
    }
    $t = $t -replace '(?i)<object\b[^>]*>', {
        "[attachment: $(Decode (Get-Attr $_.Value 'data-attachment')) -> $(Decode (Get-Attr $_.Value 'data'))]"
    }
    $t = $t -replace '(?i)<iframe\b[^>]*>', { "[embedded: $(Decode (Get-Attr $_.Value 'data-original-src'))]" }
    $t = $t -replace '(?i)<br\s*/?>', "`n"
    $t = $t -replace '(?i)<li\b[^>]*>', '- '
    $t = $t -replace '(?i)</(p|div|h[1-6]|li|tr|table|ul|ol)>', "`n"
    $t = $t -replace '(?i)</t[dh]>', "`t"
    $t = $t -replace '<[^>]+>', ''
    $t = Decode $t
    $lines = $t -split "`r?`n" | ForEach-Object { $_.TrimEnd() }
    "# $Title`n`n" + (($lines -join "`n") -replace "`n{3,}", "`n`n").Trim() + "`n"
}

function Export-Page([string]$PageId, [string]$BaseDir, $Known) {
    $meta = if ($null -ne $Known) { $Known } else { Invoke-Graph ("me/onenote/pages/$PageId" + (ConvertTo-Query ([ordered]@{
        '$select' = "$PageSelect,links"; '$expand' = $PageExpand }))) }
    $idPart = ($PageId -replace '[^A-Za-z0-9]', '')
    $idPart = $idPart.Substring(0, [math]::Min(12, $idPart.Length))
    $dir = Join-Path $BaseDir ('{0}_{1}' -f (Get-SafeName $meta.title 60), $idPart)
    $metaPath = Join-Path $dir 'metadata.json'

    # Resume: skip pages already exported at the same modification time.
    if (Test-Path $metaPath) {
        $prev = Get-Content $metaPath -Raw | ConvertFrom-Json -AsHashtable
        if ("$($prev.modified)" -eq "$($meta.lastModifiedDateTime)" -and -not @($prev.files | Where-Object { $_.error }).Count) {
            $prev.skipped = 'unchanged since last export'
            return $prev
        }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $dir 'files') | Out-Null
    $filesDir = (Resolve-Path (Join-Path $dir 'files')).Path

    $html = Invoke-Graph "me/onenote/pages/$PageId/content" -Raw
    $files = [System.Collections.Generic.List[object]]::new()
    $used = @{}
    $replacements = [ordered]@{}

    $getLocalName = {
        param([string]$Wanted)
        $base = Get-SafeName $Wanted 100
        $name = $base; $i = 2
        while ($used.ContainsKey($name.ToLower())) {
            $name = '{0}_{1}{2}' -f [IO.Path]::GetFileNameWithoutExtension($base), $i++, [IO.Path]::GetExtension($base)
        }
        $used[$name.ToLower()] = $true
        $name
    }

    $saveResource = {
        param([string]$RawUrl, [string]$Wanted, [string]$Kind, [string[]]$AlsoReplace)
        $url = Decode $RawUrl
        if ($url -notmatch '^https://graph\.microsoft\.com/') {
            if ($url) { $files.Add([ordered]@{ kind = $Kind; name = $Wanted; skipped = "not a Graph URL: $url" }) }
            return
        }
        $name = & $getLocalName $Wanted
        $target = Join-Path $filesDir $name
        if (-not ([IO.Path]::GetFullPath($target)).StartsWith($filesDir + [IO.Path]::DirectorySeparatorChar)) {
            throw "Unsafe attachment path: $name"
        }
        try {
            if (-not ((Test-Path $target) -and (Get-Item $target).Length -gt 0)) { Invoke-Graph $url -OutFile $target }
            if ((Get-Item $target).Length -eq 0) {
                # Seen for images with an all-zero resource id: Graph answers 200 with an empty body.
                Remove-Item -Force $target
                $files.Add([ordered]@{ kind = $Kind; name = $Wanted; unavailable = 'OneNote returned an empty file for this resource' })
                return
            }
            $files.Add([ordered]@{ kind = $Kind; name = $Wanted; path = $target; bytes = (Get-Item $target).Length })
            foreach ($u in @($RawUrl) + $AlsoReplace) { if ($u) { $replacements[$u] = "files/$name" } }
        } catch {
            $files.Add([ordered]@{ kind = $Kind; name = $Wanted; error = "$_" })
        }
    }

    if (-not $NoAttachments) {
        foreach ($m in [regex]::Matches($html, '(?i)<object\b[^>]*>')) {
            $name = Decode (Get-Attr $m.Value 'data-attachment')
            if (-not $name) { $name = "attachment.$(Get-FirstNonNull $MimeExt[(Get-Attr $m.Value 'type')] 'bin')" }
            & $saveResource (Get-Attr $m.Value 'data') $name 'attachment' @()
        }
    }
    if (-not $NoImages) {
        $n = 0
        foreach ($m in [regex]::Matches($html, '(?i)<img\b[^>]*>')) {
            $src  = Get-Attr $m.Value 'src'
            $full = Get-Attr $m.Value 'data-fullres-src'
            $type = Get-FirstNonNull (Get-Attr $m.Value 'data-fullres-src-type') (Get-Attr $m.Value 'data-src-type')
            $n++
            & $saveResource (Get-FirstNonNull $full $src) ('image{0:d3}.{1}' -f $n, (Get-FirstNonNull $MimeExt[$type] 'png')) 'image' @($src)
        }
    }
    foreach ($m in [regex]::Matches($html, '(?i)<iframe\b[^>]*>')) {
        $files.Add([ordered]@{ kind = 'embedded'; url = (Decode (Get-Attr $m.Value 'data-original-src')); note = 'external, not downloaded' })
    }

    foreach ($k in $replacements.Keys) { $html = $html.Replace($k, $replacements[$k]) }

    $htmlPath = Join-Path $dir 'page.html'
    $textPath = Join-Path $dir 'page.md'
    Set-Content -Path $htmlPath -Value $html -Encoding utf8
    Set-Content -Path $textPath -Value (ConvertTo-PlainText $html $meta.title) -Encoding utf8

    $info = Format-Page $meta
    $info.webUrl = $meta.links.oneNoteWebUrl.href
    $info.dir = $dir
    $info.text = $textPath
    $info.html = $htmlPath
    $info.files = $files.ToArray()
    Set-Content -Path $metaPath -Value (ConvertTo-Json $info -Depth 8) -Encoding utf8
    $info
}

function Get-OutDir {
    Assert-Param 'OutDir' $OutDir
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    (Resolve-Path $OutDir).Path
}

switch ($Command) {
    'status' {
        $out = [ordered]@{ signedIn = (Test-Path $script:TokenPath) }
        if ($out.signedIn) {
            $out.grantedScope = (Get-Content $script:TokenPath -Raw | ConvertFrom-Json).scope
            try {
                $nb = Get-GraphCollection 'me/onenote/notebooks?$select=id'
                $out.working = $true; $out.notebookCount = $nb.Count
            } catch { $out.working = $false; $out.error = "$_" }
        } else {
            $out.hint = $script:SignInHint
        }
        Out-Json $out
    }
    'notebooks' {
        $r = Get-GraphCollection ('me/onenote/notebooks' + (ConvertTo-Query ([ordered]@{
            '$select' = 'id,displayName,lastModifiedDateTime,isShared'; '$orderby' = 'displayName' })))
        Out-Json @($r | ForEach-Object { [ordered]@{ id = $_.id; name = $_.displayName; modified = $_.lastModifiedDateTime; isShared = $_.isShared } })
    }
    'sections' {
        $q = ConvertTo-Query ([ordered]@{
            '$select' = 'id,displayName,lastModifiedDateTime'
            '$expand' = 'parentNotebook($select=displayName),parentSectionGroup($select=displayName)' })
        $r = if ($Id) {
            # All sections in the notebook, including those inside section groups.
            Get-GraphCollection ("me/onenote/sections$q&" + '$filter=' + [uri]::EscapeDataString("parentNotebook/id eq '$($Id.Replace("'", "''"))'"))
        } else {
            Get-GraphCollection "me/onenote/sections$q"
        }
        Out-Json @($r | Sort-Object { $_.parentNotebook.displayName }, { $_.parentSectionGroup.displayName }, displayName | ForEach-Object {
            [ordered]@{ id = $_.id; name = $_.displayName; notebook = $_.parentNotebook.displayName; group = $_.parentSectionGroup.displayName; modified = $_.lastModifiedDateTime }
        })
    }
    'pages' {
        Assert-Param 'Id' $Id
        $max = Get-Max 100
        $r = Get-GraphCollection ("me/onenote/sections/$Id/pages" + (ConvertTo-Query ([ordered]@{
            '$select' = "$PageSelect,level,order"; '$expand' = $PageExpand; '$top' = [math]::Min($max, 100); 'pagelevel' = 'true' }))) $max
        Out-Json @($r | ForEach-Object { $p = Format-Page $_; $p.level = $_.level; $p })
    }
    'recent' {
        $max = Get-Max 20
        $r = Get-GraphCollection ('me/onenote/pages' + (ConvertTo-Query ([ordered]@{
            '$select' = $PageSelect; '$expand' = $PageExpand; '$orderby' = 'lastModifiedDateTime desc'; '$top' = [math]::Min($max, 100) }))) $max
        Out-Json @($r | ForEach-Object { Format-Page $_ })
    }
    'search' {
        Assert-Param 'Query' $Query
        $max = Get-Max 50
        $r = Get-GraphCollection ('me/onenote/pages' + (ConvertTo-Query ([ordered]@{
            '$filter' = "contains(tolower(title),'$($Query.ToLower().Replace("'", "''"))')"
            '$select' = $PageSelect; '$expand' = $PageExpand; '$top' = [math]::Min($max, 100) }))) $max
        Out-Json @($r | ForEach-Object { Format-Page $_ })
    }
    'page' {
        Assert-Param 'Id' $Id
        Out-Json (Export-Page $Id (Get-OutDir))
    }
    'section-export' {
        Assert-Param 'Id' $Id
        $base = Get-OutDir
        $pages = Get-GraphCollection ("me/onenote/sections/$Id/pages" + (ConvertTo-Query ([ordered]@{
            '$select' = "$PageSelect,links"; '$expand' = $PageExpand; '$top' = 100 })))
        $results = foreach ($p in $pages) {
            try {
                $i = Export-Page $p.id $base $p
                [ordered]@{ title = $p.title; dir = $i.dir; files = @($i.files | Where-Object { $_.path }).Count; unavailable = @($i.files | Where-Object { $_.unavailable }).Count; errors = @($i.files | Where-Object { $_.error }).Count; skipped = [bool]$i.skipped }
            } catch {
                [ordered]@{ title = $p.title; id = $p.id; error = "$_" }
            }
        }
        Out-Json ([ordered]@{ outDir = $base; pageCount = $pages.Count; pages = @($results) })
    }
}
