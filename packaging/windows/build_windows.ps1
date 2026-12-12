$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")

Push-Location $Root
try {
    python -m pip install -e ".[dev]"
    pyinstaller --noconfirm --clean (Join-Path $PSScriptRoot "axiomcash-core.spec")

    $iss = Join-Path $PSScriptRoot "installer.iss"
    $iscc = Get-Command iscc -ErrorAction SilentlyContinue
    if ($null -eq $iscc) {
        $wingetTools = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages\JRSoftware.InnoSetup_8wekyb3d8bbwe\tools"
        $localInstall = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
        if (Test-Path $wingetTools) { $env:Path = "$wingetTools;$env:Path" }
        $iscc = Get-Command iscc -ErrorAction SilentlyContinue
        if ($null -eq $iscc -and (Test-Path $localInstall)) { $iscc = [pscustomobject]@{ Source = $localInstall } }
    }
    if ($null -eq $iscc) {
        Write-Warning "Inno Setup compiler (iscc.exe) was not found. The portable exe directory was built, but the installer was skipped."
    } else {
        & $iscc.Source $iss
    }
}
finally {
    Pop-Location
}
