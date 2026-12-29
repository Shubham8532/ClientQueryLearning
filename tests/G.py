$root = "C:\Users\ShubhamYadav\Documents\Claude Code\TCS Platform\Client Query Automation"
$out  = Join-Path$root "ClientQuery_AllCsCode.md"
$skip = @('bin', 'obj', '.vs', '.git', '.idea', 'packages', 'node_modules', 'TestResults')

if (-not (Test-Path -LiteralPath $root)) {
    throw "Folder not found: $root"
}

$sb = New-Object System.Text.StringBuilder
$csFiles = New-Object 'System.Collections.Generic.List[System.IO.FileInfo]'

function Write-Tree {
    param([string]$Path, [int]$Depth = 0)
    $indent = '  ' *$Depth
    $children = Get-ChildItem -LiteralPath$Path -Force -ErrorAction SilentlyContinue |
        Where-Object {
            ($_.PSIsContainer -and ($skip -notcontains$_.Name)) -or
            (-not $_.PSIsContainer -and$_.Extension -ieq '.cs')
        } |
        Sort-Object @{ Expression = { -not $_.PSIsContainer } }, Name

    foreach ($c in$children) {
        if ($c.PSIsContainer) {
            [void]$sb.AppendLine("$indent+ $($c.Name)/")
            Write-Tree -Path $c.FullName -Depth ($Depth + 1)
        } else {
            [void]$sb.AppendLine("$indent- $($c.Name)")
            $csFiles.Add($c)
        }
    }
}

[void]$sb.AppendLine("# Client Query Automation - Structure & .cs Code")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## Folder Tree")
[void]$sb.AppendLine('```text')
[void]$sb.AppendLine("+ $(Split-Path -Leaf$root)/")
Write-Tree -Path $root -Depth 1 [void]$sb.AppendLine('```')
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## .cs Files Content")
[void]$sb.AppendLine("")

foreach ($file in $csFiles) {
    $rel = $file.FullName.Substring($root.TrimEnd('\', '/').Length).TrimStart('\', '/')
    $content = [System.IO.File]::ReadAllText($file.FullName)
    [void]$sb.AppendLine("### $rel")
    [void]$sb.AppendLine('```csharp')
    [void]$sb.AppendLine($content)
    [void]$sb.AppendLine('```')
    [void]$sb.AppendLine("")
}

$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($out, $sb.ToString(), $utf8NoBom)

$sizeKB = [math]::Round((Get-Item -LiteralPath $out).Length / 1KB, 1)
Write-Host "Done! $($csFiles.Count) .cs files saved ($sizeKB KB) -> $out" -ForegroundColor Green
