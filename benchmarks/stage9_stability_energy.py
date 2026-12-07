#!/usr/bin/env python3
"""Stage 9: 30-job longitudinal stability, drift tracking, and P3329 energy-to-solution bounds."""

import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import get_api_base, get_device_id, get_results_dir, load_api_key, get_ssl_context, attach_device_id, select_online_device
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
DEVICE_ID = get_device_id()
OUT_PATH = str(get_results_dir() / "stage9_stability_energy.json")

BORN_QASM = (
    "OPENQASM 2.0;\n"
    'include "qelib1.inc";\n'
    "qreg q[1];\n"
    "creg c[1];\n"
    "h q[0];\n"
    "measure q[0] -> c[0];\n"
)

BELL_QASM = (
    "OPENQASM 2.0;\n"
    'include "qelib1.inc";\n'
    "qreg q[2];\n"
    "creg c[2];\n"
    "h q[0];\n"
    "cx q[0], q[1];\n"
    "measure q -> c;\n"
)


def http_json(method: str, path: str, api_key: str, payload: Dict[str, Any] = None, timeout: int = 120) -> Dict[str, Any]:
    url = f"{API_BASE}{path}"
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "X-API-Key": api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Ojanvu-Validation/1.0",
    }
    last_err = None
    for attempt in range(1, 4):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            last_err = RuntimeError(f"HTTP {e.code} on {method} {path}: {body}")
            if e.code < 500 and e.code != 429:
                raise last_err
        except Exception as e:
            last_err = e
        if attempt < 3:
            time.sleep(2.0 * attempt)
    raise RuntimeError(f"Request failed after 3 attempts ({method} {path}): {last_err}")


def poll_job(api_key: str, job_id: str, timeout_s: float = 180.0) -> Dict[str, Any]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        job = http_json("GET", f"/v1/jobs/{job_id}", api_key, timeout=60)
        st = str(job.get("status", "")).upper()
        if st in ("COMPLETED", "DONE", "SUCCEEDED"):
            return job
        if st in ("FAILED", "ERROR", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} failed with status={st}: {job}")
        time.sleep(1.0)
    raise TimeoutError(f"Timed out polling job {job_id}")


def run_qasm_async(api_key: str, name: str, circuit: str, shots: int) -> Tuple[Dict[str, Any], float]:
    t0 = time.perf_counter()
    sub = http_json(
        "POST",
        "/v1/jobs?sync=false",
        api_key,
        attach_device_id({"name": name, "circuit": circuit, "shots": shots}, DEVICE_ID),
        timeout=60,
    )
    job_id = sub.get("job_id")
    if sub.get("status", "").upper() in ("COMPLETED", "DONE", "SUCCEEDED") and (sub.get("counts") or sub.get("raw_result")):
        job = sub
    else:
        job = poll_job(api_key, job_id, timeout_s=180.0)
    wall = time.perf_counter() - t0
    return job, wall


def build_maxcut_er_336(seed: int = 10336, p: float = 0.5) -> Tuple[List[List[float]], List[Tuple[int, int]]]:
    n = 336
    rng = random.Random(seed)
    mat = [[0.0] * n for _ in range(n)]
    edges: List[Tuple[int, int]] = []
    for i in range(n):
        for j in range(i + 1, n):
            if rng.random() < p:
                mat[i][i] -= 1.0
                mat[j][j] -= 1.0
                mat[i][j] += 1.0
                mat[j][i] += 1.0
                edges.append((i, j))
    return mat, edges


def eval_qubo_scalar(mat: List[List[float]], bits: List[int]) -> float:
    n = len(bits)
    total = 0.0
    for i in range(n):
        bi = bits[i]
        if bi:
            row = mat[i]
            s = 0.0
            for j in range(n):
                if bits[j]:
                    s += row[j]
            total += s
    return total


def extract_qasm_result(job: Dict[str, Any]) -> Dict[str, Any]:
    raw = job.get("raw_result")
    if isinstance(raw, dict):
        return raw.get("qasm_result") or raw
    if isinstance(raw, str):
        for line in reversed(raw.splitlines()):
            s = line.strip()
            if s.startswith("{") and '"qasm_result"' in s:
                try:
                    return json.loads(s).get("qasm_result", {})
                except Exception:
                    pass
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                return obj.get("qasm_result") or obj
        except Exception:
            pass
    return {}


def parse_dict(val: Any) -> Dict[str, Any]:
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            obj = json.loads(val)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {}


def main() -> int:
    t_suite = time.perf_counter()
    api_key = load_api_key()
    print("=" * 80)
    print("  STAGE 9: LONGITUDINAL STABILITY, DRIFT & IEEE P3329 ENERGY-TO-SOLUTION")
    print("=" * 80)

    n = 336
    qubo_mat, edges = build_maxcut_er_336(seed=10336, p=0.5)
    print(f"Fixed Max-Cut ER graph (seed=10336, p=0.5): N={n}, |E|={len(edges)}")

    cycles = []
    jobs_total = 30
    jobs_ok = 0

    for c in range(1, 11):
        print(f"\n--- Cycle {c}/10 ---")

        # 1. Born-90 (40 shots)
        j_born, w_born = run_qasm_async(api_key, f"Stage9_C{c:02d}_Born90", BORN_QASM, 40)
        jobs_ok += 1
        qr_b = extract_qasm_result(j_born)
        cnt_b = parse_dict(j_born.get("counts")) or parse_dict(qr_b.get("counts")) or parse_dict(parse_dict(j_born.get("result")).get("counts"))
        tot_b = max(1, sum(int(v) for v in cnt_b.values()))
        p1_born = int(cnt_b.get("1", 0)) / float(tot_b)
        qec_b = qr_b.get("qec_telemetry") or {}
        faults_b = int(qec_b.get("chromatic_faults_rejected", qec_b.get("faults_rejected", 0)) or 0)
        hw_ms_b = float(qr_b.get("elapsed_ms") or (j_born.get("execution_time") or 0.0) * 1000.0 or w_born * 1000.0)
        print(
            f"  [Born-90] P(1)={p1_born:.4f} (n={tot_b}) | faults={faults_b} | "
            f"hw={hw_ms_b:.1f}ms | cloud={w_born:.2f}s | job={j_born.get('job_id')}"
        )
        time.sleep(2.0)

        # 2. Bell-2Q (30 shots)
        j_bell, w_bell = run_qasm_async(api_key, f"Stage9_C{c:02d}_Bell2Q", BELL_QASM, 30)
        jobs_ok += 1
        qr_bell = extract_qasm_result(j_bell)
        cnt_bell = parse_dict(j_bell.get("counts")) or parse_dict(qr_bell.get("counts")) or parse_dict(parse_dict(j_bell.get("result")).get("counts"))
        tot_bell = max(1, sum(int(v) for v in cnt_bell.values()))
        parity_bell = (int(cnt_bell.get("00", 0)) + int(cnt_bell.get("11", 0))) / float(tot_bell)
        qec_bell = qr_bell.get("qec_telemetry") or {}
        faults_bell = int(qec_bell.get("chromatic_faults_rejected", qec_bell.get("faults_rejected", 0)) or 0)
        hw_ms_bell = float(qr_bell.get("elapsed_ms") or (j_bell.get("execution_time") or 0.0) * 1000.0 or w_bell * 1000.0)
        print(
            f"  [Bell-2Q] parity={parity_bell:.4f} (n={tot_bell}) | faults={faults_bell} | "
            f"hw={hw_ms_bell:.1f}ms | cloud={w_bell:.2f}s | job={j_bell.get('job_id')}"
        )
        time.sleep(2.0)

        # 3. Fixed N=336 Max-Cut (15 shots)
        t_q0 = time.perf_counter()
        sub_q = http_json(
            "POST",
            "/v1/solve/qubo?sync=false",
            api_key,
            attach_device_id({"name": f"Stage9_C{c:02d}_MaxCut336", "matrix": qubo_mat, "n_vars": n, "shots": 15}, DEVICE_ID),
            timeout=60,
        )
        j_qubo = poll_job(api_key, sub_q["job_id"], timeout_s=180.0)
        w_qubo = time.perf_counter() - t_q0
        jobs_ok += 1

        res_q = parse_dict(j_qubo.get("result"))
        if not res_q:
            raw_q = parse_dict(j_qubo.get("raw_result"))
            res_q = raw_q.get("qubo_result") or raw_q
        bits_raw = res_q.get("best_bitstring")
        if isinstance(bits_raw, str):
            bits = [int(ch) for ch in bits_raw.strip()]
        else:
            bits = [int(x) for x in bits_raw]
        e_rep = float(res_q.get("energy"))
        e_ver = eval_qubo_scalar(qubo_mat, bits)
        e_diff = abs(e_rep - e_ver)
        cut = sum(1 for u, v in edges if bits[u] != bits[v])
        hw_ms_q = float(res_q.get("time_ms") or ((j_qubo.get("execution_time") or 0.0) * 1000.0) or w_qubo * 1000.0)

        print(
            f"  [MaxCut-336] cut={cut}/{len(edges)} | E_diff={e_diff:.1f} | "
            f"hw={hw_ms_q:.1f}ms | cloud={w_qubo:.2f}s | job={j_qubo.get('job_id')}"
        )

        cycles.append({
            "cycle": c,
            "born90": {
                "job_id": j_born.get("job_id"),
                "p1": round(p1_born, 4),
                "shots": tot_b,
                "faults_rejected": faults_b,
                "hw_ms": round(hw_ms_b, 2),
                "cloud_s": round(w_born, 3),
            },
            "bell2q": {
                "job_id": j_bell.get("job_id"),
                "parity": round(parity_bell, 4),
                "shots": tot_bell,
                "faults_rejected": faults_bell,
                "hw_ms": round(hw_ms_bell, 2),
                "cloud_s": round(w_bell, 3),
            },
            "maxcut_336": {
                "job_id": j_qubo.get("job_id"),
                "cut": cut,
                "edges": len(edges),
                "cut_ratio": round(cut / float(len(edges)), 5),
                "energy_reported": e_rep,
                "energy_verified": e_ver,
                "energy_abs_diff": round(e_diff, 4),
                "hw_ms": round(hw_ms_q, 2),
                "cloud_s": round(w_qubo, 3),
            },
        })
        if c < 10:
            time.sleep(2.0)

    # Aggregate statistics
    born_p1s = np.array([row["born90"]["p1"] for row in cycles], dtype=float)
    bell_parities = np.array([row["bell2q"]["parity"] for row in cycles], dtype=float)
    cuts = np.array([row["maxcut_336"]["cut"] for row in cycles], dtype=float)
    qubo_hw_ms = np.array([row["maxcut_336"]["hw_ms"] for row in cycles], dtype=float)
    qubo_cloud_s = np.array([row["maxcut_336"]["cloud_s"] for row in cycles], dtype=float)

    x_cyc = np.arange(1, 11, dtype=float)
    born_drift_slope = float(np.polyfit(x_cyc, born_p1s, 1)[0])
    bell_drift_slope = float(np.polyfit(x_cyc, bell_parities, 1)[0])

    mean_hw_s_336 = float(np.mean(qubo_hw_ms) / 1000.0)
    mean_cloud_s_336 = float(np.mean(qubo_cloud_s))
    cut_mean = float(np.mean(cuts))
    cut_std = float(np.std(cuts))
    cut_cv_pct = float((cut_std / cut_mean) * 100.0) if cut_mean else 0.0
    hw_ms_std = float(np.std(qubo_hw_ms))
    hw_ms_cv_pct = float((hw_ms_std / float(np.mean(qubo_hw_ms))) * 100.0)

    # IEEE P3329 Energy-to-Solution bounds (Mean Well LRS-50-5 50W max rated PSU + 15-25W nominal QPU draw)
    psu_max_w = 50.0
    nominal_low_w = 15.0
    nominal_high_w = 25.0
    upper_bound_j = psu_max_w * mean_hw_s_336
    nominal_low_j = nominal_low_w * mean_hw_s_336
    nominal_high_j = nominal_high_w * mean_hw_s_336
    upper_bound_wh_per_1k = (upper_bound_j * 1000.0) / 3600.0
    solves_per_hour_hw = 3600.0 / mean_hw_s_336
    solves_per_hour_cloud = 3600.0 / mean_cloud_s_336

    total_wall_s = time.perf_counter() - t_suite

    summary = {
        "jobs_attempted": jobs_total,
        "jobs_succeeded": jobs_ok,
        "cloud_success_rate_pct": round(100.0 * jobs_ok / jobs_total, 2),
        "born90_p1_mean": round(float(np.mean(born_p1s)), 4),
        "born90_p1_std": round(float(np.std(born_p1s)), 4),
        "born90_drift_slope_per_cycle": round(born_drift_slope, 6),
        "bell_parity_mean": round(float(np.mean(bell_parities)), 4),
        "bell_parity_min": round(float(np.min(bell_parities)), 4),
        "bell_parity_std": round(float(np.std(bell_parities)), 4),
        "bell_drift_slope_per_cycle": round(bell_drift_slope, 6),
        "maxcut336_edges": len(edges),
        "maxcut336_cut_mean": round(cut_mean, 2),
        "maxcut336_cut_min": int(np.min(cuts)),
        "maxcut336_cut_max": int(np.max(cuts)),
        "maxcut336_cut_std": round(cut_std, 2),
        "maxcut336_cut_cv_pct": round(cut_cv_pct, 4),
        "maxcut336_max_energy_diff": round(float(np.max([r["maxcut_336"]["energy_abs_diff"] for r in cycles])), 4),
        "maxcut336_hw_ms_mean": round(float(np.mean(qubo_hw_ms)), 2),
        "maxcut336_hw_ms_std": round(hw_ms_std, 2),
        "maxcut336_hw_ms_cv_pct": round(hw_ms_cv_pct, 4),
        "maxcut336_cloud_s_mean": round(mean_cloud_s_336, 3),
        "throughput_hw_solves_per_hr": round(solves_per_hour_hw, 1),
        "throughput_cloud_solves_per_hr": round(solves_per_hour_cloud, 1),
        "ieee_p3329_energy": {
            "psu_name": "Mean Well LRS-50-5 (5V/10A, 50W nameplate max)",
            "measurement_method": "Analytical envelope from measured HW solve duration x PSU nameplate ceiling (exact wall Watts requires inline AC meter)",
            "mean_hw_solve_s_336": round(mean_hw_s_336, 4),
            "upper_bound_j_per_solve_at_50w": round(upper_bound_j, 2),
            "nominal_j_per_solve_15_to_25w": [round(nominal_low_j, 2), round(nominal_high_j, 2)],
            "upper_bound_wh_per_1000_solves": round(upper_bound_wh_per_1k, 2),
        },
    }

    print("\n--- Stage 9 Summary ---")
    print(f"  Jobs OK: {jobs_ok}/{jobs_total} ({summary['cloud_success_rate_pct']}%)")
    print(
        f"  Born-90 P(1): mean={summary['born90_p1_mean']:.4f} +- {summary['born90_p1_std']:.4f} | "
        f"slope={summary['born90_drift_slope_per_cycle']:+.6f}/cycle"
    )
    print(
        f"  Bell-2Q parity: mean={summary['bell_parity_mean']:.4f} (min={summary['bell_parity_min']:.4f}) | "
        f"slope={summary['bell_drift_slope_per_cycle']:+.6f}/cycle"
    )
    print(
        f"  MaxCut-336: cut={summary['maxcut336_cut_mean']:.1f}/{len(edges)} "
        f"(min={summary['maxcut336_cut_min']}, max={summary['maxcut336_cut_max']}, CV={summary['maxcut336_cut_cv_pct']:.2f}%) | "
        f"hw={summary['maxcut336_hw_ms_mean']:.1f}ms (CV={summary['maxcut336_hw_ms_cv_pct']:.2f}%)"
    )
    print(
        f"  IEEE P3329 Energy Bound (N=336): <= {upper_bound_j:.2f} J/solve (@ 50W max PSU), "
        f"{nominal_low_j:.2f}-{nominal_high_j:.2f} J/solve (@ 15-25W nominal) | "
        f"Throughput: {solves_per_hour_hw:.1f} HW/hr ({solves_per_hour_cloud:.1f} Cloud/hr)"
    )

    report = {
        "stage": 9,
        "name": "Longitudinal Stability, Drift & IEEE P3329 Energy-to-Solution",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device_id": DEVICE_ID or "auto",
        "api_base": API_BASE,
        "total_wall_s": round(total_wall_s, 2),
        "summary": summary,
        "cycles": cycles,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"\nSaved Stage 9 JSON -> {OUT_PATH} ({total_wall_s:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
