# Spectra Windows PowerShell kurucusu (⚠ gerçek Windows makinesinde doğrulanmadı)
$ErrorActionPreference = "Stop"

$Owner = "__OWNER__"
$Placeholder = "__OWN" + "ER__"
$Repo = "spectra"

$Py = $null
foreach ($cand in @("python", "py")) {
    if (Get-Command $cand -ErrorAction SilentlyContinue) {
        $ok = & $cand -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
        if ($LASTEXITCODE -eq 0) { $Py = $cand; break }
    }
}
if (-not $Py) {
    Write-Error "[install] Python >= 3.10 bulunamadı."
    exit 1
}

$Url = $env:SPECTRA_BOOTSTRAP_URL
if (-not $Url) {
    $EffOwner = if ($env:SPECTRA_OWNER) { $env:SPECTRA_OWNER } else { $Owner }
    if (-not $EffOwner -or $EffOwner -eq $Placeholder) {
        Write-Error "[install] SPECTRA_OWNER veya SPECTRA_BOOTSTRAP_URL tanımlı değil."
        exit 1
    }
    $Url = "https://github.com/$EffOwner/$Repo/releases/latest/download/bootstrap.py"
}

$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("spectra-bootstrap-" + [System.Guid]::NewGuid().ToString("N") + ".py")
try {
    Invoke-WebRequest -Uri $Url -OutFile $Tmp -UseBasicParsing
    & $Py $Tmp @args
    exit $LASTEXITCODE
} finally {
    if (Test-Path $Tmp) { Remove-Item -Force $Tmp -ErrorAction SilentlyContinue }
}
