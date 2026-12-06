#Requires -Version 5.1
param(
    [string]$EvidenceDir = "docs/evidence"
)

$ErrorActionPreference = "Continue"

New-Item -ItemType Directory -Path $EvidenceDir -Force | Out-Null
$absEvidence = (Resolve-Path $EvidenceDir).Path

Write-Host "=== 1/3: Gitleaks secret scan (full git history) ==="
$gitleaksReport = Join-Path $absEvidence "gitleaks-report.txt"
docker run --rm -v "${PWD}:/repo" ghcr.io/gitleaks/gitleaks:latest detect --source /repo --verbose --redact 2>&1 |
    Out-File -FilePath $gitleaksReport -Encoding utf8
if ($LASTEXITCODE -ne 0) {
    Get-Content $gitleaksReport
    Write-Error "Gitleaks detected potential secrets (exit $LASTEXITCODE)!"
    exit $LASTEXITCODE
}
Write-Host "[OK] Gitleaks clean -> $gitleaksReport"

Write-Host "=== 2/3: Trivy vulnerability scan on local images ==="
$trivyReport = Join-Path $absEvidence "trivy-report.txt"
"" | Out-File -FilePath $trivyReport -Encoding utf8
foreach ($img in @("iratkoho-api:local", "iratkoho-worker:local", "iratkoho-web:local")) {
    Write-Host "Scanning $img with Trivy..."
    "================ TRIVY SCAN: $img ================" | Out-File -FilePath $trivyReport -Append -Encoding utf8
    docker run --rm `
        -v //var/run/docker.sock:/var/run/docker.sock `
        aquasec/trivy:latest image --severity HIGH,CRITICAL --ignore-unfixed --format table $img 2>&1 |
        Out-File -FilePath $trivyReport -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Trivy scan failed for $img (exit $LASTEXITCODE)"
        exit $LASTEXITCODE
    }
}
Write-Host "[OK] Trivy report saved -> $trivyReport"

Write-Host "=== 3/3: Syft SPDX SBOM generation ==="
foreach ($pair in @(
    @{ Name = "api"; Image = "iratkoho-api:local" },
    @{ Name = "worker"; Image = "iratkoho-worker:local" },
    @{ Name = "web"; Image = "iratkoho-web:local" }
)) {
    $sbomFile = "sbom-$($pair.Name).spdx.json"
    Write-Host "Generating SPDX SBOM for $($pair.Image) -> $EvidenceDir/$sbomFile"
    docker run --rm `
        -v //var/run/docker.sock:/var/run/docker.sock `
        -v "${absEvidence}:/out" `
        anchore/syft:latest "docker:$($pair.Image)" -o "spdx-json=/out/$sbomFile"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Syft SBOM generation failed for $($pair.Image)"
        exit $LASTEXITCODE
    }
}

Write-Host "All local DevSecOps checks completed successfully!"
