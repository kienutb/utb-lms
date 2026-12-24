<#
.SYNOPSIS
  Read-only status checker for UTB-LMS Machine 1 Failover Mode (when Machine 2 is offline).
  Lists unmerged branches awaiting cross-model review (ag-m1 <-> codex-m1),
  stale m2 branches eligible for takeover, and ready TODO tasks mapped to m1 failover lanes.
#>
[CmdletBinding()]
param(
    [int]$StaleHours = 24,
    [switch]$NoFetch
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path
Set-Location $RepoRoot

if (-not $NoFetch) {
    Write-Host '=== Fetching origin --prune ===' -ForegroundColor Cyan
    & git fetch origin --prune
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "git fetch failed (exit code $LASTEXITCODE); continuing with cached refs."
    }
}

Write-Host ''
Write-Host '=== Machine 1 Worktrees ===' -ForegroundColor Cyan
& git worktree list
$mainHead = (& git log -1 --oneline origin/main).Trim()
Write-Host "origin/main: $mainHead"

# Collect unmerged remote branches
$unmergedSet = @{}
$unmergedLines = & git branch -r --no-merged origin/main
foreach ($line in $unmergedLines) {
    $name = $line.Trim()
    if ($name -and -not $name.Contains('->')) {
        $unmergedSet[$name] = $true
    }
}

$nowUtc = [DateTimeOffset]::UtcNow
$reviewForAg1 = New-Object System.Collections.ArrayList
$reviewForCodex1 = New-Object System.Collections.ArrayList
$staleM2 = New-Object System.Collections.ArrayList
$claimedTaskIds = @{}
$otherUnmerged = New-Object System.Collections.ArrayList

$refLines = & git for-each-ref --format='%(refname:short)|%(objectname:short)|%(committerdate:iso-strict)|%(subject)' refs/remotes/origin
foreach ($entry in $refLines) {
    if (-not $entry) { continue }
    $parts = $entry.Split('|', 4)
    if ($parts.Count -lt 4) { continue }
    $refName = $parts[0]
    $sha = $parts[1]
    $isoDate = $parts[2]
    $subject = $parts[3]

    if ($refName -eq 'origin/main' -or $refName -eq 'origin' -or $refName -eq 'origin/HEAD') {
        continue
    }
    if (-not $unmergedSet.ContainsKey($refName)) {
        continue
    }

    $ageHours = 0.0
    try {
        $dt = [DateTimeOffset]::Parse($isoDate)
        $ageHours = [Math]::Round(($nowUtc - $dt.ToUniversalTime()).TotalHours, 1)
    } catch {
        $ageHours = 0.0
    }

    $shortName = $refName -replace '^origin/', ''

    # Track any claimed task IDs on active unmerged branches
    $taskMatches = [regex]::Matches($shortName, '(?i)(?:^|[^a-z0-9])(t\d{2})(?:[^a-z0-9]|$)')
    foreach ($m in $taskMatches) {
        $tid = $m.Groups[1].Value.ToUpper()
        if (-not $claimedTaskIds.ContainsKey($tid)) {
            $claimedTaskIds[$tid] = New-Object System.Collections.ArrayList
        }
        [void]$claimedTaskIds[$tid].Add($shortName)
    }

    $isM2 = ($shortName -match '^(feat|fix|docs)/(ag2|codex2|ag-m2|codex-m2)/')
    $isStale = $isM2 -and ($ageHours -ge $StaleHours)
    $item = [PSCustomObject]@{
        Branch   = $shortName
        Sha      = $sha
        AgeHours = $ageHours
        Stale    = $isStale
        Subject  = $subject
    }

    if ($isStale) {
        [void]$staleM2.Add($item)
    }

    if ($shortName -match '^(feat|fix)/(codex1|codex2|codex-m1|codex-m2)/') {
        [void]$reviewForAg1.Add($item)
    } elseif ($shortName -match '^(feat|fix)/(ag1|ag2|ag-m1|ag-m2)/') {
        [void]$reviewForCodex1.Add($item)
    } else {
        [void]$otherUnmerged.Add($item)
    }
}

Write-Host ''
Write-Host '=== Unmerged Branches Awaiting Cross-Model Review on Machine 1 ===' -ForegroundColor Cyan

Write-Host '-> Waiting for ag-m1 review (from codex1 / codex2):' -ForegroundColor Yellow
if ($reviewForAg1.Count -eq 0) {
    Write-Host '   (none)'
} else {
    foreach ($b in $reviewForAg1) {
        $tag = if ($b.Stale) { ' [STALE - CO THE KE THUA TREN MAY 1]' } else { '' }
        Write-Host "   - $($b.Branch) ($($b.Sha), $($b.AgeHours)h ago)$tag : $($b.Subject)"
    }
}

Write-Host '-> Waiting for codex-m1 review (from ag1 / ag2):' -ForegroundColor Yellow
if ($reviewForCodex1.Count -eq 0) {
    Write-Host '   (none)'
} else {
    foreach ($b in $reviewForCodex1) {
        $tag = if ($b.Stale) { ' [STALE - CO THE KE THUA TREN MAY 1]' } else { '' }
        Write-Host "   - $($b.Branch) ($($b.Sha), $($b.AgeHours)h ago)$tag : $($b.Subject)"
    }
}

if ($otherUnmerged.Count -gt 0) {
    Write-Host '-> Other unmerged remote branches (docs / review handoffs):' -ForegroundColor DarkGray
    foreach ($b in $otherUnmerged) {
        $tag = if ($b.Stale) { ' [STALE - CO THE KE THUA TREN MAY 1]' } else { '' }
        Write-Host "   - $($b.Branch) ($($b.Sha), $($b.AgeHours)h ago)$tag : $($b.Subject)"
    }
}

if ($staleM2.Count -gt 0) {
    Write-Host ''
    Write-Host "=== Stale Machine 2 Branches (>= ${StaleHours}h) ===" -ForegroundColor Red
    foreach ($b in $staleM2) {
        Write-Host "   - $($b.Branch) ($($b.AgeHours)h ago) [STALE - CO THE KE THUA TREN MAY 1]"
    }
}

# Parse docs/CODEX_TASKS.md explicitly as UTF-8
$tasksFile = Join-Path $RepoRoot 'docs\CODEX_TASKS.md'
if (-not (Test-Path $tasksFile)) {
    Write-Warning "Cannot find $tasksFile"
    exit 0
}

$contentLines = Get-Content -Path $tasksFile -Encoding UTF8
$tasks = New-Object System.Collections.ArrayList
$statusById = @{}
$currentTask = $null

foreach ($line in $contentLines) {
    if ($line -match '^###\s+`(T\d{2})`') {
        if ($currentTask) {
            [void]$tasks.Add($currentTask)
        }
        $currentTask = [PSCustomObject]@{
            Id     = $Matches[1]
            Title  = ($line -replace '^###\s+`T\d{2}`\s*[-—–]*\s*', '').Trim()
            Status = 'UNKNOWN'
            Deps   = New-Object System.Collections.ArrayList
        }
        continue
    }
    if (-not $currentTask) { continue }

    if ($line -match '^\*\s+\*\*Status:\*\*\s+`(TODO|IN_PROGRESS|DONE|BLOCKED)`') {
        $currentTask.Status = $Matches[1]
        $statusById[$currentTask.Id] = $currentTask.Status
    } elseif ($line -match '^\*\s+\*\*Depends On:\*\*\s+(.+)$') {
        $depText = $Matches[1].Trim()
        if ($depText -notmatch '^(?i)none$') {
            $rangeMatches = [regex]::Matches($depText, 'T(\d{2})`?\s*[-\u2013\u2014]\s*`?T(\d{2})')
            foreach ($rm in $rangeMatches) {
                $startNum = [int]$rm.Groups[1].Value
                $endNum = [int]$rm.Groups[2].Value
                if ($endNum -ge $startNum) {
                    for ($n = $startNum; $n -le $endNum; $n++) {
                        $val = ('T{0:D2}' -f $n)
                        if (-not $currentTask.Deps.Contains($val)) {
                            [void]$currentTask.Deps.Add($val)
                        }
                    }
                }
            }
            $depMatches = [regex]::Matches($depText, 'T\d{2}')
            foreach ($dm in $depMatches) {
                $val = $dm.Value
                if (-not $currentTask.Deps.Contains($val)) {
                    [void]$currentTask.Deps.Add($val)
                }
            }
        }
    }
}
if ($currentTask) {
    [void]$tasks.Add($currentTask)
}

$doneIds = @()
$readyCodex1 = New-Object System.Collections.ArrayList
$readyAg1 = New-Object System.Collections.ArrayList
$blockedOrClaimed = New-Object System.Collections.ArrayList

$codex1FailoverLane = @('T03', 'T06', 'T08', 'T11', 'T12', 'T16', 'T17', 'T20')
$ag1FailoverLane = @('T09', 'T10', 'T13', 'T14', 'T15', 'T18')

foreach ($t in $tasks) {
    if ($t.Status -eq 'DONE') {
        $doneIds += $t.Id
        continue
    }
    if ($t.Status -ne 'TODO') {
        [void]$blockedOrClaimed.Add("$($t.Id) [$($t.Status)]")
        continue
    }

    $unmet = @()
    foreach ($dep in $t.Deps) {
        if ($statusById[$dep] -ne 'DONE') {
            $unmet += $dep
        }
    }
    $activeBranches = if ($claimedTaskIds.ContainsKey($t.Id)) { $claimedTaskIds[$t.Id] } else { @() }

    if ($unmet.Count -eq 0 -and $activeBranches.Count -eq 0) {
        if ($codex1FailoverLane -contains $t.Id) {
            [void]$readyCodex1.Add($t)
        } elseif ($ag1FailoverLane -contains $t.Id) {
            [void]$readyAg1.Add($t)
        } else {
            [void]$readyCodex1.Add($t)
        }
    } elseif ($activeBranches.Count -gt 0) {
        [void]$blockedOrClaimed.Add("$($t.Id) [claimed: $($activeBranches -join ', ')]")
    } else {
        [void]$blockedOrClaimed.Add("$($t.Id) [waiting: $($unmet -join ', ')]")
    }
}

Write-Host ''
Write-Host '=== Task Board Summary (docs/CODEX_TASKS.md) ===' -ForegroundColor Cyan
Write-Host "DONE ($($doneIds.Count)): $($doneIds -join ', ')"

Write-Host ''
Write-Host 'Ready for codex-m1 (includes codex-m2 failover lane: T03, T11, T12, T17, T20):' -ForegroundColor Green
if ($readyCodex1.Count -eq 0) {
    Write-Host '   (none)'
} else {
    foreach ($t in $readyCodex1) {
        Write-Host "   - $($t.Id): $($t.Title)"
    }
}

Write-Host ''
Write-Host 'Ready for ag-m1 (includes ag-m2 failover lane: T10, T13, T14, T15):' -ForegroundColor Green
if ($readyAg1.Count -eq 0) {
    Write-Host '   (none)'
} else {
    foreach ($t in $readyAg1) {
        Write-Host "   - $($t.Id): $($t.Title)"
    }
}

Write-Host ''
Write-Host 'Waiting / Claimed:' -ForegroundColor DarkGray
if ($blockedOrClaimed.Count -eq 0) {
    Write-Host '   (none)'
} else {
    foreach ($line in $blockedOrClaimed) {
        Write-Host "   - $line"
    }
}
