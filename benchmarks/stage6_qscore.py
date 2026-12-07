#!/usr/bin/env python3
"""Stage 6: TNO-Quantum Q-Score Max-Cut (N=16..336) and Max-Clique (N=16..64) sweeps."""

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
from typing import Any, Dict, List, Tuple

import networkx as nx
import numpy as np


REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import get_api_base, get_device_id, get_external_dir, get_results_dir, load_api_key, get_ssl_context
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
DEVICE_ID = get_device_id()
TESTS_DIR = Path(__file__).resolve().parent
EXT_QSCORE_DIR = get_external_dir() / "qscore"
RESULTS_DIR = get_results_dir()
OUT_JSON = RESULTS_DIR / "stage6_qscore.json"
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
            reported_e = float(rdata["energy"])
            hw_ms = rdata.get("time_ms")
            return bits, reported_e, solver, hw_ms, job_id, wall_s
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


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


def eval_maxcut_scalar(edges: List[Tuple[int, int]], bits: List[int]) -> int:
    return sum(1 for u, v in edges if bits[u] != bits[v])


def sa_qubo_scalar(Q_upper: List[List[float]], restarts: int = 16, sweeps: int = 60, seed: int = SEED) -> Tuple[List[int], float, float]:
    """Pure-Python scalar SA reference for arbitrary upper-triangular QUBO."""
    rng = random.Random(seed)
    n = len(Q_upper)
    diag = [float(Q_upper[i][i]) for i in range(n)]
    nbrs: List[List[Tuple[int, float]]] = [[] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            w = float(Q_upper[i][j])
            if w != 0.0:
                nbrs[i].append((j, w))
                nbrs[j].append((i, w))

    t0 = time.time()
    best_e = float("inf")
    best_bits = [0] * n
    for _ in range(restarts):
        bits = [1 if rng.random() < 0.5 else 0 for _ in range(n)]
        cur_e = eval_qubo_scalar(Q_upper, bits)
        for sw in range(sweeps):
            temp = max(0.05, 5.0 * (0.05 / 5.0) ** (sw / max(1, sweeps - 1)))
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


def tno_beta_maxcut_asymptotic(n: int, cut: float) -> float:
    rand_score = (n ** 2) / 8.0
    return (cut - rand_score) / (0.178 * (n ** 1.5))


def greedy_prune_to_valid_clique(G: nx.Graph, bits: List[int]) -> Tuple[List[int], int]:
    """Repair a candidate subset by dropping lowest-degree vertices until a valid clique remains (0 violations)."""
    nodes = [i for i, b in enumerate(bits) if b]
    sub = G.subgraph(nodes).copy()
    while sub.number_of_nodes() > 0:
        m = sub.number_of_nodes()
        if sub.number_of_edges() == (m * (m - 1)) // 2:
            break
        # Drop vertex with smallest degree inside induced subgraph
        worst = min(sub.nodes(), key=lambda v: sub.degree(v))
        sub.remove_node(worst)
    valid_nodes = list(sub.nodes())
    return valid_nodes, len(valid_nodes)


def run_6_1_maxcut_qscore() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [6.1] TNO-Quantum / ATOS Q-SCORE MAX-CUT SWEEP (N = 16..336, 3 GRAPHS/WIDTH)", flush=True)
    print("-" * 80, flush=True)

    widths = [16, 32, 64, 128, 256, 336]
    shots = 15
    width_summaries = []
    certified_qscore = 0

    for n in widths:
        inst_rows = []
        betas = []
        hw_times = []
        cloud_times = []

        for g_idx in range(3):
            g_seed = SEED + n * 10 + g_idx
            G = nx.erdos_renyi_graph(n, 0.5, seed=g_seed)
            edges = list(G.edges())
            Q = [[0.0] * n for _ in range(n)]
            for u, v in edges:
                a, b = (u, v) if u < v else (v, u)
                Q[a][a] -= 1.0
                Q[b][b] -= 1.0
                Q[a][b] += 2.0

            sa_bits, sa_e, sa_ms = sa_qubo_scalar(Q, restarts=10 if n >= 256 else 16, sweeps=40 if n >= 256 else 60, seed=g_seed)
            sa_cut = eval_maxcut_scalar(edges, sa_bits)

            bits, rep_e, solver, hw_ms, jid, wall_s = submit_qubo_cloud(
                f"Stage6-QScore-N{n}-{g_idx+1}", Q, shots=shots, timeout_s=180.0
            )
            exact_e = eval_qubo_scalar(Q, bits)
            e_diff = abs(exact_e - rep_e)
            assert e_diff <= 1e-1, f"Energy mismatch on N={n}: {exact_e} vs {rep_e}"

            cut_hw = eval_maxcut_scalar(edges, bits)
            beta_asym = tno_beta_maxcut_asymptotic(n, cut_hw)
            beta_rand_edges = (cut_hw - 0.5 * len(edges)) / (0.178 * (n ** 1.5))

            betas.append(beta_asym)
            if hw_ms is not None:
                hw_times.append(float(hw_ms))
            cloud_times.append(wall_s)

            inst_rows.append({
                "instance": g_idx + 1,
                "seed": g_seed,
                "edges": len(edges),
                "job_id": jid,
                "cut_hw": cut_hw,
                "cut_sa": sa_cut,
                "beta_tno_asymptotic": round(beta_asym, 4),
                "beta_edge_rand": round(beta_rand_edges, 4),
                "energy_abs_diff": round(e_diff, 6),
                "hw_ms": hw_ms,
                "cloud_wall_s": wall_s,
                "sa_ms": sa_ms,
            })
            print(
                f"  [MaxCut N={n:3d} #{g_idx+1}] cut_hw={cut_hw:5d} vs SA={sa_cut:5d} | "
                f"beta={beta_asym:.4f} | hw={hw_ms}ms cloud={wall_s:.2f}s",
                flush=True,
            )

        mean_beta = float(np.mean(betas))
        passed = mean_beta > 0.20
        if passed:
            certified_qscore = n
        width_summaries.append({
            "n": n,
            "mean_beta_tno": round(mean_beta, 4),
            "passed_threshold_0_20": passed,
            "mean_hw_ms": round(float(np.mean(hw_times)), 1) if hw_times else None,
            "mean_cloud_s": round(float(np.mean(cloud_times)), 2),
            "instances": inst_rows,
        })
        print(
            f"  --> [N={n:3d} Summary] Mean TNO beta={mean_beta:.4f} | "
            f"Mean HW={np.mean(hw_times):.1f}ms | PASS (>0.20): {passed}",
            flush=True,
        )

    return {"widths": widths, "shots": shots, "certified_qscore": certified_qscore, "width_summaries": width_summaries}


def run_6_2_maxclique_qscore() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [6.2] TNO-Quantum MAX-CLIQUE Q-SCORE SWEEP (N = 16, 32, 64; 2 GRAPHS/WIDTH)", flush=True)
    print("-" * 80, flush=True)

    widths = [16, 32, 64]
    shots = 20
    rows = []
    for n in widths:
        betas_clique = []
        raw_clq_sizes = []
        for g_idx in range(2):
            g_seed = SEED + 500 + n * 10 + g_idx
            G = nx.erdos_renyi_graph(n, 0.5, seed=g_seed)
            G_c = nx.complement(G)
            Q = [[0.0] * n for _ in range(n)]
            for i in range(n):
                Q[i][i] = -1.0
            for u, v in G_c.edges():
                a, b = (u, v) if u < v else (v, u)
                Q[a][b] += 2.0

            bits, rep_e, solver, hw_ms, jid, wall_s = submit_qubo_cloud(
                f"Stage6-MaxClique-N{n}-{g_idx+1}", Q, shots=shots, timeout_s=180.0
            )
            chosen_raw = [i for i, b in enumerate(bits) if b]
            m_raw = len(chosen_raw)
            non_edges_raw = (m_raw * (m_raw - 1)) // 2 - G.subgraph(chosen_raw).number_of_edges()
            valid_nodes, clq_size = greedy_prune_to_valid_clique(G, bits)

            # TNO asymptotic benchmark for Max-Clique (or exact nx.max_weight_clique for N<=32)
            sa_bits, _, _ = sa_qubo_scalar(Q, restarts=16, sweeps=60, seed=g_seed)
            _, sa_clq_size = greedy_prune_to_valid_clique(G, sa_bits)

            if n <= 32:
                exact_clq = nx.max_weight_clique(G, weight=None)[1]
                rand_score = 1.6416325
                beta_c = (clq_size - rand_score) / max(1e-6, exact_clq - rand_score)
            else:
                exact_clq = None
                rand_score = 1.6416325
                asym = 2 * math.log2(n) - 2 * math.log2(math.log2(n)) + 2 * math.log2(math.e / 2.0) + 1.0
                beta_c = (clq_size - rand_score) / max(1e-6, asym - rand_score)

            betas_clique.append(beta_c)
            raw_clq_sizes.append(clq_size)
            rows.append({
                "n": n,
                "instance": g_idx + 1,
                "job_id": jid,
                "raw_selected": m_raw,
                "raw_non_edge_violations": non_edges_raw,
                "valid_clique_size_hw": clq_size,
                "valid_clique_size_sa": sa_clq_size,
                "exact_clique_size": exact_clq,
                "beta_clique": round(beta_c, 4),
                "hw_ms": hw_ms,
                "cloud_wall_s": wall_s,
            })
            print(
                f"  [MaxClique N={n:2d} #{g_idx+1}] raw_viol={non_edges_raw} -> clique_HW={clq_size} "
                f"(SA={sa_clq_size}, exact={exact_clq}) | beta={beta_c:.4f} | {wall_s:.2f}s",
                flush=True,
            )

    return {"widths": widths, "shots": shots, "instances": rows}


def main() -> int:
    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 6: OFFICIAL TNO Q-SCORE CLOUD VALIDATION", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({DEVICE_ID}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    s61 = run_6_1_maxcut_qscore()
    s62 = run_6_2_maxclique_qscore()
    runtime_s = round(time.time() - t0, 2)

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": DEVICE_ID,
        "tno_qscore_repo_present": EXT_QSCORE_DIR.exists(),
        "total_runtime_s": runtime_s,
        "sub_6_1_maxcut_qscore": s61,
        "sub_6_2_maxclique_qscore": s62,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(
        f"  STAGE 6 COMPLETE ({runtime_s:.1f}s) | CERTIFIED CLOUD Q-SCORE = {s61['certified_qscore']} | "
        f"Saved: {OUT_JSON}",
        flush=True,
    )
    print("=" * 80, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
