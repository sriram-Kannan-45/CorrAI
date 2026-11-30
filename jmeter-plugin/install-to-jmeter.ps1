param(
    [string]$JMeterHome = "C:\Users\user\apache-jmeter-5.6.3"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$JarSrc = Join-Path $RepoRoot "dist\correlateiq-jmeter-plugin.jar"
$ExtDir = Join-Path $JMeterHome "lib\ext"

if (-not (Test-Path $JarSrc)) {
    throw "Plugin JAR not found at $JarSrc. Run jmeter-plugin\build-jar.ps1 first."
}
if (-not (Test-Path $ExtDir)) {
    throw "JMeter lib\ext directory not found at $ExtDir"
}

Copy-Item $JarSrc -Destination (Join-Path $ExtDir "correlateiq-jmeter-plugin.jar") -Force
Write-Host "Installed correlateiq-jmeter-plugin.jar into $ExtDir"
Write-Host "Restart JMeter and open: Tools -> CorrelateIQ Auto-Correlate..."
