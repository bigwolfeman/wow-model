# build.ps1 — build duelcore.dll + the C test executable with MSVC (VS2022).
# Flags mirror RL_Surf: /O2 /fp:precise (no FMA contraction / reassociation), /openmp.
param([switch]$TestsOnly, [switch]$Test)

$vcvars = "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if (-not (Test-Path $vcvars)) { Write-Error "vcvars64.bat not found"; exit 1 }
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force build | Out-Null

$src = "src\engine.cpp src\combat.cpp src\obs.cpp src\bots.cpp"
$flags = "/nologo /O2 /fp:precise /openmp /std:c++17 /EHsc /W3 /utf-8"

$cmds = @()
if (-not $TestsOnly) {
    $cmds += "cl $flags /DDUELCORE_BUILD /LD $src /Fe:build\duelcore.dll /Fo:build\ /link /IMPLIB:build\duelcore.lib"
}
New-Item -ItemType Directory -Force build\obj_test | Out-Null
$cmds += "cl $flags tests\test_engine.cpp $src /Fe:build\test_engine.exe /Fo:build\obj_test\"

foreach ($c in $cmds) {
    Write-Host ">> $c"
    cmd /c "call `"$vcvars`" >nul 2>&1 && $c"
    if ($LASTEXITCODE -ne 0) { Write-Error "build failed: $c"; exit 1 }
}
Write-Host "build OK"
if ($Test) {
    & .\build\test_engine.exe
    if ($LASTEXITCODE -ne 0) { Write-Error "tests failed"; exit 1 }
}
