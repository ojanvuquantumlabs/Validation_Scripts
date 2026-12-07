#!/usr/bin/env python3
"""Stage 5: PNNL QASMBench, QED-C, and MQT Bench circuit evaluations."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
EXT_DIR = get_external_dir()
QASMBENCH_DIR = EXT_DIR / "QASMBench"
RESULTS_DIR = get_results_dir()
OUT_JSON = RESULTS_DIR / "stage5_gate_suites.json"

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


# OPENQASM 2.0 NORMALIZER, PARSER & EXACT STATEVECTOR EVALUATOR
def eval_angle_expr(expr: str) -> float:
    safe = expr.strip()
    return float(eval(safe, {"__builtins__": {}}, {"pi": math.pi, "PI": math.pi}))


def normalize_qasm_for_planck2(raw_qasm: str) -> Tuple[str, int, int]:
    """Normalize arbitrary single-register OpenQASM 2.0 (e.g., qr/cr/bits/a) to q/c and strip barriers."""
    qreg_name = "q"
    creg_name = "c"
    n_qubits = 0
    n_cbits = 0

    raw_lines = []
    for line in raw_qasm.splitlines():
        s = line.split("//", 1)[0].strip()
        if not s:
            continue
        m_q = re.match(r"^qreg\s+([A-Za-z_]\w*)\[(\d+)\]\s*;$", s)
        m_c = re.match(r"^creg\s+([A-Za-z_]\w*)\[(\d+)\]\s*;$", s)
        if m_q:
            qreg_name = m_q.group(1)
            n_qubits = int(m_q.group(2))
        elif m_c:
            creg_name = m_c.group(1)
            n_cbits = int(m_c.group(2))
        raw_lines.append(s)

    if n_cbits == 0:
        n_cbits = n_qubits

    out_lines: List[str] = []
    for s in raw_lines:
        if s.startswith("barrier"):
            continue
        if re.match(r"^qreg\s+", s):
            out_lines.append(f"qreg q[{n_qubits}];")
            continue
        if re.match(r"^creg\s+", s):
            out_lines.append(f"creg c[{n_cbits}];")
            continue
        # Rewrite measure <qreg> -> <creg>; or measure <qreg>[i] -> <creg>[j];
        if s.startswith("measure"):
            s2 = re.sub(rf"\b{re.escape(qreg_name)}\b", "q", s)
            s2 = re.sub(rf"\b{re.escape(creg_name)}\b", "c", s2)
            out_lines.append(s2)
            continue
        if qreg_name != "q":
            s = re.sub(rf"\b{re.escape(qreg_name)}\[(\d+)\]", r"q[\1]", s)
            s = re.sub(rf"\b{re.escape(qreg_name)}\b", "q", s)
        out_lines.append(s)

    return "\n".join(out_lines), n_qubits, n_cbits


def _mat_1q(name: str, params: List[float]) -> np.ndarray:
    if name in ("i", "id"):
        return np.eye(2, dtype=np.complex128)
    if name == "x":
        return np.array([[0, 1], [1, 0]], dtype=np.complex128)
    if name == "y":
        return np.array([[0, -1j], [1j, 0]], dtype=np.complex128)
    if name == "z":
        return np.array([[1, 0], [0, -1]], dtype=np.complex128)
    if name == "h":
        return (1.0 / math.sqrt(2.0)) * np.array([[1, 1], [1, -1]], dtype=np.complex128)
    if name == "s":
        return np.array([[1, 0], [0, 1j]], dtype=np.complex128)
    if name == "sdg":
        return np.array([[1, 0], [0, -1j]], dtype=np.complex128)
    if name == "t":
        return np.array([[1, 0], [0, np.exp(1j * math.pi / 4.0)]], dtype=np.complex128)
    if name == "tdg":
        return np.array([[1, 0], [0, np.exp(-1j * math.pi / 4.0)]], dtype=np.complex128)
    if name == "sx":
        return 0.5 * np.array([[1 + 1j, 1 - 1j], [1 - 1j, 1 + 1j]], dtype=np.complex128)
    if name == "sxdg":
        return 0.5 * np.array([[1 - 1j, 1 + 1j], [1 + 1j, 1 - 1j]], dtype=np.complex128)
    if name == "rx":
        th = params[0]
        return np.array([[math.cos(th / 2), -1j * math.sin(th / 2)], [-1j * math.sin(th / 2), math.cos(th / 2)]], dtype=np.complex128)
    if name == "ry":
        th = params[0]
        return np.array([[math.cos(th / 2), -math.sin(th / 2)], [math.sin(th / 2), math.cos(th / 2)]], dtype=np.complex128)
    if name in ("rz", "u1", "p", "phase"):
        lam = params[0]
        if name == "rz":
            return np.array([[np.exp(-0.5j * lam), 0], [0, np.exp(0.5j * lam)]], dtype=np.complex128)
        return np.array([[1.0, 0], [0, np.exp(1j * lam)]], dtype=np.complex128)
    if name == "u2":
        phi, lam = params[0], params[1]
        return (1.0 / math.sqrt(2.0)) * np.array([[1.0, -np.exp(1j * lam)], [np.exp(1j * phi), np.exp(1j * (phi + lam))]], dtype=np.complex128)
    if name in ("u3", "u"):
        th, phi, lam = params[0], params[1], params[2]
        return np.array([
            [math.cos(th / 2), -np.exp(1j * lam) * math.sin(th / 2)],
            [np.exp(1j * phi) * math.sin(th / 2), np.exp(1j * (phi + lam)) * math.cos(th / 2)],
        ], dtype=np.complex128)
    raise ValueError(f"Unsupported 1Q gate '{name}'")


def inspect_and_simulate_qasm(norm_qasm: str, simulate: bool = True) -> Tuple[Dict[str, Any], Optional[Dict[str, float]]]:
    """Compute structural QASMBench metrics (width, gates, 2Q, depth) and exact ideal distribution."""
    n_qubits = 0
    n_cbits = 0
    gate_count = 0
    two_q_count = 0
    ops: List[Tuple[str, List[float], List[int]]] = []
    meas_map: Dict[int, int] = {}

    for line in norm_qasm.splitlines():
        s = line.strip()
        if not s or s.startswith("OPENQASM") or s.startswith("include"):
            continue
        if s.startswith("qreg"):
            n_qubits = int(re.search(r"\[(\d+)\]", s).group(1))
            continue
        if s.startswith("creg"):
            n_cbits = int(re.search(r"\[(\d+)\]", s).group(1))
            continue
        if s.startswith("measure"):
            m = re.match(r"^measure\s+q(?:\[(\d+)\])?\s*->\s*c(?:\[(\d+)\])?\s*;$", s)
            if not m:
                raise ValueError(f"Cannot parse measure statement: {s}")
            if m.group(1) is None:
                for qi in range(min(n_qubits, n_cbits)):
                    meas_map[qi] = qi
            else:
                meas_map[int(m.group(1))] = int(m.group(2))
            continue

        # Gate instruction
        m = re.match(r"^([A-Za-z0-9_]+)(?:\(([^)]*)\))?\s+(.+);$", s)
        if not m:
            raise ValueError(f"Cannot parse QASM line: {s}")
        gname = m.group(1).lower()
        params = [eval_angle_expr(p) for p in m.group(2).split(",") if p.strip()] if m.group(2) else []
        arg_tokens = [a.strip() for a in m.group(3).split(",")]
        q_idxs: List[int] = []
        broadcast = False
        for tok in arg_tokens:
            if tok == "q":
                broadcast = True
            else:
                q_idxs.append(int(re.search(r"\[(\d+)\]", tok).group(1)))
        if broadcast:
            for qi in range(n_qubits):
                ops.append((gname, params, [qi]))
                gate_count += 1
        else:
            ops.append((gname, params, q_idxs))
            gate_count += 1
            if len(q_idxs) >= 2:
                two_q_count += 1

    if n_cbits == 0:
        n_cbits = n_qubits
    if not meas_map:
        for qi in range(min(n_qubits, n_cbits)):
            meas_map[qi] = qi

    # Exact critical-path circuit depth
    q_depth = [0] * max(1, n_qubits)
    for _, _, qs in ops:
        d = max(q_depth[q] for q in qs) + 1
        for q in qs:
            q_depth[q] = d
    depth = max(q_depth) if ops else 0

    meta = {
        "width": n_qubits,
        "cbits": n_cbits,
        "gate_count": gate_count,
        "two_qubit_gates": two_q_count,
        "depth": depth,
    }
    if not simulate:
        return meta, None

    state = np.zeros(2 ** n_qubits, dtype=np.complex128)
    state[0] = 1.0 + 0.0j
    for gname, params, qs in ops:
        if len(qs) == 1:
            U = _mat_1q(gname, params)
            t = state.reshape([2] * n_qubits)
            t = np.tensordot(U, t, axes=([1], [qs[0]]))
            state = np.moveaxis(t, 0, qs[0]).reshape(-1)
        elif len(qs) == 2:
            c, tgt = qs
            t = state.reshape([2] * n_qubits)
            out = t.copy()
            s1 = [slice(None)] * n_qubits
            s1[c] = 1
            t_axis = tgt if tgt < c else (tgt - 1)
            if gname in ("cx", "cnot"):
                out[tuple(s1)] = np.flip(t[tuple(s1)], axis=t_axis)
            elif gname == "cz":
                s11 = list(s1)
                s11[tgt] = 1
                out[tuple(s11)] *= -1.0
            elif gname in ("cu1", "cp", "cphase"):
                s11 = list(s1)
                s11[tgt] = 1
                out[tuple(s11)] *= np.exp(1j * params[0])
            elif gname == "swap":
                out = np.swapaxes(t, c, tgt).copy()
            else:
                raise ValueError(f"Unsupported 2Q gate '{gname}'")
            state = out.reshape(-1)
        elif len(qs) == 3 and gname in ("ccx", "toffoli"):
            c0, c1, tgt = qs
            t = state.reshape([2] * n_qubits)
            out = t.copy()
            # Slice indices for c0=1, c1=1 -> swap tgt=0 and tgt=1 planes cleanly
            s110 = [slice(None)] * n_qubits
            s110[c0] = 1; s110[c1] = 1; s110[tgt] = 0
            s111 = [slice(None)] * n_qubits
            s111[c0] = 1; s111[c1] = 1; s111[tgt] = 1
            out[tuple(s110)] = t[tuple(s111)]
            out[tuple(s111)] = t[tuple(s110)]
            state = out.reshape(-1)
        else:
            raise ValueError(f"Unsupported multi-qubit gate '{gname}' on {qs}")

    probs_tensor = np.abs(state.reshape([2] * n_qubits)) ** 2
    # Project onto measured classical bits c[n_cbits-1 .. 0] (q0 LSB convention)
    ideal_probs: Dict[str, float] = {}
    q_for_c = {c_i: q_i for q_i, c_i in meas_map.items()}
    for bits in np.ndindex(*([2] * n_qubits)):
        p = float(probs_tensor[bits])
        if p < 1e-12:
            continue
        c_chars = [str(bits[q_for_c[c_idx]]) if c_idx in q_for_c else "0" for c_idx in range(n_cbits - 1, -1, -1)]
        bstr = "".join(c_chars)
        ideal_probs[bstr] = ideal_probs.get(bstr, 0.0) + p
    return meta, ideal_probs


def score_circuit_counts(counts: Dict[str, int], ideal_probs: Dict[str, float], cbits: int) -> Dict[str, float]:
    tot = max(1, sum(counts.values()))
    meas_probs = {b.zfill(cbits): v / tot for b, v in counts.items()}
    all_keys = set(meas_probs.keys()) | set(ideal_probs.keys())

    bc = sum(math.sqrt(meas_probs.get(k, 0.0) * ideal_probs.get(k, 0.0)) for k in all_keys)
    f_hellinger = min(1.0, bc * bc)

    unif_p = 1.0 / (2 ** cbits)
    bc_unif = sum(math.sqrt(unif_p * p) for p in ideal_probs.values())
    f_unif = min(1.0, bc_unif * bc_unif)
    f_norm = max(0.0, (f_hellinger - f_unif) / (1.0 - f_unif)) if f_unif < 1.0 - 1e-12 else f_hellinger

    tvd = 0.5 * sum(abs(meas_probs.get(k, 0.0) - ideal_probs.get(k, 0.0)) for k in all_keys)
    top_meas = max(meas_probs.items(), key=lambda kv: kv[1])[0]
    p_ideal_at_top = ideal_probs.get(top_meas, 0.0)
    return {
        "hellinger_fidelity": round(f_hellinger, 5),
        "qedc_normalized_fidelity": round(f_norm, 5),
        "tvd": round(tvd, 5),
        "top_measured_bitstring": top_meas,
        "ideal_prob_at_top": round(p_ideal_at_top, 5),
    }


def build_qedc_and_mqt_circuits() -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    # 5.2 QED-C Application-Oriented Circuits (openqasm 2.0)
    def dj_balanced(n: int) -> str:
        # (n-1) data qubits + 1 ancilla at q[n-1]; balanced oracle alternates cx from even data qubits
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n-1}];', f'x q[{n-1}];']
        for i in range(n):
            lines.append(f'h q[{i}];')
        for i in range(0, n - 1, 2):
            lines.append(f'cx q[{i}],q[{n-1}];')
        for i in range(n - 1):
            lines.append(f'h q[{i}];')
        for i in range(n - 1):
            lines.append(f'measure q[{i}] -> c[{i}];')
        return "\n".join(lines)

    def bv_circuit(secret_msb_to_lsb: str) -> str:
        m = len(secret_msb_to_lsb)
        n = m + 1
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{m}];', f'x q[{m}];']
        for i in range(n):
            lines.append(f'h q[{i}];')
        # secret_msb_to_lsb[0] corresponds to c[m-1], rightmost corresponds to c[0]
        for idx, ch in enumerate(reversed(secret_msb_to_lsb)):
            if ch == "1":
                lines.append(f'cx q[{idx}],q[{m}];')
        for i in range(m):
            lines.append(f'h q[{i}];')
        for i in range(m):
            lines.append(f'measure q[{i}] -> c[{i}];')
        return "\n".join(lines)

    def hidden_shift_4q(s_lsb: str = "1011") -> str:
        # Standard 4-qubit Hidden Shift circuit (f(x) = x0 x1 + x2 x3)
        n = 4
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];']
        for i in range(n):
            lines.append(f'h q[{i}];')
        # Apply shift s
        for i, ch in enumerate(s_lsb):
            if ch == "1":
                lines.append(f'x q[{i}];')
        # Oracle g(x): CZ on (0,1) and (2,3) -> h t; cx c,t; h t;
        for a, b in ((0, 1), (2, 3)):
            lines.extend([f'h q[{b}];', f'cx q[{a}],q[{b}];', f'h q[{b}];'])
        for i, ch in enumerate(s_lsb):
            if ch == "1":
                lines.append(f'x q[{i}];')
        for i in range(n):
            lines.append(f'h q[{i}];')
        # Second oracle f*
        for a, b in ((0, 1), (2, 3)):
            lines.extend([f'h q[{b}];', f'cx q[{a}],q[{b}];', f'h q[{b}];'])
        for i in range(n):
            lines.append(f'h q[{i}];')
        lines.append('measure q -> c;')
        return "\n".join(lines)

    def qft_circuit(n: int, init_bits_lsb: str) -> str:
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];']
        for i, ch in enumerate(init_bits_lsb):
            if ch == "1":
                lines.append(f'x q[{i}];')
        for j in range(n):
            lines.append(f'h q[{j}];')
            for k in range(j + 1, n):
                ang = math.pi / (2 ** (k - j))
                lines.append(f'cu1({ang:.8f}) q[{k}],q[{j}];')
        # Bit reversal swaps
        for j in range(n // 2):
            lines.append(f'swap q[{j}],q[{n - 1 - j}];')
        lines.append('measure q -> c;')
        return "\n".join(lines)

    qedc_list = [
        ("QEDC-DJ-3Q", dj_balanced(3)),
        ("QEDC-DJ-5Q", dj_balanced(5)),
        ("QEDC-BV-4Q-101", bv_circuit("101")),
        ("QEDC-BV-6Q-10110", bv_circuit("10110")),
        ("QEDC-BV-8Q-1011010", bv_circuit("1011010")),
        ("QEDC-HiddenShift-4Q", hidden_shift_4q("1011")),
        ("QEDC-QFT-3Q", qft_circuit(3, "101")),
        ("QEDC-QFT-4Q", qft_circuit(4, "1010")),
    ]

    # 5.3 MQT Bench definitions matching munich-quantum-toolkit/bench/src/mqt/bench/benchmarks/
    def mqt_ghz(n: int) -> str:
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];', 'h q[0];']
        for i in range(n - 1):
            lines.append(f'cx q[{i}],q[{i+1}];')
        lines.append('measure q -> c;')
        return "\n".join(lines)

    def mqt_graphstate(n: int = 4, degree: int = 2, seed: int = 42) -> str:
        g = nx.random_regular_graph(degree, n, seed=seed)
        indices = {node: idx for idx, node in enumerate(g)}
        edges = sorted(sorted((indices[a], indices[b])) for a, b in g.edges)
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];', 'h q;']
        for a, b in edges:
            lines.extend([f'h q[{b}];', f'cx q[{a}],q[{b}];', f'h q[{b}];'])
        lines.append('measure q -> c;')
        return "\n".join(lines)

    def mqt_wstate(n: int = 3) -> str:
        lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];', f'x q[{n-1}];']
        for m in range(1, n):
            i = n - m
            j = n - m - 1
            theta = math.acos(math.sqrt(1.0 / (n - m + 1)))
            lines.append(f'ry({-theta:.8f}) q[{j}];')
            lines.extend([f'h q[{j}];', f'cx q[{i}],q[{j}];', f'h q[{j}];'])
            lines.append(f'ry({theta:.8f}) q[{j}];')
        for k in reversed(range(1, n)):
            lines.append(f'cx q[{k-1}],q[{k}];')
        lines.append('measure q -> c;')
        return "\n".join(lines)

    mqt_list = [
        ("MQT-ghz-4Q", mqt_ghz(4)),
        ("MQT-ghz-8Q", mqt_ghz(8)),
        ("MQT-dj-4Q", dj_balanced(4)),
        ("MQT-graphstate-4Q", mqt_graphstate(4, degree=2, seed=42)),
        ("MQT-wstate-3Q", mqt_wstate(3)),
    ]
    return qedc_list, mqt_list


def run_benchmark_item(suite_tag: str, label: str, norm_qasm: str, shots: int, analytical_ideal: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    meta, ideal_probs = inspect_and_simulate_qasm(norm_qasm, simulate=(analytical_ideal is None))
    if analytical_ideal is not None:
        ideal_probs = analytical_ideal
    assert ideal_probs is not None

    cnt, qres, wall_s, jid = submit_qasm(f"Stage5-{suite_tag}-{label}", norm_qasm, shots=shots, timeout_s=240.0)
    scores = score_circuit_counts(cnt, ideal_probs, meta["cbits"])
    tel = qres.get("qec_telemetry") or {}
    row = {
        "suite": suite_tag,
        "name": label,
        "job_id": jid,
        "architecture": qres.get("architecture"),
        "hybrid_engine": qres.get("hybrid_engine"),
        **meta,
        **scores,
        "hw_ms": qres.get("elapsed_ms"),
        "wall_s": wall_s,
        "chromatic_faults_rejected": tel.get("chromatic_faults_rejected"),
        "top_counts": dict(sorted(cnt.items(), key=lambda kv: -kv[1])[:4]),
    }
    print(
        f"  [{label:<20s} W={meta['width']:2d} D={meta['depth']:3d} 2Q={meta['two_qubit_gates']:3d}] "
        f"F_H={scores['hellinger_fidelity']:.4f} | F_norm={scores['qedc_normalized_fidelity']:.4f} | "
        f"TVD={scores['tvd']:.4f} | top={scores['top_measured_bitstring']} | {wall_s:.2f}s",
        flush=True,
    )
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description="Planck 2 Stage 5 External OpenQASM Benchmarks")
    parser.add_argument("--dry-run-parse", action="store_true", help="Parse and ideally simulate all circuits locally without calling API")
    args = parser.parse_args()

    qasmbench_files = [
        ("deutsch_n2", QASMBENCH_DIR / "small/deutsch_n2/deutsch_n2.qasm", None),
        ("grover_n2", QASMBENCH_DIR / "small/grover_n2/grover_n2.qasm", None),
        ("iswap_n2", QASMBENCH_DIR / "small/iswap_n2/iswap_n2.qasm", None),
        ("toffoli_n3", QASMBENCH_DIR / "small/toffoli_n3/toffoli_n3.qasm", None),
        ("teleportation_n3", QASMBENCH_DIR / "small/teleportation_n3/teleportation_n3.qasm", None),
        ("fredkin_n3", QASMBENCH_DIR / "small/fredkin_n3/fredkin_n3.qasm", None),
        ("cat_state_n4", QASMBENCH_DIR / "small/cat_state_n4/cat_state_n4.qasm", None),
        ("qft_n4", QASMBENCH_DIR / "small/qft_n4/qft_n4.qasm", None),
        ("adder_n4", QASMBENCH_DIR / "small/adder_n4/adder_n4.qasm", None),
        ("hs4_n4", QASMBENCH_DIR / "small/hs4_n4/hs4_n4.qasm", None),
        ("simon_n6", QASMBENCH_DIR / "small/simon_n6/simon_n6.qasm", None),
        ("ising_n10", QASMBENCH_DIR / "small/ising_n10/ising_n10.qasm", None),
        ("bv_n14", QASMBENCH_DIR / "medium/bv_n14/bv_n14.qasm", {"1" * 13: 1.0}),
    ]
    qedc_list, mqt_list = build_qedc_and_mqt_circuits()

    if args.dry_run_parse:
        total = 0
        for name, path, ana in qasmbench_files:
            norm, _, _ = normalize_qasm_for_planck2(path.read_text(encoding="utf-8"))
            meta, probs = inspect_and_simulate_qasm(norm, simulate=(ana is None))
            print(f"[DRY QASMBench] {name:<18s} {meta} ideal_modes={len(probs or ana or {})}")
            total += 1
        for name, qasm in qedc_list + mqt_list:
            meta, probs = inspect_and_simulate_qasm(qasm, simulate=True)
            print(f"[DRY QEDC/MQT]  {name:<18s} {meta} ideal_modes={len(probs or {})}")
            total += 1
        print(f"DRY_RUN_ALL_{total}_CIRCUITS_OK")
        return 0

    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 5: QASMBench, QED-C & MQT BENCH VALIDATION", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({DEVICE_ID}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    shots = 40

    print("\n" + "-" * 80, flush=True)
    print("  [5.1] PNNL QASMBench (13 Genuine OpenQASM Circuits @ 40 Shots)", flush=True)
    print("-" * 80, flush=True)
    rows_qb = []
    for name, path, ana in qasmbench_files:
        norm, _, _ = normalize_qasm_for_planck2(path.read_text(encoding="utf-8"))
        rows_qb.append(run_benchmark_item("QASMBench", name, norm, shots=shots, analytical_ideal=ana))

    print("\n" + "-" * 80, flush=True)
    print("  [5.2] QED-C APPLICATION-ORIENTED BENCHMARKS (8 Circuits @ 40 Shots)", flush=True)
    print("-" * 80, flush=True)
    rows_qedc = []
    for name, qasm in qedc_list:
        rows_qedc.append(run_benchmark_item("QEDC", name, qasm, shots=shots))

    print("\n" + "-" * 80, flush=True)
    print("  [5.3] MQT BENCH (TUM Munich Toolkit: 5 Circuits @ 40 Shots)", flush=True)
    print("-" * 80, flush=True)
    rows_mqt = []
    for name, qasm in mqt_list:
        rows_mqt.append(run_benchmark_item("MQT", name, qasm, shots=shots))

    all_rows = rows_qb + rows_qedc + rows_mqt
    runtime_s = round(time.time() - t0, 2)

    def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "count": len(rows),
            "mean_hellinger_fidelity": round(float(np.mean([r["hellinger_fidelity"] for r in rows])), 4),
            "mean_qedc_normalized_fidelity": round(float(np.mean([r["qedc_normalized_fidelity"] for r in rows])), 4),
            "mean_tvd": round(float(np.mean([r["tvd"] for r in rows])), 4),
        }

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": DEVICE_ID,
        "shots_per_circuit": shots,
        "total_circuits": len(all_rows),
        "total_runtime_s": runtime_s,
        "summaries": {
            "qasmbench": summarize(rows_qb),
            "qedc": summarize(rows_qedc),
            "mqt_bench": summarize(rows_mqt),
            "overall": summarize(all_rows),
        },
        "sub_5_1_qasmbench": rows_qb,
        "sub_5_2_qedc": rows_qedc,
        "sub_5_3_mqt_bench": rows_mqt,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(
        f"  STAGE 5 COMPLETE ({runtime_s:.1f}s, {len(all_rows)} circuits) | "
        f"QASMBench mean F_H={report['summaries']['qasmbench']['mean_hellinger_fidelity']:.4f} | "
        f"QED-C mean F_H={report['summaries']['qedc']['mean_hellinger_fidelity']:.4f} | "
        f"MQT mean F_H={report['summaries']['mqt_bench']['mean_hellinger_fidelity']:.4f}",
        flush=True,
    )
    print(f"  [OK] Saved JSON: {OUT_JSON}", flush=True)
    print("=" * 80, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
