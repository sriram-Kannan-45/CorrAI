param(
    [string]$JMeterHome = "C:\Users\user\apache-jmeter-5.6.3",
    [switch]$SkipTest
)

$ErrorActionPreference = "Stop"

$PluginDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $PluginDir
$BuildDir = Join-Path $PluginDir "target"
$MainClasses = Join-Path $BuildDir "classes"
$TestClasses = Join-Path $BuildDir "test-classes"
$DistDir = Join-Path $RepoRoot "dist"
$JarPath = Join-Path $DistDir "corrai-realtime-plugin.jar"

function Find-JdkBinDir {
    $candidates = @()
    if ($env:JAVA_HOME) {
        $candidates += (Join-Path $env:JAVA_HOME "bin")
    }
    $javacCmd = Get-Command javac -ErrorAction SilentlyContinue
    if ($javacCmd) {
        $candidates += (Split-Path -Parent $javacCmd.Source)
    }
    $javaRoot = "C:\Program Files\Java"
    if (Test-Path $javaRoot) {
        Get-ChildItem -Path $javaRoot -Directory | Sort-Object Name -Descending | ForEach-Object {
            $candidates += (Join-Path $_.FullName "bin")
        }
    }
    foreach ($dir in $candidates) {
        if ($dir -and (Test-Path (Join-Path $dir "javac.exe")) -and (Test-Path (Join-Path $dir "jar.exe"))) {
            return $dir
        }
    }
    throw "Could not find JDK tools (javac.exe, jar.exe). Set JAVA_HOME or install JDK 8+."
}

$JdkBin = Find-JdkBinDir
$JavacExe = Join-Path $JdkBin "javac.exe"
$JarExe = Join-Path $JdkBin "jar.exe"
$JavaExe = Join-Path $JdkBin "java.exe"

$CoreJar = Join-Path $JMeterHome "lib\ext\ApacheJMeter_core.jar"
if (-not (Test-Path $CoreJar)) {
    throw "Apache JMeter not found at '$JMeterHome' (missing $CoreJar). Pass -JMeterHome."
}

if (Test-Path $BuildDir) {
    Remove-Item -Path $BuildDir -Recurse -Force
}
New-Item -ItemType Directory -Path $MainClasses -Force | Out-Null
New-Item -ItemType Directory -Path $DistDir -Force | Out-Null

$JMeterCp = (Join-Path $JMeterHome "lib\ext\*") + ";" + (Join-Path $JMeterHome "lib\*")
$MainSources = @(Get-ChildItem -Path (Join-Path $PluginDir "src\main\java") -Recurse -Filter *.java | ForEach-Object { $_.FullName })
if ($MainSources.Count -eq 0) {
    throw "No Java sources found under src\main\java."
}

& $JavacExe --release 8 -Xlint:unchecked -Xlint:-options -encoding UTF-8 -cp $JMeterCp -d $MainClasses $MainSources
if ($LASTEXITCODE -ne 0) {
    throw "javac failed with exit code $LASTEXITCODE."
}

$ResourceDir = Join-Path $PluginDir "src\main\resources"
if (Test-Path $ResourceDir) {
    Copy-Item -Path (Join-Path $ResourceDir "*") -Destination $MainClasses -Recurse -Force
}

$ManifestPath = Join-Path $BuildDir "MANIFEST.MF"
@"
Manifest-Version: 1.0
Implementation-Title: CorrAI Real-Time JMeter Auto-Correlation Plugin
Implementation-Version: 0.1.0
Implementation-Vendor: CorrAI

"@ | Set-Content -Path $ManifestPath -Encoding ASCII

& $JarExe cfm $JarPath $ManifestPath -C $MainClasses .
if ($LASTEXITCODE -ne 0) {
    throw "jar packaging failed with exit code $LASTEXITCODE."
}
Write-Host "Built JAR: $JarPath"

if (-not $SkipTest) {
    $VenvExe = Join-Path $RepoRoot ".venv\Scripts\correlateiq.exe"
    if (-not (Test-Path $VenvExe)) {
        $VenvExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    }
    New-Item -ItemType Directory -Path $TestClasses -Force | Out-Null
    $TestSources = @(Get-ChildItem -Path (Join-Path $PluginDir "src\test\java") -Recurse -Filter *.java | ForEach-Object { $_.FullName })
    if ($TestSources.Count -gt 0) {
        $TestCp = "$JarPath;$JMeterCp"
        & $JavacExe --release 8 -Xlint:unchecked -Xlint:-options -encoding UTF-8 -cp $TestCp -d $TestClasses $TestSources
        if ($LASTEXITCODE -ne 0) {
            throw "Test compilation failed with exit code $LASTEXITCODE."
        }
        $TestOut = Join-Path $BuildDir "test-out"
        New-Item -ItemType Directory -Path $TestOut -Force | Out-Null
        $RunCp = "$TestClasses;$JarPath;$JMeterCp"
        & $JavaExe "-Dcorrelateiq.exe=$VenvExe" -cp $RunCp com.corrai.realtime.jmeter.CorrAIRealtimePluginTest $JMeterHome $VenvExe $TestOut
        if ($LASTEXITCODE -ne 0) {
            throw "CorrAIRealtimePluginTest failed with exit code $LASTEXITCODE."
        }
    }
}
