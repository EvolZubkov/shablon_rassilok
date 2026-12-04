$SourceDir   = "D:\cod\EmailBuilder\shablon_rassilok"
$NetworkRoot = (Get-Location).Path

# Собираем кириллические имена безопасно (независимо от кодировки файла)
$DirB2C   = -join ([char[]](0x041F,0x043E,0x0447,0x0442,0x0435,0x043B,0x044C,0x0435,0x0020,0x0042,0x0032,0x0043)) # Почтелье B2C
$DirWin   = -join ([char[]](0x0412,0x0438,0x043D,0x0434,0x043E,0x0443,0x0441)) # Виндоус
$DirLin   = -join ([char[]](0x041B,0x0438,0x043D,0x0443,0x043A,0x0441)) # Линукс
$DirDUZ   = -join ([char[]](0x0414,0x0423,0x0417)) # ДУЗ
$DirPochL = -join ([char[]](0x041F,0x043E,0x0447,0x0442,0x0435,0x043B,0x044C,0x0435,0x0020,0x004C,0x0069,0x006E,0x0075,0x0078)) # Почтелье Linux
$DirPochW = -join ([char[]](0x041F,0x043E,0x0447,0x0442,0x0435,0x043B,0x044C,0x0435,0x0020,0x0057,0x0069,0x006E,0x0064,0x006F,0x0077,0x0073)) # Почтелье Windows
$DirHR    = -join ([char[]](0x041F,0x043E,0x0447,0x0442,0x0435,0x043B,0x044C,0x0435,0x0020,0x0432,0x043D,0x0443,0x0442,0x0440,0x0438,0x043A,0x043E,0x043C)) # Почтелье внутриком

# Обновлённые правила (берём b2c_nobulk вместо обычного b2c)
$Rules = @(
    @{ Pattern = "*b2c_nobulk_linux*.zip"; Dest = "$DirB2C\$DirLin" }
    @{ Pattern = "*b2c_nobulk_win*.zip";   Dest = "$DirB2C\$DirWin" }
    @{ Pattern = "*duz_linux*.zip";        Dest = "$DirDUZ\$DirPochL" }
    @{ Pattern = "*duz_win*.zip";          Dest = "$DirDUZ\$DirPochW" }
    @{ Pattern = "*hr_linux*.zip";         Dest = "$DirHR\$DirLin" }
    @{ Pattern = "*hr_win*.zip";           Dest = "$DirHR\$DirWin" }
)

Write-Host "Source: $SourceDir" -ForegroundColor Cyan
Write-Host "Server: $NetworkRoot`n" -ForegroundColor Cyan

foreach ($rule in $Rules) {
    # Берём самый свежий файл по маске (на случай если локально лежат несколько версий)
    $file = Get-ChildItem -Path $SourceDir -Filter $rule.Pattern -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1

    if (-not $file) {
        Write-Host "[SKIP] Not found: $($rule.Pattern)" -ForegroundColor Yellow
        continue
    }

    $targetFolder = Join-Path -Path $NetworkRoot -ChildPath $rule.Dest

    if (-not (Test-Path $targetFolder)) {
        Write-Host "[ERROR] Target folder not found: $targetFolder" -ForegroundColor Red
        continue
    }

    # 1. Удаляем старые архивы Pochtelye_*.zip в сетевой папке
    $oldZips = Get-ChildItem -Path $targetFolder -Filter "Pochtelye_*.zip" -File
    foreach ($old in $oldZips) {
        Remove-Item -Path $old.FullName -Force
        Write-Host "[DEL] Removed old: $($old.Name) from $($rule.Dest)" -ForegroundColor DarkGray
    }

    # 2. Копируем новый архив
    Copy-Item -Path $file.FullName -Destination $targetFolder -Force
    Write-Host "[OK]  Copied new:  $($file.Name) ---> $($rule.Dest)`n" -ForegroundColor Green
}

Write-Host "Done!" -ForegroundColor Cyan
