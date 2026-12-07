#!/usr/bin/env python3
"""Stage 1: Cloud bridge health, Bell-2Q OpenQASM, and N=32..336 QUBO/Ising solver checks."""

from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import get_api_base, get_device_id, get_results_dir, load_api_key, get_ssl_context
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
STUDIO_URL = os.environ.get("OJANVU_STUDIO_URL", "https://studio.ojanvu.com/")
DEVICE_ID = get_device_id()
RESULTS_DIR = get_results_dir()
OUT_PATH = RESULTS_DIR / "stage1_bridge_and_solver.json"
SEED = 20261206

API_KEY = load_api_key()


def http_get_json(path: str, timeout: float = 20.0) -> Any:
    req = urllib.request.Request(f"{API_BASE}{path}", headers={"X-API-Key": API_KEY})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.loads(r.read().decode("utf-8"))


def http_post_json(path: str, payload: Dict[str, Any], timeout: float = 60.0) -> Any:
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"X-API-Key": API_KEY, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {e.code} on {path}: {body}") from e


def fetch_text(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Ojanvu-Validation/1.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return r.read().decode("utf-8", errors="ignore")


def submit_and_poll(path: str, payload: Dict[str, Any], timeout_s: float = 180.0) -> Tuple[Dict[str, Any], float]:
    t0 = time.time()
    sub = http_post_json(path, payload, timeout=60.0)
    job_id = sub.get("job_id")
    if not job_id:
        raise RuntimeError(f"Missing job_id in submission response: {sub}")

    status = sub.get("status", "QUEUED")
    last_resp = sub
    while time.time() - t0 < timeout_s:
        if status in ("COMPLETED", "FAILED", "CANCELLED"):
            return last_resp, round(time.time() - t0, 3)
        time.sleep(0.5)
        last_resp = http_get_json(f"/v1/jobs/{job_id}", timeout=20.0)
        status = last_resp.get("status", "UNKNOWN")

    raise TimeoutError(f"Job {job_id} timed out after {timeout_s}s in status={status}")


def generate_gnp_maxcut(n: int, p: float = 0.5, seed: int = SEED) -> Tuple[List[List[int]], List[List[float]], int]:
    """Generate deterministic G(n, p) adjacency + upper-triangular Max-Cut QUBO matrix."""
    rng = random.Random(seed + n)
    adj = [[0] * n for _ in range(n)]
    Q = [[0.0] * n for _ in range(n)]
    m_edges = 0
    for i in range(n):
        for j in range(i + 1, n):
            if rng.random() < p:
                adj[i][j] = 1
                adj[j][i] = 1
                Q[i][i] -= 1.0
                Q[j][j] -= 1.0
                Q[i][j] = 2.0
                m_edges += 1
    return adj, Q, m_edges


def eval_qubo_scalar(Q: List[List[float]], bits: List[int]) -> float:
    n = len(bits)
    e = 0.0
    for i in range(n):
        if bits[i]:
            e += float(Q[i][i])
            row_i = Q[i]
            for j in range(i + 1, n):
                if bits[j]:
                    e += float(row_i[j]) + float(Q[j][i])
    return e


def eval_maxcut_scalar(adj: List[List[int]], bits: List[int]) -> int:
    n = len(bits)
    cut = 0
    for i in range(n):
        bi = bits[i]
        row_i = adj[i]
        for j in range(i + 1, n):
            if row_i[j] and bi != bits[j]:
                cut += 1
    return cut


def generate_gaussian_ising(n: int, seed: int = SEED) -> Tuple[List[List[float]], List[float]]:
    """Deterministic upper-triangular J and field h for spin glass E = -sum h_i s_i - sum_{i<j} J_ij s_i s_j."""
    rng = random.Random(seed + 1000 + n)
    J = [[0.0] * n for _ in range(n)]
    h = [round(rng.gauss(0.0, 1.0), 3) for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            J[i][j] = round(rng.gauss(0.0, 1.0), 3)
    return J, h


def eval_ising_scalar(J: List[List[float]], h: List[float], spins: List[int]) -> float:
    n = len(spins)
    e = 0.0
    for i in range(n):
        si = spins[i]
        e -= float(h[i]) * si
        row_i = J[i]
        for j in range(i + 1, n):
            e -= float(row_i[j]) * si * spins[j]
    return e


def sa_ising_reference(J: List[List[float]], h: List[float], restarts: int = 24, sweeps: int = 80, seed: int = SEED) -> Tuple[float, float]:
    """Pure-Python scalar Simulated Annealing reference (immune to BLAS matmul overflow)."""
    rng = random.Random(seed + 777)
    n = len(h)
    # Build symmetric lookup for O(N) delta energy evaluation
    J_sym = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            J_sym[i][j] = J[i][j]
            J_sym[j][i] = J[i][j]

    t0 = time.time()
    best_e = float("inf")
    for _ in range(restarts):
        spins = [1 if rng.random() < 0.5 else -1 for _ in range(n)]
        cur_e = eval_ising_scalar(J, h, spins)
        for sw in range(sweeps):
            temp = max(0.05, 4.0 * (0.05 / 4.0) ** (sw / max(1, sweeps - 1)))
            for i in range(n):
                local = h[i]
                row = J_sym[i]
                for j in range(n):
                    local += row[j] * spins[j]
                delta = 2.0 * spins[i] * local
                if delta <= 0.0 or rng.random() < math.exp(-delta / temp):
                    spins[i] = -spins[i]
                    cur_e += delta
        if cur_e < best_e:
            best_e = cur_e
    return best_e, round((time.time() - t0) * 1000.0, 2)


def atos_beta(cut: int, n: int, m_edges: int) -> float:
    rand_cut = 0.5 * m_edges
    denom = 0.178 * (n ** 1.5)
    return (cut - rand_cut) / denom


def run_check_1_1() -> Dict[str, Any]:
    print("\n[1.1] Checking Cloud Device Health & Studio Deployment...", flush=True)
    res: Dict[str, Any] = {"name": "1.1 Device & Studio Deployment", "passed": False}
    try:
        devs = http_get_json("/v1/devices").get("devices", [])
        target = next((d for d in devs if d.get("id") == DEVICE_ID), None)
        if not target:
            raise RuntimeError(f"Device {DEVICE_ID} not found in /v1/devices")

        html = fetch_text(STUDIO_URL)
        m = re.search(r"app\.js\?v=(\d+)", html)
        studio_ver = f"app.js?v={m.group(1)}" if m else "UNKNOWN"

        ok_dev = (
            target.get("status") == "ONLINE"
            and target.get("optical_status") == "PASS"
            and bool(target.get("is_physically_present"))
        )
        ok_ver = studio_ver == "app.js?v=85"
        res.update({
            "passed": bool(ok_dev and ok_ver),
            "device": target,
            "studio_asset_version": studio_ver,
            "expected_studio_asset_version": "app.js?v=85",
        })
        print(
            f"      Device={target.get('name')} ({target.get('id')}) status={target.get('status')} "
            f"optical={target.get('optical_status')} present={target.get('is_physically_present')} | "
            f"Studio={studio_ver} -> {'PASS' if res['passed'] else 'FAIL'}",
            flush=True,
        )
    except Exception as exc:
        res["error"] = str(exc)
        print(f"      [FAIL] {exc}", flush=True)
    return res


def run_check_1_2() -> Dict[str, Any]:
    print("\n[1.2] Running Bell-2Q OpenQASM & Live qec_telemetry Audit (/v1/jobs)...", flush=True)
    res: Dict[str, Any] = {"name": "1.2 Bell-2Q Pure Optical & qec_telemetry", "passed": False}
    qasm = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[2];\nh q[0];\ncx q[0],q[1];\nmeasure q -> c;'
    try:
        job, wall_s = submit_and_poll(
            "/v1/jobs",
            {"name": "Stage1-Bell-2Q-Telemetry", "circuit": qasm, "shots": 40, "device_id": DEVICE_ID},
            timeout_s=120.0,
        )
        res["job_id"] = job.get("job_id")
        res["status"] = job.get("status")
        res["wall_s"] = wall_s
        if job.get("status") != "COMPLETED":
            res["error"] = job.get("error") or job.get("raw_result")
            print(f"      [FAIL] status={job.get('status')} err={res['error']}", flush=True)
            return res

        raw = str(job.get("raw_result") or "")
        qasm_res: Dict[str, Any] = {}
        for line in reversed(raw.splitlines()):
            s = line.strip()
            if s.startswith("{") and '"qasm_result"' in s:
                qasm_res = json.loads(s).get("qasm_result", {})
                break

        counts = {str(k): int(v) for k, v in (job.get("counts") or qasm_res.get("counts") or {}).items()}
        total = sum(counts.values())
        parity = ((counts.get("00", 0) + counts.get("11", 0)) / total) if total else 0.0
        arch = qasm_res.get("architecture")
        qec_en = qasm_res.get("qec_enabled")
        qec_tel = qasm_res.get("qec_telemetry") or {}
        tel_ok = all(
            k in qec_tel
            for k in ("measurements", "chromatic_faults_rejected", "gkp_syndromes_in_voronoi", "mean_abs_delta_q")
        )
        passed = (arch in ("HYBRID_CQO_MBQC_ADAPTIVE", "PURE_OPTICAL_CQO_MBQC")) and (qec_en is True) and tel_ok and (parity >= 0.95)
        res.update({
            "passed": passed,
            "architecture": arch,
            "qec_enabled": qec_en,
            "qec_telemetry": qec_tel,
            "counts": counts,
            "bell_parity": round(parity, 4),
            "hw_elapsed_ms": qasm_res.get("elapsed_ms"),
        })
        print(
            f"      job={res['job_id']} | parity={parity:.4f} counts={counts} | "
            f"arch={arch} qec={qec_en} rej={qec_tel.get('chromatic_faults_rejected')} -> {'PASS' if passed else 'FAIL'}",
            flush=True,
        )
    except Exception as exc:
        res["error"] = str(exc)
        print(f"      [FAIL] {exc}", flush=True)
    return res


def run_qubo_cloud_check(check_label: str, n: int, shots: int, timeout_s: float = 180.0) -> Dict[str, Any]:
    print(f"\n[{check_label}] Streaming G({n}, 0.5) Max-Cut QUBO ({shots} shots) via /v1/solve/qubo?sync=false...", flush=True)
    res: Dict[str, Any] = {"name": f"{check_label} Cloud Native N={n} QUBO", "n": n, "shots": shots, "passed": False}
    try:
        adj, Q, m_edges = generate_gnp_maxcut(n, 0.5, SEED)
        job, wall_s = submit_and_poll(
            "/v1/solve/qubo?sync=false",
            {"name": f"Stage1-MaxCut-N{n}", "matrix": Q, "n_vars": n, "shots": shots, "device_id": DEVICE_ID},
            timeout_s=timeout_s,
        )
        res["job_id"] = job.get("job_id")
        res["status"] = job.get("status")
        res["cloud_wall_s"] = wall_s
        res["raw_command"] = job.get("raw_command")

        if job.get("status") != "COMPLETED":
            res["error"] = job.get("error") or job.get("raw_result")
            print(f"      [FAIL] job={res['job_id']} status={job.get('status')} err={res['error']}", flush=True)
            return res

        r_data = job.get("result") or {}
        bits = [int(b) for b in (r_data.get("best_bitstring") or [])]
        reported_e = float(r_data.get("energy")) if r_data.get("energy") is not None else None
        solver = r_data.get("solver")
        hw_ms = r_data.get("time_ms")
        if len(bits) != n or reported_e is None:
            res["error"] = f"Invalid QUBO payload length ({len(bits)} vs {n}) or energy={reported_e}"
            print(f"      [FAIL] {res['error']}", flush=True)
            return res

        exact_e = eval_qubo_scalar(Q, bits)
        energy_diff = abs(exact_e - reported_e)
        cut = eval_maxcut_scalar(adj, bits)
        beta = atos_beta(cut, n, m_edges)
        tol = 1e-2 if n <= 64 else 1e-1
        passed = (
            len(bits) == n
            and energy_diff <= tol
            and solver == "ON_BOARD_TEENSY_DMAMEM_336"
            and beta > 0.20
        )
        res.update({
            "passed": passed,
            "solver": solver,
            "m_edges": m_edges,
            "reported_energy": round(reported_e, 4),
            "verified_scalar_energy": round(exact_e, 4),
            "energy_abs_diff": round(energy_diff, 6),
            "cut_value": cut,
            "atos_beta": round(beta, 4),
            "hw_time_ms": hw_ms,
        })
        print(
            f"      job={res['job_id']} | solver={solver} | cut={cut}/{m_edges} | "
            f"beta={beta:.4f} | E_diff={energy_diff:.6f} | hw_ms={hw_ms} | cloud={wall_s:.2f}s -> {'PASS' if passed else 'FAIL'}",
            flush=True,
        )
    except Exception as exc:
        res["error"] = str(exc)
        print(f"      [FAIL] {exc}", flush=True)
    return res


def run_check_1_4_ising() -> Dict[str, Any]:
    n, shots = 32, 20
    print(f"\n[1.4] Streaming N={n} Dense Gaussian Spin-Glass ({shots} shots) via /v1/solve/ising?sync=false...", flush=True)
    res: Dict[str, Any] = {"name": "1.4 Cloud Native N=32 Ising Spin-Glass", "n": n, "shots": shots, "passed": False}
    try:
        J, h = generate_gaussian_ising(n, SEED)
        sa_e, sa_ms = sa_ising_reference(J, h, restarts=24, sweeps=80, seed=SEED)

        job, wall_s = submit_and_poll(
            "/v1/solve/ising?sync=false",
            {"name": "Stage1-SpinGlass-N32", "J": J, "h": h, "shots": shots, "device_id": DEVICE_ID},
            timeout_s=180.0,
        )
        res["job_id"] = job.get("job_id")
        res["status"] = job.get("status")
        res["cloud_wall_s"] = wall_s
        res["raw_command"] = job.get("raw_command")

        if job.get("status") != "COMPLETED":
            res["error"] = job.get("error") or job.get("raw_result")
            print(f"      [FAIL] job={res['job_id']} status={job.get('status')} err={res['error']}", flush=True)
            return res

        r_data = job.get("result") or {}
        spins = [int(s) for s in (r_data.get("spins") or [])]
        reported_e = float(r_data.get("energy")) if r_data.get("energy") is not None else None
        solver = r_data.get("solver")
        hw_ms = r_data.get("time_ms")
        spins_valid = len(spins) == n and all(s in (-1, 1) for s in spins)
        if not spins_valid or reported_e is None:
            res["error"] = f"Invalid spins ({len(spins)}/{n}) or missing energy={reported_e}"
            print(f"      [FAIL] {res['error']}", flush=True)
            return res

        exact_e = eval_ising_scalar(J, h, spins)
        energy_diff = abs(exact_e - reported_e)
        gap_pct = ((exact_e - sa_e) / abs(sa_e) * 100.0) if abs(sa_e) > 1e-12 else 0.0
        passed = spins_valid and (energy_diff <= 1e-2) and (solver == "ON_BOARD_TEENSY_DMAMEM_336")
        res.update({
            "passed": passed,
            "solver": solver,
            "reported_energy": round(reported_e, 6),
            "verified_scalar_energy": round(exact_e, 6),
            "energy_abs_diff": round(energy_diff, 6),
            "sa_ref_energy": round(sa_e, 6),
            "sa_ref_ms": sa_ms,
            "gap_vs_sa_pct": round(gap_pct, 2),
            "magnetization": r_data.get("magnetization"),
            "hw_time_ms": hw_ms,
        })
        print(
            f"      job={res['job_id']} | solver={solver} | HW_E={exact_e:.3f} vs SA={sa_e:.3f} "
            f"(gap={gap_pct:+.2f}%) | E_diff={energy_diff:.6f} | hw_ms={hw_ms} | cloud={wall_s:.2f}s -> {'PASS' if passed else 'FAIL'}",
            flush=True,
        )
    except Exception as exc:
        res["error"] = str(exc)
        print(f"      [FAIL] {exc}", flush=True)
    return res


def main() -> int:
    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 1: SYSTEM & CLOUD BRIDGE VALIDATION", flush=True)
    print("=" * 80, flush=True)

    checks: List[Dict[str, Any]] = []
    c11 = run_check_1_1()
    checks.append(c11)
    if not (c11.get("device", {}).get("status") == "ONLINE" and c11.get("device", {}).get("optical_status") == "PASS"):
        print("\n[!] Aborting Stage 1: Target hardware is not ONLINE with optical_status=PASS.", flush=True)
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps({"timestamp_utc": datetime.now(timezone.utc).isoformat(), "checks": checks, "stage1_passed": False}, indent=2))
        return 1

    checks.append(run_check_1_2())
    checks.append(run_qubo_cloud_check("1.3", n=32, shots=20, timeout_s=180.0))
    checks.append(run_check_1_4_ising())
    checks.append(run_qubo_cloud_check("1.5", n=336, shots=15, timeout_s=180.0))

    all_passed = all(c.get("passed") for c in checks)
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "studio_url": STUDIO_URL,
        "device_id": DEVICE_ID,
        "stage1_passed": all_passed,
        "checks": checks,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(f"  STAGE 1 VERDICT: {'CERTIFIED PASS' if all_passed else 'FAIL'} ({sum(1 for c in checks if c.get('passed'))}/{len(checks)} checks passed)", flush=True)
    print(f"  Report saved: {OUT_PATH}", flush=True)
    print("=" * 80, flush=True)
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
