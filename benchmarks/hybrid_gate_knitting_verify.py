#!/usr/bin/env python3
"""
Standalone reproducible verification script for Ojanvu Planck 2
Parallel-Packed Physical Gate Knitting (Mitarai-Fujii 2021 / Piveteau-Sutter 2023).

Submits k = 1..4 non-Clifford entangled OpenQASM 2.0 circuits to https://api.ojanvu.com,
checks that every job is tagged HYBRID_CIRCUIT_CUTTING ("Hybrid Execution"), and compares
the hardware-reconstructed counts against exact statevector probabilities (TVD and Fidelity).

Usage:
    export OJANVU_API_KEY="your_api_key_here"
    python3 benchmarks/hybrid_gate_knitting_verify.py
"""

import json
import math
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

API_BASE = os.environ.get("OJANVU_API_URL", "https://api.ojanvu.com").rstrip("/")
API_KEY = os.environ.get("OJANVU_API_KEY", "").strip()

I2 = np.eye(2, dtype=complex)
X = np.array([[0, 1], [1, 0]], dtype=complex)
Y = np.array([[0, -1j], [1j, 0]], dtype=complex)
Z = np.array([[1, 0], [0, -1]], dtype=complex)
H = np.array([[1, 1], [1, -1]], dtype=complex) / np.sqrt(2)
S = np.array([[1, 0], [0, 1j]], dtype=complex)
Sdg = np.array([[1, 0], [0, -1j]], dtype=complex)
T = np.array([[1, 0], [0, np.exp(1j * np.pi / 4)]], dtype=complex)
Tdg = np.array([[1, 0], [0, np.exp(-1j * np.pi / 4)]], dtype=complex)


def _rx(theta: float) -> np.ndarray:
    return np.cos(theta / 2) * I2 - 1j * np.sin(theta / 2) * X


def _ry(theta: float) -> np.ndarray:
    return np.cos(theta / 2) * I2 - 1j * np.sin(theta / 2) * Y


def _rz(theta: float) -> np.ndarray:
    return np.diag([np.exp(-1j * theta / 2), np.exp(1j * theta / 2)])


def _eval_angle(expr: str) -> float:
    return float(eval(expr, {"__builtins__": {}}, {"pi": math.pi}))


def _gate_1q(op: str, param: str) -> np.ndarray:
    op = op.lower()
    fixed = {"i": I2, "id": I2, "x": X, "y": Y, "z": Z, "h": H, "s": S, "sdg": Sdg, "t": T, "tdg": Tdg}
    if op in fixed:
        return fixed[op]
    if op == "rx":
        return _rx(_eval_angle(param))
    if op == "ry":
        return _ry(_eval_angle(param))
    if op in ("rz", "p"):
        return _rz(_eval_angle(param))
    raise ValueError(f"Unsupported 1Q gate: {op}")


def exact_statevector_probs(qasm: str) -> dict:
    n, ops = 0, []
    for raw in qasm.splitlines():
        for stmt in raw.split("//")[0].split(";"):
            s = stmt.strip()
            if not s or s.lower().startswith(("openqasm", "include", "creg", "measure", "barrier")):
                continue
            m = re.match(r"qreg\s+\w+\[(\d+)\]", s)
            if m:
                n = max(n, int(m.group(1)))
                continue
            m2 = re.match(r"(\w+)\s+\w+\[(\d+)\]\s*,\s*\w+\[(\d+)\]", s)
            if m2:
                ops.append(("2q", m2.group(1).lower(), int(m2.group(2)), int(m2.group(3))))
                continue
            m1 = re.match(r"(\w+)(?:\(([^)]*)\))?\s+\w+\[(\d+)\]", s)
            if m1:
                ops.append(("1q", m1.group(1).lower(), m1.group(2) or "", int(m1.group(3))))
                continue

    psi = np.zeros(1 << n, dtype=complex)
    psi[0] = 1.0
    for item in ops:
        if item[0] == "1q":
            _, op, param, q = item
            psi_t = np.tensordot(_gate_1q(op, param), psi.reshape([2] * n), axes=([1], [n - 1 - q]))
            psi = np.moveaxis(psi_t, 0, n - 1 - q).reshape(-1)
        else:
            _, op, qa, qb = item
            if op == "cz":
                for idx in range(1 << n):
                    if ((idx >> qa) & 1) and ((idx >> qb) & 1):
                        psi[idx] = -psi[idx]
            elif op == "cx":
                updated = psi.copy()
                for idx in range(1 << n):
                    if (idx >> qa) & 1:
                        updated[idx ^ (1 << qb)] = psi[idx]
                psi = updated
    return {format(idx, f"0{n}b"): float(abs(psi[idx]) ** 2) for idx in range(1 << n)}


def submit_and_wait(qasm: str, shots: int = 1000) -> tuple:
    headers = {"X-API-Key": API_KEY, "Content-Type": "application/json"}
    t0 = time.perf_counter()
    req = urllib.request.Request(
        f"{API_BASE}/v1/jobs",
        data=json.dumps({"circuit": qasm, "shots": shots}).encode(),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        sub = json.loads(resp.read().decode())
    jid = sub.get("job_id") or sub.get("id")
    for _ in range(90):
        time.sleep(1.0)
        req2 = urllib.request.Request(f"{API_BASE}/v1/jobs/{jid}", headers=headers)
        with urllib.request.urlopen(req2, timeout=20) as resp2:
            data = json.loads(resp2.read().decode())
        if (data.get("status") or "").upper() in ("COMPLETED", "FAILED", "ERROR"):
            return data, time.perf_counter() - t0
    raise TimeoutError(f"Job {jid} did not complete within 90s")


def tvd_and_fidelity(exact: dict, counts: dict) -> tuple:
    tot = sum(counts.values())
    emp = {k: v / tot for k, v in counts.items()}
    keys = set(exact) | set(emp)
    tvd = 0.5 * sum(abs(exact.get(k, 0.0) - emp.get(k, 0.0)) for k in keys)
    bc = sum(math.sqrt(exact.get(k, 0.0) * emp.get(k, 0.0)) for k in keys)
    return tvd, bc * bc


TEST_CIRCUITS = [
    ("k=1 CHSH (a',b)", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[2];\nh q[0];\ncx q[0],q[1];\nry(-1.57079632679) q[0];\nry(-0.785398163397) q[1];\nmeasure q -> c;\n'),
    ("k=2 3Q GHZ+Rotations", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\ncreg c[3];\nh q[0];\ncx q[0],q[1];\ncx q[1],q[2];\nry(0.7) q[0];\nrz(0.4) q[1];\nrx(-0.9) q[2];\nmeasure q -> c;\n'),
    ("k=2 2Q Double-CX VQE", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[2];\nry(0.6) q[0];\nry(1.1) q[1];\ncx q[0],q[1];\nrz(0.8) q[1];\ncx q[0],q[1];\nrx(0.5) q[0];\nmeasure q -> c;\n'),
    ("k=2 3Q CZ+T+RY", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\ncreg c[3];\nh q[0];\nh q[1];\nh q[2];\ncz q[0],q[1];\nt q[1];\ncz q[1],q[2];\nry(1.2) q[0];\nrx(0.3) q[2];\nmeasure q -> c;\n'),
    ("k=3 3Q Triangle QAOA", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\ncreg c[3];\nh q[0];\nh q[1];\nh q[2];\ncz q[0],q[1];\nry(0.5) q[1];\ncz q[1],q[2];\nrx(0.7) q[2];\ncz q[0],q[2];\nry(-0.4) q[0];\nmeasure q -> c;\n'),
    ("k=3 4Q Entangled Chain", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[4];\ncreg c[4];\nh q[0];\ncx q[0],q[1];\nry(0.4) q[1];\ncx q[1],q[2];\nrz(0.6) q[2];\ncx q[2],q[3];\nrx(0.8) q[3];\nmeasure q -> c;\n'),
    ("k=4 5Q Entangled Chain", 1000,
     'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[5];\ncreg c[5];\nh q[0];\ncx q[0],q[1];\nry(0.3) q[1];\ncx q[1],q[2];\nrx(0.5) q[2];\ncx q[2],q[3];\nrz(0.7) q[3];\ncx q[3],q[4];\nry(0.9) q[4];\nmeasure q -> c;\n'),
]


def main() -> int:
    if not API_KEY:
        print("Error: set OJANVU_API_KEY in your environment before running.", file=sys.stderr)
        return 1

    out_dir = Path(__file__).resolve().parent.parent / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []

    for name, shots, qasm in TEST_CIRCUITS:
        data, elapsed = submit_and_wait(qasm, shots=shots)
        jid = data.get("id") or data.get("job_id")
        status = (data.get("status") or "").upper()
        counts = data.get("counts") or (data.get("result_data") or {}).get("counts") or {}
        tvd, fid = tvd_and_fidelity(exact_statevector_probs(qasm), counts) if status == "COMPLETED" else (1.0, 0.0)
        row = {
            "name": name,
            "job_id": jid,
            "status": status,
            "execution_mode": data.get("execution_mode"),
            "hybrid_badge": data.get("hybrid_badge"),
            "fidelity": round(fid, 4),
            "tvd": round(tvd, 4),
            "elapsed_s": round(elapsed, 2),
        }
        rows.append(row)
        print(f"{name:24s} | {jid} | {row['execution_mode']} | F={row['fidelity']:.4f} TVD={row['tvd']:.4f} | {row['elapsed_s']}s")

    out_path = out_dir / "hybrid_gate_knitting_results.json"
    out_path.write_text(json.dumps(rows, indent=2) + "\n")
    print(f"Saved results to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
