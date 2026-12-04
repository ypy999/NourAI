# JEBREX AI — Local PostgreSQL 16 Backup & Restore Verification Drill (Docker Desktop)
$ErrorActionPreference = "Stop"

$Container = "jebrex-postgres-dev"
$DbUser = "jebrex_dev"
$SourceDb = "jebrex_dev"
$DrillDb = "jebrex_restore_drill"
$BackupDir = Join-Path $PSScriptRoot "..\..\data\backups\local_drills"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$Stamp = Get-Date -Format "yyyyMMddTHHmmssZ"
$DumpFile = Join-Path $BackupDir "jebrex_${Stamp}.dump"

Write-Host "[1/4] Creating atomic binary custom-format pg_dump from $SourceDb..."
docker exec $Container pg_dump -U $DbUser -Fc -f /tmp/jebrex_drill.dump $SourceDb
docker cp "${Container}:/tmp/jebrex_drill.dump" $DumpFile
docker exec $Container rm -f /tmp/jebrex_drill.dump
$Hash = (Get-FileHash -Path $DumpFile -Algorithm SHA256).Hash.ToLower()
Set-Content -Path "${DumpFile}.sha256" -Value "$Hash  $(Split-Path $DumpFile -Leaf)" -Encoding UTF8

Write-Host "[2/4] Recreating isolated restore target database $DrillDb..."
docker exec $Container psql -U $DbUser -d postgres -c "DROP DATABASE IF EXISTS $DrillDb;"
docker exec $Container psql -U $DbUser -d postgres -c "CREATE DATABASE $DrillDb OWNER $DbUser;"

Write-Host "[3/4] Restoring binary backup into $DrillDb..."
docker cp $DumpFile "${Container}:/tmp/jebrex_restore.dump"
docker exec $Container pg_restore -U $DbUser -d $DrillDb --no-owner --exit-on-error /tmp/jebrex_restore.dump
docker exec $Container rm -f /tmp/jebrex_restore.dump

Write-Host "[4/4] Verifying wallet conservation law on restored database..."
$Violations = docker exec $Container psql -U $DbUser -d $DrillDb -tAc "SELECT COUNT(*) FROM wallets WHERE available_micro + reserved_micro <> lifetime_credited_micro + lifetime_refunded_micro - lifetime_debited_micro;"
if ([int]$Violations.Trim() -ne 0) {
    throw "RESTORE DRILL FAILED: Wallet conservation violation detected ($Violations rows)!"
}
Write-Host "BACKUP & RESTORE DRILL PASSED (0 conservation violations, SHA-256: $Hash)"
