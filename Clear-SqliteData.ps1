<#
.SYNOPSIS
Deletes all rows from data\ai_review.db while preserving its schema and indexes.

.EXAMPLE
.\Clear-SqliteData.ps1

.EXAMPLE
.\Clear-SqliteData.ps1 -Force
#>
[CmdletBinding()]
param(
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$DatabasePath = Join-Path $PSScriptRoot 'data\ai_review.db'

function Invoke-Sqlite {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Sql,

        [switch]$ReadOnly
    )

    $arguments = @()
    if ($ReadOnly) {
        $arguments += '-readonly'
    }
    $arguments += $DatabasePath

    $output = $Sql | & $script:SqlitePath @arguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        $details = ($output | Out-String).Trim()
        throw "sqlite3 failed with exit code $LASTEXITCODE. $details"
    }

    return @($output)
}

function ConvertTo-SqlIdentifier {
    param([Parameter(Mandatory = $true)][string]$Value)

    return '"' + $Value.Replace('"', '""') + '"'
}

if (-not (Test-Path -LiteralPath $DatabasePath -PathType Leaf)) {
    throw "Database not found: $DatabasePath"
}

$script:SqlitePath = (Get-Command sqlite3 -ErrorAction SilentlyContinue).Source
if (-not $script:SqlitePath) {
    throw 'sqlite3.exe was not found in PATH. Install the SQLite command-line tools first.'
}

$headerBytes = New-Object byte[] 16
$stream = [System.IO.File]::Open(
    $DatabasePath,
    [System.IO.FileMode]::Open,
    [System.IO.FileAccess]::Read,
    [System.IO.FileShare]::ReadWrite
)
try {
    $bytesRead = $stream.Read($headerBytes, 0, $headerBytes.Length)
}
finally {
    $stream.Dispose()
}

$expectedHeader = "SQLite format 3$([char]0)"
if ($bytesRead -ne 16 -or [System.Text.Encoding]::ASCII.GetString($headerBytes) -ne $expectedHeader) {
    throw "The target is not a valid SQLite 3 database: $DatabasePath"
}

$tableQuery = @'
.bail on
.timeout 5000
SELECT name
FROM sqlite_schema
WHERE type = 'table'
  AND name NOT LIKE 'sqlite_%'
ORDER BY name;
'@
$tables = @(Invoke-Sqlite -Sql $tableQuery -ReadOnly | ForEach-Object { $_.ToString() } | Where-Object { $_ })

if ($tables.Count -eq 0) {
    Write-Host "No user tables found in: $DatabasePath"
    exit 0
}

$countParts = foreach ($table in $tables) {
    $identifier = ConvertTo-SqlIdentifier $table
    "SELECT COUNT(*) AS row_count FROM $identifier"
}
$totalCountSql = @"
.bail on
.timeout 5000
SELECT COALESCE(SUM(row_count), 0)
FROM (
$($countParts -join " UNION ALL`n")
);
"@
$totalRows = [long]((Invoke-Sqlite -Sql $totalCountSql -ReadOnly | Select-Object -Last 1).ToString().Trim())

Write-Host "Target database : $DatabasePath"
Write-Host "User tables    : $($tables.Count)"
Write-Host "Rows to delete : $totalRows"

$walPath = "$DatabasePath-wal"
if ((Test-Path -LiteralPath $walPath -PathType Leaf) -and (Get-Item -LiteralPath $walPath).Length -gt 0) {
    Write-Warning 'A non-empty WAL file exists. Stop the backend before continuing so it cannot write data back after this script finishes.'
}

if (-not $Force) {
    Write-Warning 'This permanently deletes every row from every user table. The schema and indexes are preserved.'
    $answer = Read-Host 'Type CLEAR to continue'
    if ($answer -cne 'CLEAR') {
        Write-Host 'Cancelled. No data was changed.'
        exit 1
    }
}

$deleteStatements = foreach ($table in $tables) {
    "DELETE FROM $(ConvertTo-SqlIdentifier $table);"
}

$sequenceExistsSql = @'
.bail on
.timeout 5000
SELECT COUNT(*)
FROM sqlite_schema
WHERE type = 'table' AND name = 'sqlite_sequence';
'@
$sequenceExists = [int]((Invoke-Sqlite -Sql $sequenceExistsSql -ReadOnly | Select-Object -Last 1).ToString().Trim()) -gt 0
if ($sequenceExists) {
    $deleteStatements += 'DELETE FROM sqlite_sequence;'
}

$clearSql = @"
.bail on
.timeout 5000
PRAGMA foreign_keys = OFF;
BEGIN IMMEDIATE;
$($deleteStatements -join "`n")
COMMIT;
PRAGMA wal_checkpoint(TRUNCATE);
VACUUM;
PRAGMA wal_checkpoint(TRUNCATE);
"@

[void](Invoke-Sqlite -Sql $clearSql)

$remainingRows = [long]((Invoke-Sqlite -Sql $totalCountSql -ReadOnly | Select-Object -Last 1).ToString().Trim())
if ($remainingRows -ne 0) {
    throw "Verification failed: $remainingRows rows remain in user tables."
}

$foreignKeyErrors = @(Invoke-Sqlite -Sql ".bail on`n.timeout 5000`nPRAGMA foreign_key_check;" -ReadOnly)
if ($foreignKeyErrors.Count -gt 0) {
    throw "Foreign-key verification failed: $($foreignKeyErrors -join '; ')"
}

$integrityResult = (Invoke-Sqlite -Sql ".bail on`n.timeout 5000`nPRAGMA integrity_check;" -ReadOnly | Select-Object -Last 1).ToString().Trim()
if ($integrityResult -ne 'ok') {
    throw "Database integrity check failed: $integrityResult"
}

Write-Host "Done. Deleted $totalRows rows from $($tables.Count) user tables."
Write-Host 'Database schema and indexes were preserved; integrity check returned ok.'
