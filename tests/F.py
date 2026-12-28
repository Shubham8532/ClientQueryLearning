[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$tempRoot = "C:\Users\ShubhamYadav\Documents\Temp"
$old      = Join-Path$tempRoot "ClientQueryLearning"
$new      = "C:\Users\ShubhamYadav\Documents\ClientQueryLearning"

# Smart auto-detect: agar clone Temp ke andar kisi aur naam ke subfolder mein hai
if (-not (Test-Path -LiteralPath $old) -and (Test-Path -LiteralPath$tempRoot)) {
    if (Test-Path -LiteralPath (Join-Path $tempRoot ".git")) {
        $old =$tempRoot
    } else {
        $subs = @(Get-ChildItem -LiteralPath$tempRoot -Directory)
        if ($subs.Count -eq 1) {
            $old =$subs[0].FullName
            Write-Host "Auto-detected clone: $old" -ForegroundColor Cyan
        } elseif ($subs.Count -gt 1) {$names = ($subs \vert{} ForEach-Object {$_.Name }) -join ", "
            throw "Temp mein 1 se zyada folders mile ($names). Script ke upar `$old` mein exact folder name set kar de."
        }
    }
}

if (-not (Test-Path -LiteralPath $old)) { throw "GitHub clone folder nahi mila: $old" }
if (-not (Test-Path -LiteralPath $new)) { throw "Updated folder nahi mila: $new" }

$mdOut   = Join-Path$tempRoot "diff_for_ai.md"
$htmlOut = Join-Path$tempRoot "github_diff.html"

function Get-CodeMap([string]$root) {$rootFull     = (Resolve-Path -LiteralPath $root).Path.TrimEnd('\')$excludeDir   = '\\(\.git|data|demo_data|bin|obj|packages|TestResults|\.venv|venv|__pycache__|\.pytest_cache|\.vs|node_modules)(\\|$)'$includeExt   = @('.py', '.cs', '.csproj', '.sln', '.slnx', '.json', '.md', '.yml', '.yaml', '.xml', '.props', '.targets', '.config', '.toml', '.ini', '.editorconfig', '.ps1', '.bat', '.sh')
    $includeNames = @('.gitignore', '.gitattributes', 'dockerfile')$skipNames    = @('diff_for_ai.md', 'github_diff.html', 'diff_report.txt', 'changes_report.txt', 'migration_status.txt', 'cs_dump.txt', 'codebase_for_claude.txt')

    $map = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([System.StringComparer]::OrdinalIgnoreCase)

    Get-ChildItem -LiteralPath $rootFull -Recurse -File -Force \vert{} ForEach-Object {$rel = $_.FullName.Substring($rootFull.Length + 1)
        if (("\\" + $rel) -match$excludeDir) { return }
        $nameLower =$_.Name.ToLower()
        if ($nameLower -like '*.env*' -or $skipNames -contains$nameLower) { return }
        if ($includeExt -contains$_.Extension.ToLower() -or $includeNames -contains$nameLower -or $nameLower -like 'requirements*.txt') {$map[$rel] =$_.FullName
        }
    }
    return $map
}

$oldMap = Get-CodeMap$old
$newMap = Get-CodeMap$new

$allKeys = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($k in $oldMap.Keys) { [void]$allKeys.Add($k) }
foreach ($k in $newMap.Keys) { [void]$allKeys.Add($k) }

$items      = @()
$totalPlus  = 0$totalMinus = 0

foreach ($k in ($allKeys | Sort-Object)) {
    $relUnix =$k -replace '\\', '/'
    $inOld   =$oldMap.ContainsKey($k)
    $inNew   =$newMap.ContainsKey($k)

    if (-not $inOld -and$inNew) {
        $content = [System.IO.File]::ReadAllText($newMap[$k], [System.Text.Encoding]::UTF8)
        $trimmed =$content.TrimEnd("`r", "`n")
        $lines   = if ($trimmed.Length -eq 0) { @() } else { @($trimmed -split "`r?`n") }
        $plus    =$lines.Count
        $totalPlus += $plus$items += [pscustomobject]@{
            RelPath = $relUnix; Status = 'ADDED'; Plus =$plus; Minus = 0
            DiffLines = @($lines \vert{} ForEach-Object { "+$_" })
            FullText = $content; SizeBytes = (Get-Item -LiteralPath$newMap[$k]).Length
        }
    }
    elseif ($inOld -and -not$inNew) {
        $content = [System.IO.File]::ReadAllText($oldMap[$k], [System.Text.Encoding]::UTF8)
        $trimmed =$content.TrimEnd("`r", "`n")
        $lines   = if ($trimmed.Length -eq 0) { @() } else { @($trimmed -split "`r?`n") }
        $minus   =$lines.Count
        $totalMinus += $minus$items += [pscustomobject]@{
            RelPath = $relUnix; Status = 'DELETED'; Plus = 0; Minus =$minus
            DiffLines = @($lines \vert{} ForEach-Object { "-$_" })
            FullText = $content; SizeBytes = (Get-Item -LiteralPath$oldMap[$k]).Length
        }
    }
    else {
        $rawDiff = @(git -c core.quotepath=false -c core.safecrlf=false diff --no-index --no-color --ignore-cr-at-eol --unified=3 -- $oldMap[$k] $newMap[$k] 2>$null)$hunkStart = -1
        for ($i = 0; $i -lt $rawDiff.Count; $i++) {
            if ("$($rawDiff[$i])" -match '^@@ ') { $hunkStart =$i; break }
        }
        if ($hunkStart -ge 0) {$body  = @($rawDiff[$hunkStart..($rawDiff.Count - 1)])$plus  = @($body \vert{} Where-Object { "$_".StartsWith('+') }).Count
            $minus = @($body \vert{} Where-Object { "$_".StartsWith('-') }).Count
            $totalPlus  += $plus$totalMinus += $minus$items += [pscustomobject]@{
                RelPath = $relUnix; Status = 'MODIFIED'; Plus = $plus; Minus =$minus
                DiffLines = $body; FullText = ''; SizeBytes = 0
            }
        }
    }
}

$modItems = @($items \vert{} Where-Object {$_.Status -eq 'MODIFIED' })
$addItems = @($items | Where-Object { $_.Status -eq 'ADDED' })$delItems = @($items \vert{} Where-Object {$_.Status -eq 'DELETED' })

# ---- 1) Compact Markdown diff (AI ke liye) ----
$md = New-Object System.Text.StringBuilder
[void]$md.AppendLine('# GitHub vs Local Diff Report')
[void]$md.AppendLine("- **Old (GitHub):** ``$old``")
[void]$md.AppendLine("- **New (Updated):** ``$new``")
[void]$md.AppendLine("- **Summary:** $($items.Count) files changed ($($modItems.Count) modified,$($addItems.Count) added,$($delItems.Count) deleted) \vert{} **+$totalPlus** **-$totalMinus**")
[void]$md.AppendLine('')
[void]$md.AppendLine('## Changed Files')
[void]$md.AppendLine('| Status | File | +Added | -Deleted |')
[void]$md.AppendLine('| :--- | :--- | ---: | ---: |')
foreach ($it in$items) {
    [void]$md.AppendLine("| $($it.Status) | ``$($it.RelPath)`` | +$($it.Plus) | -$($it.Minus) |")
}

if ($modItems.Count -gt 0) { [void]$md.AppendLine("`n## Modified Files (Unified Diff)")
    foreach ($it in $modItems) {
        [void]$md.AppendLine("`n### MODIFIED: ``$($it.RelPath)`` (+$($it.Plus) -$($it.Minus))")
        [void]$md.AppendLine('````diff')
        [void]$md.AppendLine("--- a/$($it.RelPath)")
        [void]$md.AppendLine("+++ b/$($it.RelPath)")
        foreach ($dl in $it.DiffLines) { [void]$md.AppendLine($dl) }
        [void]$md.AppendLine('````')
    }
}

if ($addItems.Count -gt 0) {
    [void]$md.AppendLine("`n## Added Files (Only in Updated Folder)")
    foreach ($it in$addItems) {
        [void]$md.AppendLine("`n### ADDED: ``$($it.RelPath)`` ($($it.Plus) lines, $($it.SizeBytes) bytes)") if ($it.SizeBytes -le 51200) { $ext = [System.IO.Path]::GetExtension($it.RelPath).TrimStart('.') [void]$md.AppendLine('````' + $ext)
            [void]$md.AppendLine($it.FullText.TrimEnd("`r", "`n"))
            [void]$md.AppendLine('````')
        } else {
            [void]$md.AppendLine('> Skipped full text (> 50 KB)')
        }
    }
}

if ($delItems.Count -gt 0) {
    [void]$md.AppendLine("`n## Deleted Files (Only in GitHub Clone)")
    foreach ($it in $delItems) {
        [void]$md.AppendLine("- ``$($it.RelPath)`` (-$($it.Minus) lines)")
    }
}

[System.IO.File]::WriteAllText($mdOut, $md.ToString(), (New-Object System.Text.UTF8Encoding($false)))

# ---- 2) Browser GitHub-style HTML diff (khud dekhne ke liye) ----
$enc  = { param([string]$s) [System.Net.WebUtility]::HtmlEncode($s) }
$html = New-Object System.Text.StringBuilder
[void]$html.AppendLine(@"
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>GitHub vs Local Diff</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 20px; background: #0d1117; color: #c9d1d9; }
  .summary { background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 14px 18px; margin-bottom: 18px; }
  details { background: #0d1117; border: 1px solid #30363d; border-radius: 6px; margin-bottom: 14px; overflow: hidden; }
  summary { background: #161b22; padding: 10px 14px; cursor: pointer; user-select: none; font-family: Consolas, monospace; font-size: 13px; display: flex; justify-content: space-between; }
  summary:hover { background: #1f242c; }
  .badge { padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: bold; margin-right: 8px; }
  .MODIFIED { background: #9e6a03; color: #fff; }
  .ADDED    { background: #238636; color: #fff; }
  .DELETED  { background: #da3633; color: #fff; }
  .plus  { color: #3fb950; font-weight: bold; margin-left: 8px; }
  .minus { color: #f85149; font-weight: bold; margin-left: 6px; }
  pre { margin: 0; font-family: Consolas, monospace; font-size: 12px; line-height: 1.5; overflow-x: auto; }
  .line { display: block; padding: 0 12px; white-space: pre; min-height: 1.5em; }
  .add  { background: rgba(46, 160, 67, 0.22); color: #aff5b4; }
  .del  { background: rgba(248, 81, 73, 0.22); color: #ffdcd7; }
  .hunk { background: rgba(56, 139, 253, 0.16); color: #79c0ff; padding-top: 2px; padding-bottom: 2px; }
</style>
</head>
<body>
<div class="summary">
  <h2 style="margin:0 0 8px 0;">GitHub vs Local Diff</h2>
  <div><strong>Old:</strong> $(& $enc $old)</div>
  <div><strong>New:</strong> $(& $enc $new)</div>
  <div style="margin-top:8px;">
    <strong>$($items.Count)</strong> files changed
    ($($modItems.Count) modified, $($addItems.Count) added, $($delItems.Count) deleted)
    <span class="plus">+$totalPlus</span>
    <span class="minus">-$totalMinus</span>
  </div>
</div>
"@)

foreach ($it in $items) {
    $openAttr = if ($it.SizeBytes -le 51200) { ' open' } else { '' }
    [void]$html.AppendLine("<details$openAttr><summary><span><span class=`"badge $($it.Status)`">$($it.Status)</span>$(& $enc $it.RelPath)</span><span><span class=`"plus`">+$($it.Plus)</span><span class=`"minus`">-$($it.Minus)</span></span></summary><pre>")
    if ($it.SizeBytes -gt 51200 -and $it.Status -ne 'MODIFIED') {
        [void]$html.AppendLine("<span class=`"line hunk`">[Skipped preview: file &gt; 50 KB]</span>")
    } else {
        foreach ($dl in $it.DiffLines) {
            $cls = if ("$dl".StartsWith('@@')) { 'hunk' } elseif ("$dl".StartsWith('+')) { 'add' } elseif ("$dl".StartsWith('-')) { 'del' } else { '' }
            [void]$html.AppendLine("<span class=`"line $cls`">$(& $enc $dl)</span>")
        }
    }
    [void]$html.AppendLine('</pre></details>')
}

[void]$html.AppendLine('</body></html>')
[System.IO.File]::WriteAllText($htmlOut, $html.ToString(), (New-Object System.Text.UTF8Encoding($false)))

Write-Host "`n=== CHANGED FILES ===" -ForegroundColor Yellow
if ($items.Count -eq 0) {
    Write-Host "Koi code difference nahi mila." -ForegroundColor Gray
} else {
    foreach ($it in $items) {
        $color = switch ($it.Status) {
            'ADDED'    { 'Green' }
            'DELETED'  { 'Red' }
            default    { 'Yellow' }
        }
        Write-Host ("  [{0,-8}] {1}  (+{2} -{3})" -f $it.Status, $it.RelPath, $it.Plus, $it.Minus) -ForegroundColor $color
    }
}

Write-Host "`nDone! $($items.Count) files changed (+$totalPlus -$totalMinus)" -ForegroundColor Green
Write-Host "1) Visual diff (browser) : $htmlOut" -ForegroundColor Cyan
Write-Host "2) AI ke liye diff file  : $mdOut" -ForegroundColor Cyan
Start-Process $htmlOut
