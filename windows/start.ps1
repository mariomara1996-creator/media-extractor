# Starts the app. On first run it fetches a private copy of Python.
$ErrorActionPreference = 'Stop'
$AppHome = Join-Path $env:LOCALAPPDATA 'Media Extractor'
$Py = Join-Path $AppHome 'python'
$Url = 'https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip'
try {
  New-Item -ItemType Directory -Force $AppHome | Out-Null
  if (-not (Test-Path (Join-Path $Py 'pythonw.exe'))) {
    Write-Host 'Hera e pare: duhet Python nga python.org (11 MB).'
    Read-Host 'Shtyp Enter per ta shkarkuar, ose mbyll dritaren' | Out-Null
    $Zip = Join-Path $AppHome 'python.zip'
    $New = Join-Path $AppHome 'python-new'
    & curl.exe -fL --proto '=https' --retry 3 -o $Zip $Url
    if ($LASTEXITCODE -ne 0) { throw 'Shkarkimi i Python deshtoi. Kontrollo internetin.' }
    if (Test-Path $New) { Remove-Item -Recurse -Force $New }
    Expand-Archive -Path $Zip -DestinationPath $New
    $Sig = Get-AuthenticodeSignature (Join-Path $New 'pythonw.exe')
    if ($Sig.Status -ne 'Valid' -or $Sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
      throw 'Nenshkrimi i Python nuk eshte i vlefshem.'
    }
    if (Test-Path $Py) { Remove-Item -Recurse -Force $Py }
    Move-Item $New $Py
    Remove-Item $Zip
  }
  $env:MX_HOME = $AppHome
  $env:PYTHONDONTWRITEBYTECODE = '1'
  $Server = Join-Path $PSScriptRoot 'server.py'
  Start-Process -FilePath (Join-Path $Py 'pythonw.exe') -ArgumentList ('"' + $Server + '"')
} catch {
  Write-Host ('Gabim: ' + $_.Exception.Message) -ForegroundColor Red
  exit 1
}
