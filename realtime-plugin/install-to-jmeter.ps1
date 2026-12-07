param(
    [string]$JMeterHome = "C:\Users\user\apache-jmeter-5.6.3"
)

$ErrorActionPreference = "Stop"

$PluginDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $PluginDir
$SourceJar = Join-Path $RepoRoot "dist\corrai-realtime-plugin.jar"
$TargetDir = Join-Path $JMeterHome "lib\ext"
$TargetJar = Join-Path $TargetDir "corrai-realtime-plugin.jar"

if (-not (Test-Path $SourceJar)) {
    throw "Built JAR not found at '$SourceJar'. Run build-jar.ps1 first."
}
if (-not (Test-Path $TargetDir)) {
    throw "JMeter lib\ext directory not found at '$TargetDir'. Check -JMeterHome."
}

Copy-Item -Path $SourceJar -Destination $TargetJar -Force
Write-Host "Installed CorrAI Real-Time Plugin to: $TargetJar"
