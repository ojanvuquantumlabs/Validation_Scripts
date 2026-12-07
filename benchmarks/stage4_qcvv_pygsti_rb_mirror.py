#!/usr/bin/env python3
"""Stage 4: pyGSTi (CPTP), 1Q Clifford RB, mid-circuit MBQC teleportation, mirror circuits, CHSH, and QV."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygsti
from pygsti.modelpacks import smq1Q_XY
from pygsti.tools import (
    diamonddist,
    entanglement_fidelity,
    fidelity,
    frobeniusdist,
    jtracedist,
    povm_fidelity,
    two_delta_logl,
    vec_to_stdmx,
)
from scipy.optimize import curve_fit


REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import get_api_base, get_device_id, get_results_dir, load_api_key, get_ssl_context
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
DEVICE_ID = get_device_id()
TESTS_DIR = Path(__file__).resolve().parent
RESULTS_DIR = get_results_dir()
OUT_JSON = RESULTS_DIR / "stage4_qcvv_pygsti_rb_mirror.json"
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


def extract_qasm_telemetry(job_res: Dict[str, Any]) -> Tuple[Dict[str, int], Dict[str, Any]]:
    raw = str(job_res.get("raw_result") or "")
    qasm_res: Dict[str, Any] = {}
    for line in reversed(raw.splitlines()):
        s = line.strip()
        if s.startswith("{") and '"qasm_result"' in s:
            try:
                parsed = json.loads(s)
                if isinstance(parsed.get("qasm_result"), dict):
                    qasm_res = parsed["qasm_result"]
                    break
            except json.JSONDecodeError:
                pass
    counts = job_res.get("counts") or qasm_res.get("counts") or {}
    counts = {str(k): int(v) for k, v in counts.items()}
    return counts, qasm_res


def submit_qasm(name: str, circuit: str, shots: int, timeout_s: float = 240.0) -> Tuple[Dict[str, int], Dict[str, Any], float, str]:
    t0 = time.time()
    sub = http_post_json(
        "/v1/jobs",
        {"name": name, "circuit": circuit, "shots": shots, "device_id": DEVICE_ID},
        timeout=60.0,
    )
    job_id = sub["job_id"]
    while time.time() - t0 < timeout_s:
        time.sleep(0.5)
        res = http_get_json(f"/v1/jobs/{job_id}", timeout=30.0)
        st = res.get("status", "UNKNOWN")
        if st == "COMPLETED":
            wall_s = round(time.time() - t0, 3)
            counts, qasm_res = extract_qasm_telemetry(res)
            if not counts:
                raise RuntimeError(f"Job {job_id} ({name}) returned empty counts: {res}")
            if qasm_res.get("architecture") not in ("HYBRID_CQO_MBQC_ADAPTIVE", "PURE_OPTICAL_CQO_MBQC"):
                raise RuntimeError(
                    f"Job {job_id} ({name}) architecture={qasm_res.get('architecture')} invalid"
                )
            return counts, qasm_res, wall_s, job_id
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


# 4.1 SANDIA pyGSTi 1Q GATE SET TOMOGRAPHY
def pygsti_circuit_to_qasm(circ: pygsti.circuits.Circuit) -> str:
    gate_map = {
        "Gxpi2": "rx(1.5707963268) q[0];",
        "Gypi2": "ry(1.5707963268) q[0];",
        "Gx": "x q[0];",
        "Gy": "y q[0];",
        "Gz": "z q[0];",
        "Gi": "id q[0];",
    }
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', 'qreg q[1];', 'creg c[1];']
    if len(circ) == 0:
        lines.append("id q[0];")
    else:
        for lbl in circ:
            name = lbl.name if hasattr(lbl, "name") else str(lbl).split(":")[0]
            if name not in gate_map:
                raise ValueError(f"Unsupported pyGSTi label {lbl} (name={name})")
            lines.append(gate_map[name])
    lines.append("measure q[0] -> c[0];")
    return "\n".join(lines)


def run_4_1_pygsti_gst(reuse_recent_gst: bool = False) -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [4.1] SANDIA pyGSTi 1Q GATE SET TOMOGRAPHY (smq1Q_XY, L=1, 56 CIRCUITS @ 40 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    design = smq1Q_XY.create_gst_experiment_design(1)
    circuits = list(design.all_circuits_needing_data)
    target = smq1Q_XY.target_model("TP")
    ds = pygsti.data.DataSet(outcome_labels=["0", "1"])

    recent_by_name: Dict[str, Dict[str, Any]] = {}
    if reuse_recent_gst:
        try:
            jobs_resp = http_get_json("/v1/jobs?limit=150", timeout=30.0)
            job_list = jobs_resp.get("jobs", []) if isinstance(jobs_resp, dict) else []
            for j in job_list:
                j_name = j.get("name") or ""
                if (
                    j_name.startswith("Stage4-GST-")
                    and j_name not in recent_by_name
                    and j.get("status") == "COMPLETED"
                    and j.get("device_id") == DEVICE_ID
                    and int(j.get("shots") or 0) == 40
                    and j.get("counts")
                ):
                    recent_by_name[j_name] = j
            print(f"  [pyGSTi Cache] Found {len(recent_by_name)}/56 recent completed Stage4-GST jobs on cloud.", flush=True)
        except Exception as exc:
            print(f"  [pyGSTi Cache] Lookup failed ({exc}); running all 56 circuits live.", flush=True)

    circuit_logs = []
    reused_count = 0
    for idx, circ in enumerate(circuits):
        job_name = f"Stage4-GST-{idx+1:02d}"
        cached = recent_by_name.get(job_name)
        if cached is not None:
            cnt = {str(k): int(v) for k, v in cached["counts"].items()}
            jid = cached["job_id"]
            wall_s = round(float(cached.get("execution_time") or 0.0), 3)
            reused_count += 1
        else:
            qasm = pygsti_circuit_to_qasm(circ)
            cnt, qres, wall_s, jid = submit_qasm(job_name, qasm, shots=40, timeout_s=150.0)
        n0 = int(cnt.get("0", 0))
        n1 = int(cnt.get("1", 0))
        ds.add_count_dict(circ, {"0": n0, "1": n1})
        circuit_logs.append({"idx": idx + 1, "circuit": circ.str, "job_id": jid, "counts": {"0": n0, "1": n1}, "wall_s": wall_s})
        if (idx + 1) % 8 == 0 or (idx + 1) == len(circuits):
            src_tag = "reused-cloud" if cached is not None else f"{wall_s:.2f}s"
            print(f"  [pyGSTi progress {idx+1:2d}/{len(circuits)}] last={circ.str or 'idle'} counts={cnt} ({src_tag})", flush=True)

    ds.done_adding_data()
    pdata = pygsti.protocols.ProtocolData(design, ds)
    results = pygsti.protocols.StandardGST(modes="CPTP").run(pdata)
    mdl = results.estimates["CPTP"].models["stdgaugeopt"]

    gate_metrics = {}
    for op_lbl in target.operations.keys():
        A = mdl.operations[op_lbl].to_dense()
        B = target.operations[op_lbl].to_dense()
        ef = float(entanglement_fidelity(A, B, mdl.basis))
        jt = float(jtracedist(A, B, mdl.basis))
        fd = float(frobeniusdist(A, B))
        try:
            half_dd = 0.5 * float(diamonddist(A, B, mdl.basis))
        except Exception:
            half_dd = None
        gate_metrics[str(op_lbl)] = {
            "entanglement_fidelity": round(ef, 6),
            "process_infidelity": round(1.0 - ef, 6),
            "half_diamond_norm": round(half_dd, 6) if half_dd is not None else None,
            "jamiolkowski_trace_dist": round(jt, 6),
            "frobenius_dist": round(fd, 6),
        }
        print(
            f"  [pyGSTi {str(op_lbl):<8s}] F_ent={ef:.4f} (infid={1-ef:.4f}) | "
            f"0.5*||d||_<>={half_dd if half_dd is not None else 'N/A'} | J-dist={jt:.4f}",
            flush=True,
        )

    rho_est_mx = vec_to_stdmx(mdl.preps["rho0"].to_dense(), mdl.basis)
    rho_tgt_mx = vec_to_stdmx(target.preps["rho0"].to_dense(), mdl.basis)
    prep_fid = float(fidelity(rho_est_mx, rho_tgt_mx))
    povm_fid = float(povm_fidelity(mdl, target, "Mdefault"))
    dlogl = float(two_delta_logl(mdl, ds, circuits))
    dof = max(1, len(circuits) - mdl.num_params)
    red_dlogl = dlogl / dof
    print(
        f"  [pyGSTi SPAM & Fit] prep_fid={prep_fid:.4f} | povm_fid={povm_fid:.4f} | "
        f"2*DeltaLogL={dlogl:.2f} (dof={dof}, reduced={red_dlogl:.2f})",
        flush=True,
    )

    return {
        "pygsti_version": pygsti.__version__,
        "modelpack": "smq1Q_XY",
        "gst_mode": "CPTP",
        "max_max_length": 1,
        "num_circuits": len(circuits),
        "shots_per_circuit": 40,
        "gates": gate_metrics,
        "prep_fidelity": round(prep_fid, 6),
        "povm_fidelity": round(povm_fid, 6),
        "two_delta_logl": round(dlogl, 4),
        "dof": dof,
        "reduced_two_delta_logl": round(red_dlogl, 4),
        "circuits": circuit_logs,
    }


# 4.2 1-QUBIT CLIFFORD RANDOMIZED BENCHMARKING
def build_1q_clifford_group() -> List[Tuple[np.ndarray, List[str]]]:
    """Generate the exact 24 single-qubit Clifford group elements with shortest {h, s} words."""
    H = (1.0 / math.sqrt(2.0)) * np.array([[1.0, 1.0], [1.0, -1.0]], dtype=np.complex128)
    S = np.array([[1.0, 0.0], [0.0, 1.0j]], dtype=np.complex128)
    I2 = np.eye(2, dtype=np.complex128)

    def same_up_to_phase(U: np.ndarray, V: np.ndarray) -> bool:
        return abs(np.trace(U.conj().T @ V)) > 2.0 - 1e-6

    group: List[Tuple[np.ndarray, List[str]]] = [(I2, [])]
    q: deque = deque([(I2, [])])
    while q:
        U, word = q.popleft()
        for gname, G in (("h", H), ("s", S)):
            V = G @ U
            if not any(same_up_to_phase(V, E) for E, _ in group):
                w = word + [gname]
                group.append((V, w))
                q.append((V, w))
    assert len(group) == 24, f"Expected 24 Cliffords, got {len(group)}"
    return group


def run_4_2_randomized_benchmarking() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [4.2] 1-QUBIT CLIFFORD RANDOMIZED BENCHMARKING (m = 1, 4, 16, 64, 128 @ 40 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    cliffords = build_1q_clifford_group()
    rng = random.Random(SEED + 42)
    lengths = [1, 4, 16, 64, 128]
    n_seqs = 3
    shots = 40

    def find_inverse_idx(U: np.ndarray) -> int:
        for idx, (C, _) in enumerate(cliffords):
            if abs(np.trace(C @ U)) > 2.0 - 1e-6:
                return idx
        raise RuntimeError("Inverse Clifford not found in 24-element group")

    summary_rows = []
    for m in lengths:
        seq_surv = []
        seq_details = []
        for s_idx in range(n_seqs):
            chosen = [rng.randrange(24) for _ in range(m)]
            U_acc = np.eye(2, dtype=np.complex128)
            gate_lines = []
            for c_idx in chosen:
                C_mat, word = cliffords[c_idx]
                U_acc = C_mat @ U_acc
                for g in word:
                    gate_lines.append(f"{g} q[0];")
            inv_idx = find_inverse_idx(U_acc)
            inv_mat, inv_word = cliffords[inv_idx]
            U_total = inv_mat @ U_acc
            assert abs(np.trace(U_total)) > 2.0 - 1e-6, "RB sequence does not invert to Identity!"
            for g in inv_word:
                gate_lines.append(f"{g} q[0];")
            if not gate_lines:
                gate_lines.append("id q[0];")

            qasm = "\n".join(['OPENQASM 2.0;', 'include "qelib1.inc";', 'qreg q[1];', 'creg c[1];'] + gate_lines + ['measure q[0] -> c[0];'])
            cnt, qres, wall_s, jid = submit_qasm(f"Stage4-RB-m{m}-s{s_idx+1}", qasm, shots=shots, timeout_s=180.0)
            p0 = cnt.get("0", 0) / sum(cnt.values())
            seq_surv.append(p0)
            seq_details.append({"seq": s_idx + 1, "job_id": jid, "p0_survival": round(p0, 4), "qasm_gates": len(gate_lines), "wall_s": wall_s})
        mean_p0 = float(np.mean(seq_surv))
        std_p0 = float(np.std(seq_surv))
        summary_rows.append({"m": m, "mean_survival": round(mean_p0, 5), "std_survival": round(std_p0, 5), "sequences": seq_details})
        print(f"  [RB m={m:3d}] Mean Survival P(0) = {mean_p0:.4f} +/- {std_p0:.4f} | {[round(x,3) for x in seq_surv]}", flush=True)

    # Fit F(m) = A * p^m + B (constrained A in [0,1], p in [0.5, 1.0], B in [0,1])
    x_m = np.array([r["m"] for r in summary_rows], dtype=float)
    y_f = np.array([r["mean_survival"] for r in summary_rows], dtype=float)
    fit_info: Dict[str, Any] = {}
    try:
        popt, _ = curve_fit(
            lambda m_arr, A, p, B: A * (p ** m_arr) + B,
            x_m,
            y_f,
            p0=[0.5, 0.995, 0.5],
            bounds=([0.0, 0.5, 0.0], [1.0, 1.0, 1.0]),
            maxfev=5000,
        )
        A_fit, p_fit, B_fit = [float(v) for v in popt]
        r_cliff = 0.5 * (1.0 - p_fit)
        fit_info = {
            "A": round(A_fit, 5),
            "p_depol": round(p_fit, 6),
            "B": round(B_fit, 5),
            "r_clifford": round(r_cliff, 6),
            "clifford_fidelity": round(1.0 - r_cliff, 6),
        }
        print(f"  --> RB Fit: p={p_fit:.6f} | r_Clifford={r_cliff:.6f} (Clifford Fidelity={1-r_cliff:.6f})", flush=True)
    except Exception as exc:
        fit_info = {"fit_error": str(exc)}

    return {"lengths": lengths, "sequences_per_length": n_seqs, "shots": shots, "decay": summary_rows, "fit": fit_info}


# 4.3 DYNAMIC MID-CIRCUIT MBQC TELEPORTATION
def run_4_3_dynamic_mbqc() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [4.3] VERIQBENCH DYNAMIC MID-CIRCUIT MBQC TELEPORTATION (|0>, |1>, |+>, |-> @ 40 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    states = [
        ("|0>", "", "", "0"),
        ("|1>", "x q[0];\n", "", "1"),
        ("|+>", "h q[0];\n", "h q[2];\n", "0"),
        ("|->", "x q[0];\nh q[0];\n", "h q[2];\n", "1"),
    ]
    rows = []
    for label, prep_q0, basis_rot_q2, exp_c2 in states:
        qasm = (
            'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
            "qreg q[3];\ncreg c[3];\n"
            f"{prep_q0}"
            "h q[1];\ncx q[1],q[2];\n"
            "cx q[0],q[1];\nh q[0];\n"
            "measure q[0] -> c[0];\nmeasure q[1] -> c[1];\n"
            "if (c[1]==1) x q[2];\n"
            "if (c[0]==1) z q[2];\n"
            f"{basis_rot_q2}"
            "measure q[2] -> c[2];"
        )
        cnt, qres, wall_s, jid = submit_qasm(f"Stage4-MBQC-{label}", qasm, shots=40, timeout_s=150.0)
        tot = sum(cnt.values())
        # MSB..LSB is c[2] c[1] c[0], so index 0 is c[2]
        ok = sum(v for bstr, v in cnt.items() if bstr.zfill(3)[0] == exp_c2)
        fid = ok / tot
        rows.append({"state": label, "expected_c2": exp_c2, "job_id": jid, "fidelity": round(fid, 4), "counts": cnt, "wall_s": wall_s})
        print(f"  [MBQC {label}] job={jid} | Fidelity={fid:.4f} (exp c[2]={exp_c2}) | counts={cnt} | {wall_s:.2f}s", flush=True)

    return {"shots": 40, "states": rows}


# 4.4 MQT MIRROR CIRCUITS UP TO 32Q
def run_4_4_mirror_circuits() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [4.4] MQT MIRROR CIRCUITS (U^dagger U = I, N = 2, 4, 8, 16, 32 QUBITS @ 30 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    rng = np.random.default_rng(SEED)
    widths = [2, 4, 8, 16, 32]
    shots = 30
    rows = []
    for n in widths:
        layers = []
        for l_idx in range(2):
            thetas = rng.uniform(0.15, math.pi - 0.15, size=n)
            phis = rng.uniform(0.15, 2.0 * math.pi - 0.15, size=n)
            pairs = [(q, q + 1) for q in range(l_idx % 2, n - 1, 2)]
            layers.append((thetas, phis, pairs))

        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];']
        for thetas, phis, pairs in layers:
            for q in range(n):
                lines.append(f"ry({thetas[q]:.6f}) q[{q}];")
                lines.append(f"rz({phis[q]:.6f}) q[{q}];")
            for c, t in pairs:
                lines.append(f"cx q[{c}],q[{t}];")
        for thetas, phis, pairs in reversed(layers):
            for c, t in reversed(pairs):
                lines.append(f"cx q[{c}],q[{t}];")
            for q in reversed(range(n)):
                lines.append(f"rz({(-phis[q]) % (2.0 * math.pi):.6f}) q[{q}];")
                lines.append(f"ry({(-thetas[q]) % (2.0 * math.pi):.6f}) q[{q}];")
        lines.append("measure q -> c;")
        qasm = "\n".join(lines)

        cnt, qres, wall_s, jid = submit_qasm(f"Stage4-Mirror-{n}Q", qasm, shots=shots, timeout_s=240.0)
        tot = sum(cnt.values())
        p_all_zero = cnt.get("0" * n, 0) / tot
        zero_bits = sum(bstr.zfill(n).count("0") * v for bstr, v in cnt.items())
        per_q0 = zero_bits / (tot * n)
        rows.append({
            "qubits": n,
            "job_id": jid,
            "all_zero_survival": round(p_all_zero, 4),
            "per_qubit_0_fidelity": round(per_q0, 5),
            "hw_ms": qres.get("elapsed_ms"),
            "wall_s": wall_s,
        })
        print(
            f"  [Mirror {n:2d}Q] P(0..0)={p_all_zero:.3f} | Per-Qubit <0>={per_q0:.4f} | "
            f"hw={qres.get('elapsed_ms')}ms | {wall_s:.2f}s",
            flush=True,
        )
    return {"widths": rows}


# 4.5 HONEST ENTANGLEMENT BOUNDARY (CHSH + IBM QV)
def _mat_ry(theta: float) -> np.ndarray:
    c, s = math.cos(theta / 2.0), math.sin(theta / 2.0)
    return np.array([[c, -s], [s, c]], dtype=np.complex128)


def _mat_rz(phi: float) -> np.ndarray:
    return np.array([[np.exp(-0.5j * phi), 0.0], [0.0, np.exp(0.5j * phi)]], dtype=np.complex128)


def _apply_1q(state: np.ndarray, gate: np.ndarray, q: int, n: int) -> np.ndarray:
    t = state.reshape([2] * n)
    t = np.tensordot(gate, t, axes=([1], [q]))
    t = np.moveaxis(t, 0, q)
    return t.reshape(-1)


def _apply_cx(state: np.ndarray, c: int, t_q: int, n: int) -> np.ndarray:
    t = state.reshape([2] * n)
    out = np.empty_like(t)
    s0 = [slice(None)] * n
    s0[c] = 0
    s1 = [slice(None)] * n
    s1[c] = 1
    out[tuple(s0)] = t[tuple(s0)]
    out[tuple(s1)] = np.flip(t[tuple(s1)], axis=t_q if t_q < c else (t_q - 1))
    return out.reshape(-1)


def run_4_5_entanglement_boundary() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [4.5] HONEST ENTANGLEMENT BOUNDARY AUDIT: CHSH BELL TEST (S) & IBM QV (N=2, 3)", flush=True)
    print("-" * 80, flush=True)

    # A) CHSH Bell inequality
    pairs = [
        ("E(0,45)", 0.0, 45.0, +1.0),
        ("E(0,-45)", 0.0, -45.0, +1.0),
        ("E(90,45)", 90.0, 45.0, +1.0),
        ("E(90,-45)", 90.0, -45.0, -1.0),
    ]
    chsh_rows = []
    s_signed = 0.0
    for name, a_deg, b_deg, sign in pairs:
        a_rad = math.radians(-a_deg)
        b_rad = math.radians(-b_deg)
        qasm = (
            'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
            "qreg q[2];\ncreg c[2];\n"
            "h q[0];\ncx q[0],q[1];\n"
            f"ry({a_rad:.6f}) q[0];\n"
            f"ry({b_rad:.6f}) q[1];\n"
            "measure q -> c;"
        )
        cnt, qres, wall_s, jid = submit_qasm(f"Stage4-CHSH-{name}", qasm, shots=60, timeout_s=150.0)
        tot = sum(cnt.values())
        corr = (cnt.get("00", 0) + cnt.get("11", 0) - cnt.get("01", 0) - cnt.get("10", 0)) / tot
        s_signed += sign * corr
        chsh_rows.append({"pair": name, "a_deg": a_deg, "b_deg": b_deg, "job_id": jid, "E": round(corr, 4), "counts": cnt, "wall_s": wall_s})
        print(f"  [CHSH {name:<9s}] E={corr:+.4f} | counts={cnt} | {wall_s:.2f}s", flush=True)

    chsh_s = abs(s_signed)
    print(f"  --> Measured CHSH |S| = {chsh_s:.4f} (Classical Bound <= 2.0000 | Quantum Tsirelson = 2.8284)", flush=True)

    # B) IBM Quantum Volume N=2, 3
    rng = np.random.default_rng(SEED + 202)
    qv_widths = []
    certified_vq = 1
    for n in [2, 3]:
        circ_rows = []
        tot_heavy = 0
        tot_shots = 0
        for c_idx in range(4):
            ops = []
            for _ in range(n):
                perm = rng.permutation(n)
                for idx in range(0, n - 1, 2):
                    a, b = int(perm[idx]), int(perm[idx + 1])
                    for layer_i in range(2):
                        for q in (a, b):
                            ops.append(("ry", (q,), float(rng.uniform(0.0, 2.0 * math.pi))))
                            ops.append(("rz", (q,), float(rng.uniform(0.0, 2.0 * math.pi))))
                        ops.append(("cx", (a, b) if layer_i == 0 else (b, a), 0.0))
                    for q in (a, b):
                        ops.append(("ry", (q,), float(rng.uniform(0.0, 2.0 * math.pi))))
                        ops.append(("rz", (q,), float(rng.uniform(0.0, 2.0 * math.pi))))

            lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];']
            state = np.zeros(2 ** n, dtype=np.complex128)
            state[0] = 1.0 + 0.0j
            for kind, qs, ang in ops:
                if kind == "ry":
                    lines.append(f"ry({ang:.6f}) q[{qs[0]}];")
                    state = _apply_1q(state, _mat_ry(ang), qs[0], n)
                elif kind == "rz":
                    lines.append(f"rz({ang:.6f}) q[{qs[0]}];")
                    state = _apply_1q(state, _mat_rz(ang), qs[0], n)
                else:
                    lines.append(f"cx q[{qs[0]}],q[{qs[1]}];")
                    state = _apply_cx(state, qs[0], qs[1], n)
            lines.append("measure q -> c;")
            qasm = "\n".join(lines)

            probs_tensor = np.abs(state.reshape([2] * n)) ** 2
            ideal_probs = {}
            for bits in np.ndindex(*([2] * n)):
                bstr = "".join(str(bits[n - 1 - k]) for k in range(n))  # q0 is LSB
                ideal_probs[bstr] = float(probs_tensor[bits])
            med = float(np.median(list(ideal_probs.values())))
            heavy_set = {b for b, p in ideal_probs.items() if p > med}

            cnt, qres, wall_s, jid = submit_qasm(f"Stage4-QV-{n}Q-c{c_idx+1}", qasm, shots=40, timeout_s=180.0)
            tot = sum(cnt.values())
            hits = sum(v for b, v in cnt.items() if b.zfill(n) in heavy_set)
            tot_heavy += hits
            tot_shots += tot
            circ_rows.append({"circuit": c_idx + 1, "job_id": jid, "hop": round(hits / tot, 4), "wall_s": wall_s})

        mean_hop = tot_heavy / max(1, tot_shots)
        se = math.sqrt(max(0.0, mean_hop * (1.0 - mean_hop)) / max(1, tot_shots))
        two_sig = mean_hop - 2.0 * se
        passed = two_sig > (2.0 / 3.0)
        if passed and certified_vq == 2 ** (n - 1):
            certified_vq = 2 ** n
        qv_widths.append({
            "qubits": n,
            "qv_candidate": 2 ** n,
            "mean_hop": round(mean_hop, 4),
            "two_sigma_lower": round(two_sig, 4),
            "ibm_passed": passed,
            "circuits": circ_rows,
        })
        print(f"  [QV {n}Q] Mean HOP={mean_hop:.4f} (2-sig={two_sig:.4f}) -> {'PASS' if passed else 'FAIL'}", flush=True)

    return {
        "chsh": {"pairs": chsh_rows, "S_measured": round(chsh_s, 4), "classical_bound": 2.0, "tsirelson_bound": round(2.0 * math.sqrt(2.0), 4), "violates_bell": chsh_s > 2.0},
        "quantum_volume": {"certified_vq": certified_vq, "widths": qv_widths},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Planck 2 Stage 4 QCVV Certification")
    parser.add_argument("--reuse-recent-gst", action="store_true", help="Reuse recent live completed Stage4-GST-01..56 jobs from cloud")
    args = parser.parse_args()

    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 4: QCVV (pyGSTi, RB, MBQC, MIRROR & BOUNDARY)", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({DEVICE_ID}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    s41 = run_4_1_pygsti_gst(reuse_recent_gst=args.reuse_recent_gst)
    s42 = run_4_2_randomized_benchmarking()
    s43 = run_4_3_dynamic_mbqc()
    s44 = run_4_4_mirror_circuits()
    s45 = run_4_5_entanglement_boundary()
    runtime_s = round(time.time() - t0, 2)

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": DEVICE_ID,
        "total_runtime_s": runtime_s,
        "sub_4_1_pygsti_gst": s41,
        "sub_4_2_clifford_rb": s42,
        "sub_4_3_dynamic_mbqc": s43,
        "sub_4_4_mqt_mirror": s44,
        "sub_4_5_entanglement_boundary": s45,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(
        f"  STAGE 4 COMPLETE ({runtime_s:.1f}s) | CHSH S={s45['chsh']['S_measured']:.4f} | "
        f"Certified V_Q={s45['quantum_volume']['certified_vq']} | Saved: {OUT_JSON}",
        flush=True,
    )
    print("=" * 80, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
