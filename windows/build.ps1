param(
    [Parameter(Mandatory)] [string] $Nsis,
    [string] $Python = "python",
    [string] $BuildDirectory = "build\windows"
)

$ErrorActionPreference = "Stop"
$source = Split-Path -Parent $PSScriptRoot
$build = [IO.Path]::GetFullPath($BuildDirectory)
$compiler = (Resolve-Path -LiteralPath $Nsis).Path
New-Item -ItemType Directory -Path $build -Force | Out-Null
Push-Location -LiteralPath $source
try {
    $version = & $Python -c 'import screenshot_cleaner; print(screenshot_cleaner.__version__)'
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw "Cannot read the application version." }
    $icon = Join-Path $source "assets\jingtuxia.ico"
    $windowIcon = Join-Path $source "assets\jingtuxia.png"
    $argumentList = @(
        "-m", "PyInstaller", "--noconfirm", "--windowed", "--onefile", "--noupx", "--name", "ScreenshotPrivacyCleaner",
        "--paths", $source, "--icon", $icon, "--add-data", "$windowIcon;assets",
        "--add-data", "$(Join-Path $source LICENSE);.",
        "--workpath", (Join-Path $build "bundler"), "--distpath", (Join-Path $build "payload"),
        "--specpath", $build, (Join-Path $PSScriptRoot "launcher.py")
    )
    & $Python @argumentList
    if ($LASTEXITCODE -ne 0) { throw "Packaging failed." }

    $licenses = & $Python -c 'from pathlib import Path; from importlib.metadata import distribution; import sys,json; root=Path(sys.base_prefix); d=distribution("Pillow"); print(json.dumps([str(root/"LICENSE.txt"), str(next(d.locate_file(p) for p in d.files if p.name=="LICENSE" and "licenses" in p.parts)), str(next((root/"tcl").glob("tk*/license.terms")))]))' | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $licenses.Count -ne 3) { throw "Unable to locate the bundled component licenses." }
    $app = Join-Path $build "payload\ScreenshotPrivacyCleaner.exe"
    $output = Join-Path $build "JingTuXia-${version}-Windows-x64-Setup.exe"
    & $compiler "/INPUTCHARSET" "UTF8" "/DAPP_EXE=$app" "/DAPP_ICON=$icon" "/DAPP_LICENSE=$(Join-Path $source LICENSE)" "/DAPP_NOTICES=$(Join-Path $source 'THIRD_PARTY_NOTICES.md')" "/DPYTHON_LICENSE=$($licenses[0])" "/DPILLOW_LICENSE=$($licenses[1])" "/DTK_LICENSE=$($licenses[2])" "/DAPP_VERSION=$version" "/DINSTALLER_OUTPUT=$output" (Join-Path $PSScriptRoot "installer.nsi")
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $output -PathType Leaf)) { throw "Installer build failed." }
    Get-Item -LiteralPath $app,$output | Select-Object FullName,Length
}
finally {
    Pop-Location
}
