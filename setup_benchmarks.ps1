$ErrorActionPreference = "Stop"

$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExtDir = if ($env:OJANVU_EXTERNAL_DIR) { $env:OJANVU_EXTERNAL_DIR } else { Join-Path $RepoDir "external_benchmarks" }
New-Item -ItemType Directory -Force -Path $ExtDir | Out-Null

function Clone-IfMissing {
    param([string]$Name, [string]$Url)
    $Target = Join-Path $ExtDir $Name
    if (Test-Path $Target) {
        Write-Host "[OK] $Name already exists in $Target"
    } else {
        Write-Host "[CLONE] $Name <- $Url"
        git clone --depth 1 $Url $Target
    }
}

Clone-IfMissing "QASMBench" "https://github.com/pnnl/QASMBench.git"
Clone-IfMissing "QC-App-Oriented-Benchmarks" "https://github.com/SRI-International/QC-App-Oriented-Benchmarks.git"
Clone-IfMissing "mqt-bench" "https://github.com/munich-quantum-toolkit/bench.git"
Clone-IfMissing "qscore" "https://github.com/TNO-Quantum/qscore.git"
Clone-IfMissing "qubo-benchmark" "https://github.com/ml-uhh/qubo-benchmark.git"

$QoblibDir = Join-Path $ExtDir "QOBLIB"
if (Test-Path (Join-Path $QoblibDir "07-independentset")) {
    Write-Host "[OK] QOBLIB (07-independentset) already exists in $QoblibDir"
} else {
    Write-Host "[CLONE] QOBLIB (sparse: 07-independentset) <- https://github.com/ZIB-AOPT/QOBLIB.git"
    if (Test-Path $QoblibDir) { Remove-Item -Recurse -Force $QoblibDir }
    git clone --depth 1 --filter=blob:none --sparse "https://github.com/ZIB-AOPT/QOBLIB.git" $QoblibDir
    git -C $QoblibDir sparse-checkout set 07-independentset
}

Write-Host ""
Write-Host "[DONE] Windows external benchmark suites ready in $ExtDir"
Write-Host "Run all native Windows stages (Stages 1 and 3-10):"
Write-Host "  python run_validation.py --stages 1,3-10"
Write-Host ""
Write-Host "Note: Stage 2 (NIST SP 800-90B C++ binary ea_non_iid) requires WSL (Ubuntu) or Linux/macOS with setup_benchmarks.sh."
