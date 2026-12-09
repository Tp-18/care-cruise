# Rebuilds the whole CARE database on Windows (DELETES all data in atp_care).
# Same files, same order as build_db.sh. From the care-cruise folder run:
#   powershell -ExecutionPolicy Bypass -File sql\build_db.ps1
# Optional: -Mysql "C:\path\to\mysql.exe"   (default: mysql on PATH, then D:\mysql\bin)

param([string]$Mysql = "")

if (-not $Mysql) {
    $found = Get-Command mysql.exe -ErrorAction SilentlyContinue
    $candidates = @(
        $(if ($found) { $found.Source }),
        "D:\mysql\bin\mysql.exe",
        "C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe",
        "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
    ) | Where-Object { $_ -and (Test-Path $_) }
    $Mysql = $candidates | Select-Object -First 1
}
if (-not $Mysql) { Write-Error "mysql.exe not found. Run again with -Mysql 'C:\path\to\mysql.exe'"; exit 1 }

$secure = Read-Host "MySQL root password" -AsSecureString
$pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
          [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))

$files = "01_schema.sql", "02_sample_data.sql", "03_users.sql", "04_history.sql",
         "05_procedures.sql", "06_views.sql", "08_bulk_data.sql", "09_demo_stories.sql",
         "10_indexes.sql"

foreach ($f in $files) {
    $path = (Join-Path $PSScriptRoot $f) -replace '\\', '/'
    Write-Host "Running $f ..."
    & $Mysql -h 127.0.0.1 -u root "--password=$pw" --default-character-set=utf8mb4 -e "source $path" 2>&1 |
        Where-Object { $_ -notmatch 'Using a password on the command line' }
    if ($LASTEXITCODE -ne 0) { Write-Error "Stopped: $f failed (see the error above)."; exit 1 }
}
Write-Host "Done. Database atp_care rebuilt."
