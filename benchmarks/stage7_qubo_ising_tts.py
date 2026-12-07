#!/usr/bin/env python3
"""Stage 7: QOBLIB MIS, QPLIB QUBO, dense Gaussian Ising spin-glass (N=16..336), and TTS99."""

from __future__ import annotations

import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import get_api_base, get_device_id, get_external_dir, get_results_dir, load_api_key, get_ssl_context
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
DEVICE_ID = get_device_id()
TESTS_DIR = Path(__file__).resolve().parent
EXT_DIR = get_external_dir()
QOBLIB_MIS_DIR = EXT_DIR / "QOBLIB" / "07-independentset"
QPLIB_DIR = EXT_DIR / "qubo-benchmark" / "instances" / "QPLIB"
RESULTS_DIR = get_results_dir()
OUT_JSON = RESULTS_DIR / "stage7_qubo_ising_tts.json"
SEED = 20261206

API_KEY = load_api_key()


def http_get_json(path: str, timeout: float = 30.0) -> Any:
    last_exc: Exception = RuntimeError("unreachable")
    for attempt in range(3):
        try:
            req = urllib.request.Request(f"{API_BASE}{path}", headers={"X-API-Key": API_KEY})
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
    raise last_exc


def http_post_json(path: str, payload: Dict[str, Any], timeout: float = 60.0) -> Any:
    last_exc: Exception = RuntimeError("unreachable")
    data = json.dumps(payload).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(
            f"{API_BASE}{path}",
            data=data,
            headers={"X-API-Key": API_KEY, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"HTTP {e.code} on {path}: {body}") from e
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
    raise last_exc


def verify_device_online() -> Dict[str, Any]:
    devs = http_get_json("/v1/devices").get("devices", [])
    target = next((d for d in devs if d.get("id") == DEVICE_ID), None)
    if not target:
        raise RuntimeError(f"Device {DEVICE_ID} not found in /v1/devices")
    if target.get("status") != "ONLINE" or target.get("optical_status") != "PASS":
        raise RuntimeError(
            f"Device {DEVICE_ID} not ready: status={target.get('status')}, optical={target.get('optical_status')}"
        )
    return target


def submit_qubo_cloud(name: str, Q: List[List[float]], shots: int, timeout_s: float = 180.0) -> Tuple[List[int], float, str, Any, str, float]:
    n = len(Q)
    t0 = time.time()
    sub = http_post_json(
        "/v1/solve/qubo?sync=false",
        {"name": name, "matrix": Q, "n_vars": n, "shots": shots, "device_id": DEVICE_ID},
        timeout=60.0,
    )
    job_id = sub["job_id"]
    while time.time() - t0 < timeout_s:
        time.sleep(0.5)
        res = http_get_json(f"/v1/jobs/{job_id}", timeout=30.0)
        st = res.get("status", "UNKNOWN")
        if st == "COMPLETED":
            wall_s = round(time.time() - t0, 3)
            rdata = res.get("result") or {}
            bits = [int(b) for b in (rdata.get("best_bitstring") or [])]
            if len(bits) != n:
                raise RuntimeError(f"Job {job_id}: expected {n} bits, got {len(bits)}")
            solver = str(rdata.get("solver") or "")
            if solver != "ON_BOARD_TEENSY_DMAMEM_336":
                raise RuntimeError(f"Job {job_id}: unexpected solver={solver}")
            return bits, float(rdata["energy"]), solver, rdata.get("time_ms"), job_id, wall_s
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


def submit_ising_cloud(name: str, J: List[List[float]], h: List[float], shots: int, timeout_s: float = 180.0) -> Tuple[List[int], float, str, Any, str, float]:
    n = len(h)
    t0 = time.time()
    sub = http_post_json(
        "/v1/solve/ising?sync=false",
        {"name": name, "J": J, "h": h, "shots": shots, "device_id": DEVICE_ID},
        timeout=60.0,
    )
    job_id = sub["job_id"]
    while time.time() - t0 < timeout_s:
        time.sleep(0.5)
        res = http_get_json(f"/v1/jobs/{job_id}", timeout=30.0)
        st = res.get("status", "UNKNOWN")
        if st == "COMPLETED":
            wall_s = round(time.time() - t0, 3)
            rdata = res.get("result") or {}
            spins = [int(s) for s in (rdata.get("spins") or [])]
            if len(spins) != n or any(s not in (-1, 1) for s in spins):
                raise RuntimeError(f"Job {job_id}: invalid spins length {len(spins)}/{n}")
            solver = str(rdata.get("solver") or "")
            if solver != "ON_BOARD_TEENSY_DMAMEM_336":
                raise RuntimeError(f"Job {job_id}: unexpected solver={solver}")
            return spins, float(rdata["energy"]), solver, rdata.get("time_ms"), job_id, wall_s
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


# SCALAR EVALUATORS & SOLVERS (IMMUNE TO BLAS OVERFLOW)
def eval_qubo_scalar(Q_upper: List[List[float]], bits: List[int]) -> float:
    n = len(bits)
    e = 0.0
    for i in range(n):
        if bits[i]:
            e += float(Q_upper[i][i])
            row_i = Q_upper[i]
            for j in range(i + 1, n):
                if bits[j]:
                    e += float(row_i[j]) + float(Q_upper[j][i])
    return e


def sa_qubo_scalar(Q_upper: List[List[float]], restarts: int = 24, sweeps: int = 80, seed: int = SEED) -> Tuple[List[int], float, float]:
    rng = random.Random(seed)
    n = len(Q_upper)
    diag = [float(Q_upper[i][i]) for i in range(n)]
    nbrs: List[List[Tuple[int, float]]] = [[] for _ in range(n)]
    max_abs = 1.0
    for i in range(n):
        max_abs = max(max_abs, abs(diag[i]))
        for j in range(i + 1, n):
            w = float(Q_upper[i][j])
            if w != 0.0:
                nbrs[i].append((j, w))
                nbrs[j].append((i, w))
                max_abs = max(max_abs, abs(w))

    t0 = time.time()
    best_e = float("inf")
    best_bits = [0] * n
    t_start = max(1.0, 0.2 * max_abs)
    t_end = max(0.01, 0.002 * max_abs)
    for _ in range(restarts):
        bits = [1 if rng.random() < 0.5 else 0 for _ in range(n)]
        cur_e = eval_qubo_scalar(Q_upper, bits)
        for sw in range(sweeps):
            temp = t_start * ((t_end / t_start) ** (sw / max(1, sweeps - 1)))
            for i in range(n):
                coeff = diag[i]
                for j, w in nbrs[i]:
                    if bits[j]:
                        coeff += w
                delta = -coeff if bits[i] else coeff
                if delta <= 0.0 or rng.random() < math.exp(-delta / temp):
                    bits[i] ^= 1
                    cur_e += delta
        if cur_e < best_e:
            best_e = cur_e
            best_bits = list(bits)
    return best_bits, best_e, round((time.time() - t0) * 1000.0, 2)


def generate_gaussian_ising(n: int, seed: int) -> Tuple[List[List[float]], List[float]]:
    rng = random.Random(seed)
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


def sa_ising_scalar(J: List[List[float]], h: List[float], restarts: int = 24, sweeps: int = 80, seed: int = SEED) -> Tuple[List[int], float, float]:
    rng = random.Random(seed + 999)
    n = len(h)
    J_sym = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            J_sym[i][j] = J[i][j]
            J_sym[j][i] = J[i][j]

    t0 = time.time()
    best_e = float("inf")
    best_spins = [1] * n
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
            best_spins = list(spins)
    return best_spins, best_e, round((time.time() - t0) * 1000.0, 2)


def solve_ising_milp_highs(J: List[List[float]], h: List[float], time_limit_s: float = 5.0) -> Tuple[Optional[float], str, float]:
    """Exact Fortet-McCormick MILP linearization of binary QUBO mapped from Ising (s_i = 2x_i - 1)."""
    n = len(h)
    # Build QUBO: Q[i,i], Q[i,j] for i<j, and const c0 so E_Ising(s) = E_QUBO(x) + c0
    diag = [-2.0 * h[i] for i in range(n)]
    edges: List[Tuple[int, int, float]] = []
    c0 = sum(h)
    for i in range(n):
        for j in range(i + 1, n):
            j_val = J[i][j]
            if abs(j_val) > 1e-12:
                diag[i] += 2.0 * j_val
                diag[j] += 2.0 * j_val
                edges.append((i, j, -4.0 * j_val))
                c0 -= j_val

    m = len(edges)
    num_vars = n + m
    c = np.zeros(num_vars, dtype=float)
    c[:n] = np.array(diag, dtype=float)
    for k, (_, _, qij) in enumerate(edges):
        c[n + k] = qij

    rows_a = []
    cols_a = []
    vals_a = []
    lb = []
    ub = []
    row_idx = 0
    for k, (i, j, qij) in enumerate(edges):
        z = n + k
        if qij >= 0:
            # z >= x_i + x_j - 1 -> x_i + x_j - z <= 1
            rows_a.extend([row_idx, row_idx, row_idx])
            cols_a.extend([i, j, z])
            vals_a.extend([1.0, 1.0, -1.0])
            lb.append(-np.inf)
            ub.append(1.0)
            row_idx += 1
        else:
            # z <= x_i and z <= x_j
            rows_a.extend([row_idx, row_idx])
            cols_a.extend([z, i])
            vals_a.extend([1.0, -1.0])
            lb.append(-np.inf)
            ub.append(0.0)
            row_idx += 1
            rows_a.extend([row_idx, row_idx])
            cols_a.extend([z, j])
            vals_a.extend([1.0, -1.0])
            lb.append(-np.inf)
            ub.append(0.0)
            row_idx += 1

    from scipy.sparse import coo_matrix
    A = coo_matrix((vals_a, (rows_a, cols_a)), shape=(row_idx, num_vars)).tocsc()
    t0 = time.time()
    res = milp(
        c=c,
        integrality=np.ones(num_vars, dtype=int),
        bounds=Bounds(0.0, 1.0),
        constraints=LinearConstraint(A, lb, ub),
        options={"time_limit": time_limit_s},
    )
    ms = round((time.time() - t0) * 1000.0, 2)
    if res.x is not None:
        e_best = float(res.fun) + c0
        status = "OPTIMAL" if res.success else "TIME_LIMIT_INCUMBENT"
        return e_best, status, ms
    return None, "NO_INCUMBENT", ms


def greedy_repair_independent_set(G: nx.Graph, bits: List[int]) -> Tuple[int, int]:
    """Count raw edge violations and repair into a valid Independent Set by dropping highest-degree violators."""
    selected = [i for i, b in enumerate(bits) if b]
    sub = G.subgraph(selected).copy()
    raw_viol = sub.number_of_edges()
    while sub.number_of_edges() > 0:
        worst = max(sub.nodes(), key=lambda v: sub.degree(v))
        sub.remove_node(worst)
    return raw_viol, sub.number_of_nodes()


def run_7_1_qoblib_and_qplib() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [7.1] INDUSTRY HARD BENCHMARKS: ZIB-AOPT/QOBLIB (MIS) & QPLIB (N = 35..276)", flush=True)
    print("-" * 80, flush=True)

    mis_names = ["football", "chesapeake", "MANN-a9", "hamming6-2", "C125-9", "gen200_p0-9_44"]
    mis_rows = []
    for name in mis_names:
        gph_path = QOBLIB_MIS_DIR / "instances" / f"{name}.gph"
        sol_path = QOBLIB_MIS_DIR / "solutions" / f"{name}.opt.sol"
        opt_nodes = [l.strip() for l in sol_path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
        opt_size = len(opt_nodes)

        G = nx.Graph()
        for line in gph_path.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if not parts:
                continue
            if parts[0] == "p":
                n = int(parts[2])
                G.add_nodes_from(range(n))
            elif parts[0] == "e":
                u, v = int(parts[1]) - 1, int(parts[2]) - 1
                if u != v:
                    G.add_edge(u, v)

        n = G.number_of_nodes()
        Q = [[0.0] * n for _ in range(n)]
        for i in range(n):
            Q[i][i] = -1.0
        for u, v in G.edges():
            a, b = (u, v) if u < v else (v, u)
            Q[a][b] += 2.0

        sa_bits, _, _ = sa_qubo_scalar(Q, restarts=16, sweeps=60, seed=SEED + n)
        _, sa_mis = greedy_repair_independent_set(G, sa_bits)

        bits, rep_e, solver, hw_ms, jid, wall_s = submit_qubo_cloud(f"Stage7-QOBLIB-MIS-{name}", Q, shots=20, timeout_s=180.0)
        raw_viol, hw_mis = greedy_repair_independent_set(G, bits)
        ratio = hw_mis / opt_size
        mis_rows.append({
            "instance": name,
            "n": n,
            "edges": G.number_of_edges(),
            "published_optimum": opt_size,
            "hw_mis_size": hw_mis,
            "raw_edge_violations": raw_viol,
            "sa_mis_size": sa_mis,
            "optimality_pct": round(100.0 * ratio, 2),
            "job_id": jid,
            "hw_ms": hw_ms,
            "cloud_wall_s": wall_s,
        })
        print(
            f"  [QOBLIB MIS {name:<16s} N={n:3d}] HW={hw_mis:2d} (viol={raw_viol:2d}) vs Opt={opt_size:2d} "
            f"({100*ratio:5.1f}% opt, SA={sa_mis:2d}) | hw={hw_ms}ms | {wall_s:.2f}s",
            flush=True,
        )

    qplib_names = ["QPLIB_5881.npz", "QPLIB_5882.npz", "QPLIB_5875.npz", "QPLIB_5909.npz", "QPLIB_3565.npz"]
    qplib_rows = []
    for fname in qplib_names:
        z = np.load(QPLIB_DIR / fname)
        ii, jj, vv = z["i"], z["j"], z["Jij"]
        n = int(max(ii.max(), jj.max())) + 1
        Q = [[0.0] * n for _ in range(n)]
        for a, b, val in zip(ii, jj, vv):
            ia, ib, fval = int(a), int(b), float(val)
            if ia == ib:
                Q[ia][ia] += fval
            elif ia < ib:
                Q[ia][ib] += fval
            else:
                Q[ib][ia] += fval

        _, sa_e, sa_ms = sa_qubo_scalar(Q, restarts=16, sweeps=60, seed=SEED + n + 7)
        bits, rep_e, solver, hw_ms, jid, wall_s = submit_qubo_cloud(f"Stage7-{fname[:-4]}", Q, shots=15, timeout_s=180.0)
        exact_e = eval_qubo_scalar(Q, bits)
        # Relative gap wrt |sa_e| (both negative minimization energies)
        gap_pct = ((exact_e - sa_e) / max(1e-9, abs(sa_e))) * 100.0
        qplib_rows.append({
            "instance": fname[:-4],
            "n": n,
            "nnz": int(len(vv)),
            "hw_energy": round(exact_e, 3),
            "sa_energy": round(sa_e, 3),
            "gap_vs_sa_pct": round(gap_pct, 2),
            "job_id": jid,
            "hw_ms": hw_ms,
            "cloud_wall_s": wall_s,
            "sa_ms": sa_ms,
        })
        print(
            f"  [{fname[:-4]:<12s} N={n:3d}] HW_E={exact_e:11.2f} vs SA={sa_e:11.2f} "
            f"(gap={gap_pct:+5.2f}%) | hw={hw_ms}ms | {wall_s:.2f}s",
            flush=True,
        )

    return {"qoblib_mis": mis_rows, "qplib_instances": qplib_rows}


def run_7_2_cloud_ising_scaling() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [7.2] CLOUD NATIVE DENSE GAUSSIAN ISING SPIN-GLASS (N = 16..336) VS HiGHS & SA", flush=True)
    print("-" * 80, flush=True)

    widths = [16, 32, 64, 128, 256, 336]
    rows = []
    for n in widths:
        J, h = generate_gaussian_ising(n, seed=SEED + 2000 + n)
        _, sa_e, sa_ms = sa_ising_scalar(J, h, restarts=16 if n <= 128 else 12, sweeps=80 if n <= 128 else 50, seed=SEED + n)
        if n <= 64:
            highs_e, highs_st, highs_ms = solve_ising_milp_highs(J, h, time_limit_s=5.0)
        else:
            highs_e, highs_st, highs_ms = None, "SKIPPED_INTRACTABLE_DENSE_MILP", 0.0

        spins, rep_e, solver, hw_ms, jid, wall_s = submit_ising_cloud(
            f"Stage7-Ising-N{n}", J, h, shots=15, timeout_s=180.0
        )
        exact_e = eval_ising_scalar(J, h, spins)
        e_diff = abs(exact_e - rep_e)
        assert e_diff <= 1e-1, f"Ising mismatch N={n}: {exact_e} vs {rep_e}"
        gap_pct = ((exact_e - sa_e) / max(1e-9, abs(sa_e))) * 100.0
        rows.append({
            "n": n,
            "job_id": jid,
            "hw_energy": round(exact_e, 3),
            "sa_energy": round(sa_e, 3),
            "gap_vs_sa_pct": round(gap_pct, 2),
            "energy_abs_diff": round(e_diff, 6),
            "highs_energy": round(highs_e, 3) if highs_e is not None else None,
            "highs_status": highs_st,
            "highs_ms": highs_ms,
            "hw_ms": hw_ms,
            "cloud_wall_s": wall_s,
            "sa_ms": sa_ms,
        })
        hi_str = f"HiGHS={highs_e:.2f} ({highs_st}, {highs_ms:.0f}ms)" if highs_e is not None else highs_st
        print(
            f"  [Ising N={n:3d}] HW_E={exact_e:9.2f} ({hw_ms}ms/{wall_s:.2f}s) | SA={sa_e:9.2f} "
            f"(gap={gap_pct:+5.2f}%) | {hi_str}",
            flush=True,
        )
    return {"widths": rows}


def run_7_3_tts99() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [7.3] TIME-TO-SOLUTION (TTS_99) MEASUREMENT (N = 64 & N = 128, 5 TRIALS EACH)", flush=True)
    print("-" * 80, flush=True)

    rows = []
    for n in [64, 128]:
        J, h = generate_gaussian_ising(n, seed=SEED + 5000 + n)
        _, sa_e, _ = sa_ising_scalar(J, h, restarts=24, sweeps=80, seed=SEED + 5000 + n)
        target_99 = 0.99 * sa_e  # Since sa_e < 0, E <= 0.99 * sa_e means within 1% of optimum
        trial_energies = []
        trial_hw_s = []
        trial_cloud_s = []
        hits = 0

        for t_idx in range(5):
            spins, rep_e, solver, hw_ms, jid, wall_s = submit_ising_cloud(
                f"Stage7-TTS-N{n}-T{t_idx+1}", J, h, shots=15, timeout_s=180.0
            )
            e_hw = eval_ising_scalar(J, h, spins)
            trial_energies.append(round(e_hw, 3))
            if hw_ms is not None:
                trial_hw_s.append(float(hw_ms) / 1000.0)
            trial_cloud_s.append(wall_s)
            if e_hw <= target_99:
                hits += 1

        p_s = hits / 5.0
        mean_hw_s = float(np.mean(trial_hw_s)) if trial_hw_s else float(np.mean(trial_cloud_s))
        mean_cloud_s = float(np.mean(trial_cloud_s))
        if p_s >= 1.0 - 1e-9:
            tts99_hw_s = mean_hw_s
            tts99_cloud_s = mean_cloud_s
        elif p_s > 0.0:
            mult = math.log(0.01) / math.log(1.0 - p_s)
            tts99_hw_s = mean_hw_s * mult
            tts99_cloud_s = mean_cloud_s * mult
        else:
            tts99_hw_s = None
            tts99_cloud_s = None

        rows.append({
            "n": n,
            "sa_ref_energy": round(sa_e, 3),
            "target_99pct_energy": round(target_99, 3),
            "trials": 5,
            "success_count_99pct": hits,
            "p_success": p_s,
            "best_hw_energy": min(trial_energies),
            "mean_hw_s": round(mean_hw_s, 3),
            "tts99_hw_s": round(tts99_hw_s, 3) if tts99_hw_s is not None else None,
            "tts99_cloud_s": round(tts99_cloud_s, 3) if tts99_cloud_s is not None else None,
            "trial_energies": trial_energies,
        })
        print(
            f"  [TTS99 N={n:3d}] p_s={p_s:.2f} ({hits}/5 <= {target_99:.2f}) | best={min(trial_energies):.2f} vs SA={sa_e:.2f} | "
            f"TTS99_HW={f'{tts99_hw_s:.2f}s' if tts99_hw_s else '>5 trials'}",
            flush=True,
        )
    return {"instances": rows}


def main() -> int:
    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 7: QOBLIB, QPLIB, ISING (N=16..336) & TTS99", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({DEVICE_ID}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    s71 = run_7_1_qoblib_and_qplib()
    s72 = run_7_2_cloud_ising_scaling()
    s73 = run_7_3_tts99()
    runtime_s = round(time.time() - t0, 2)

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": DEVICE_ID,
        "total_runtime_s": runtime_s,
        "sub_7_1_industry_qubo": s71,
        "sub_7_2_cloud_ising_scaling": s72,
        "sub_7_3_tts99": s73,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(f"  STAGE 7 COMPLETE ({runtime_s:.1f}s) | Saved: {OUT_JSON}", flush=True)
    print("=" * 80, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
