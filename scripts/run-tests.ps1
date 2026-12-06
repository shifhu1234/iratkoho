#Requires -Version 5.1
param(
    [switch]$SkipE2E,
    [string]$ReportPath = "docs/evidence/pytest-report.txt",
    [string]$BaseUrl = "http://web:8080",
    [string]$DockerNetwork = "iratkoho_iratkoho-net"
)

$ErrorActionPreference = "Stop"

Write-Host "Building Python 3.12 test runner image (iratkoho-test:local)..."
docker build -f tests/Dockerfile.test -t iratkoho-test:local .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Running ruff lint check..."
docker run --rm iratkoho-test:local ruff check services tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$pytestCmd = @("pytest", "-v")
if ($SkipE2E) {
    $pytestCmd += @("-m", "not e2e")
}

Write-Host "Running pytest inside iratkoho-test:local..."
if ($SkipE2E) {
    $output = docker run --rm iratkoho-test:local @pytestCmd 2>&1
} else {
    $output = docker run --rm --network $DockerNetwork -e "IRATKOHO_BASE_URL=$BaseUrl" iratkoho-test:local @pytestCmd 2>&1
}
$exitCode = $LASTEXITCODE

$output | Tee-Object -FilePath $ReportPath
exit $exitCode
