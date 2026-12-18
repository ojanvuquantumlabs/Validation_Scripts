#!/usr/bin/env python3
"""Sequential hardware validation runner for Ojanvu Planck 2."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

from lib.config import get_api_base, get_device_id, get_external_dir, get_results_dir, load_api_key

REPO_DIR = Path(__file__).resolve().parent
BENCH_DIR = REPO_DIR / "benchmarks"

STAGES: Dict[int, Tuple[str, str, str]] = {
    1: ("Cloud Bridge & QUBO/Ising Solver (N=1..336)", "stage1_bridge_and_solver.py", "stage1_bridge_and_solver.json"),
    2: ("Optical SPAM, Born Sweep & NIST SP 800-90B/22", "stage2_optics_spam_rng.py", "stage2_optics_spam_rng.json"),
    3: ("Chromatic QEC, GKP Voronoi & Distance Scaling", "stage3_qec_gkp_scaling.py", "stage3_qec_gkp_scaling.json"),
    4: ("QCVV: pyGSTi (CPTP), RB, Dynamic MBQC, Mirror & CHSH/QV", "stage4_qcvv_pygsti_rb_mirror.py", "stage4_qcvv_pygsti_rb_mirror.json"),
    5: ("Gate Suites: QASMBench, QED-C & MQT Bench", "stage5_gate_suites.py", "stage5_gate_suites.json"),
    6: ("TNO-Quantum Q-Score (N=16..336)", "stage6_qscore.py", "stage6_qscore.json"),
    7: ("QOBLIB, QPLIB, Dense Ising & TTS99", "stage7_qubo_ising_tts.py", "stage7_qubo_ising_tts.json"),
    8: ("Optical VQE (H2, HeH+, LiH, Active Space) & TI Control", "stage8_optical_vqe.py", "stage8_optical_vqe.json"),
    9: ("Longitudinal Stability, Drift & P3329 Energy Bound", "stage9_stability_energy.py", "stage9_stability_energy.json"),
    10: ("Qubit & Qumode Capacity (64Q, 128Q, 336Q / 1,008 Qumodes)", "stage10_qubit_capacity.py", "stage10_qubit_capacity.json"),
}


def parse_stages(spec: str) -> List[int]:
    if spec.strip().lower() == "all":
        return list(range(1, 11))
    out: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            for idx in range(int(lo_s), int(hi_s) + 1):
                if idx not in out:
                    out.append(idx)
        else:
            idx = int(part)
            if idx not in out:
                out.append(idx)
    for idx in out:
        if idx not in STAGES:
            raise ValueError(f"Invalid stage number: {idx} (expected 1..10)")
    return out


def collect_job_ids(obj, out: set) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("job_id", "jid") and isinstance(v, str) and v.startswith("oj_job_"):
                out.add(v)
            else:
                collect_job_ids(v, out)
    elif isinstance(obj, list):
        for item in obj:
            collect_job_ids(item, out)


def default_python() -> str:
    local_venv = REPO_DIR / ".venv" / "bin" / "python"
    if local_venv.exists():
        return str(local_venv)
    return sys.executable


def main() -> int:
    parser = argparse.ArgumentParser(description="Sequential Ojanvu Planck 2 Hardware Validation Runner")
    parser.add_argument("--stages", default="all", help="Comma-separated or range list (e.g. '1,2,8', '1-5', or 'all')")
    parser.add_argument("--python", default=None, help="Python executable for running benchmark scripts")
    parser.add_argument("--results-dir", default=None, help="Override output directory (default: ./results)")
    parser.add_argument("--stop-on-fail", action="store_true", help="Stop remaining stages if any stage exits non-zero")
    parser.add_argument("--full-qrng", action="store_true", help="Enable 1,000,000-bit /v1/qrng NIST SP 800-90B/22 audit in Stage 2")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved paths and commands without calling hardware")
    args = parser.parse_args()

    selected = parse_stages(args.stages)
    py_exe = args.python or default_python()
    results_dir = Path(args.results_dir) if args.results_dir else get_results_dir()

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["OJANVU_RESULTS_DIR"] = str(results_dir)
    if args.full_qrng:
        env["OJANVU_FULL_QRNG"] = "1"
    if not env.get("SSL_CERT_FILE"):
        probe = subprocess.run(
            [py_exe, "-c", "import certifi; print(certifi.where())"],
            capture_output=True,
            text=True,
        )
        if probe.returncode == 0 and Path(probe.stdout.strip()).is_file():
            env["SSL_CERT_FILE"] = probe.stdout.strip()
        elif Path("/etc/ssl/cert.pem").is_file():
            env["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"

    print("=" * 80)
    print("  OJANVU PLANCK 2 HARDWARE VALIDATION SUITE")
    print("=" * 80)
    print(f"  API Base     : {get_api_base()}")
    print(f"  Device       : {get_device_id() or 'auto (cloud queue)'}")
    print(f"  Results Dir  : {results_dir}")
    print(f"  External Dir : {get_external_dir()}")
    print(f"  Python       : {py_exe}")
    print(f"  Stages       : {selected} (sequential execution)")

    if args.dry_run:
        for s in selected:
            label, script_name, json_name = STAGES[s]
            script_path = BENCH_DIR / script_name
            assert script_path.is_file(), f"Missing script: {script_path}"
            print(f"  [DRY-RUN Stage {s}] {py_exe} benchmarks/{script_name} -> {results_dir / json_name} ({label})")
        return 0

    env["OJANVU_API_KEY"] = load_api_key()
    results_dir.mkdir(parents=True, exist_ok=True)

    summary_rows = []
    all_jobs = set()

    for s in selected:
        label, script_name, json_name = STAGES[s]
        script_path = BENCH_DIR / script_name
        print(f"\n>>> Starting Stage {s}/10: {label} (benchmarks/{script_name})", flush=True)
        t0 = time.perf_counter()
        proc = subprocess.run([py_exe, str(script_path)], cwd=str(REPO_DIR), env=env)
        dt = time.perf_counter() - t0
        ok = proc.returncode == 0

        json_path = results_dir / json_name
        stage_jobs = set()
        if json_path.is_file():
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
                collect_job_ids(data, stage_jobs)
                all_jobs |= stage_jobs
            except Exception:
                pass

        summary_rows.append((s, label, ok, dt, len(stage_jobs)))
        status_str = "PASS" if ok else f"FAIL (rc={proc.returncode})"
        print(f"<<< Stage {s} {status_str} in {dt:.1f}s | distinct_jobs={len(stage_jobs)}", flush=True)
        if not ok and args.stop_on_fail:
            break

    print("\n" + "=" * 80)
    print("  VALIDATION SUMMARY")
    print("=" * 80)
    passed = sum(1 for _, _, ok, _, _ in summary_rows if ok)
    for s, label, ok, dt, nj in summary_rows:
        print(f"  Stage {s}: {'PASS' if ok else 'FAIL':4s} | {dt:6.1f}s | {nj:3d} jobs | {label}")
    print(f"\n  Passed: {passed}/{len(summary_rows)} | Total distinct QPU job_ids: {len(all_jobs)}")
    return 0 if passed == len(summary_rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
