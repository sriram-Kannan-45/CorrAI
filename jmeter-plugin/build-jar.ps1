param(
    [string]$JMeterHome = "C:\Users\user\apache-jmeter-5.6.3"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$PluginRoot = $PSScriptRoot
$TargetDir = Join-Path $PluginRoot "target"
$ClassesDir = Join-Path $TargetDir "classes"
$TestClassesDir = Join-Path $TargetDir "test-classes"
$TestWorkDir = Join-Path $TargetDir "test-work"
$DistDir = Join-Path $RepoRoot "dist"
$JarPath = Join-Path $DistDir "correlateiq-jmeter-plugin.jar"

$JdkDir = Get-ChildItem "C:\Program Files\Java" -Directory |
    Sort-Object Name -Descending |
    Select-Object -First 1 -ExpandProperty FullName
$Javac = Join-Path $JdkDir "bin\javac.exe"
$Java = Join-Path $JdkDir "bin\java.exe"
$Jar = Join-Path $JdkDir "bin\jar.exe"

if (-not (Test-Path $Javac)) { throw "javac not found at $Javac" }
if (-not (Test-Path "$JMeterHome\lib\ext\ApacheJMeter_core.jar")) {
    throw "Apache JMeter not found at $JMeterHome"
}

if (Test-Path $TargetDir) { Remove-Item $TargetDir -Recurse -Force }
New-Item -ItemType Directory -Path $ClassesDir -Force | Out-Null
New-Item -ItemType Directory -Path $TestClassesDir -Force | Out-Null
New-Item -ItemType Directory -Path $TestWorkDir -Force | Out-Null
New-Item -ItemType Directory -Path $DistDir -Force | Out-Null

$JMeterCp = "$JMeterHome\lib\ext\*;$JMeterHome\lib\*"

Write-Host "1. Compiling CorrelateIQ JMeter plugin (Java 8 compatible bytecode)..."
$MainSources = Get-ChildItem "$PluginRoot\src\main\java" -Recurse -Filter "*.java" |
    Select-Object -ExpandProperty FullName
& $Javac --release 8 -encoding UTF-8 -cp $JMeterCp -d $ClassesDir $MainSources
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Copy-Item "$PluginRoot\src\main\resources\*" -Destination $ClassesDir -Recurse -Force

$ManifestPath = Join-Path $TargetDir "MANIFEST.MF"
@"
Manifest-Version: 1.0
Implementation-Title: CorrelateIQ JMeter Plugin
Implementation-Version: 0.1.0

"@ | Set-Content -Path $ManifestPath -Encoding ASCII

Write-Host "2. Packaging $JarPath..."
& $Jar cfm $JarPath $ManifestPath -C $ClassesDir .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "3. Generating standard fixtures for JAR integration test..."
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$FxDir = Join-Path $TestWorkDir "fx"
& $Python -c "from pathlib import Path; from fixtures.generator import generate_standard_fixtures; generate_standard_fixtures(Path(r'$FxDir'))"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "4. Compiling and running CorrelateIQPluginTest against JMeter 5.6.3..."
$TestSources = Get-ChildItem "$PluginRoot\src\test\java" -Recurse -Filter "*.java" |
    Select-Object -ExpandProperty FullName
$TestCp = "$JarPath;$JMeterCp"
& $Javac --release 8 -encoding UTF-8 -cp $TestCp -d $TestClassesDir $TestSources
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$ExePath = Join-Path $RepoRoot ".venv\Scripts\correlateiq.exe"
$OutDir = Join-Path $TestWorkDir "out"
& $Java -cp "$TestClassesDir;$TestCp" com.correlateiq.jmeter.CorrelateIQPluginTest `
    $JMeterHome $ExePath $FxDir $OutDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "SUCCESS: Built and verified $JarPath"
