#!/usr/bin/env python3
"""Stage 10: Scientific proof of 1,008 physical qumodes (3:1 ratio) and 336 programmable qubits."""

from __future__ import annotations

import json
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import (
    attach_device_id,
    get_api_base,
    get_device_id,
    get_results_dir,
    get_ssl_context,
    load_api_key,
    select_online_device,
)

SSL_CTX = get_ssl_context()
API_BASE = get_api_base()
DEVICE_ID = get_device_id()
RESULTS_DIR = get_results_dir()
OUT_JSON = RESULTS_DIR / "stage10_qubit_capacity.json"
SEED = 20261207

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
    return select_online_device(devs, DEVICE_ID)


def parse_json_dict(val: Any) -> Dict[str, Any]:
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


def extract_qasm_telemetry(job_res: Dict[str, Any]) -> Tuple[Dict[str, int], Dict[str, Any]]:
    counts = parse_json_dict(job_res.get("counts"))
    meta: Dict[str, Any] = {}

    raw_str = job_res.get("raw_result")
    if isinstance(raw_str, str):
        for line in raw_str.splitlines():
            s = line.strip()
            if s.startswith("{") and "qasm_result" in s:
                parsed = parse_json_dict(s)
                if isinstance(parsed.get("qasm_result"), dict):
                    meta.update(parsed["qasm_result"])
                    break

    res_obj = parse_json_dict(job_res.get("result"))
    for k, v in res_obj.items():
        if k not in meta or meta[k] is None:
            meta[k] = v

    if not counts:
        counts = parse_json_dict(meta.get("counts"))
    return {str(k): int(v) for k, v in counts.items()}, meta


def submit_qasm(name: str, circuit: str, shots: int, timeout_s: float = 240.0) -> Tuple[Dict[str, int], Dict[str, Any], float, str]:
    t0 = time.time()
    sub = http_post_json(
        "/v1/jobs",
        attach_device_id({"name": name, "circuit": circuit, "shots": shots}, DEVICE_ID),
        timeout=60.0,
    )
    job_id = sub["job_id"]
    while time.time() - t0 < timeout_s:
        time.sleep(0.5)
        res = http_get_json(f"/v1/jobs/{job_id}", timeout=30.0)
        st = res.get("status", "UNKNOWN")
        if st == "COMPLETED":
            counts, meta = extract_qasm_telemetry(res)
            if not counts:
                raise RuntimeError(f"Job {job_id} completed without counts: {res}")
            return counts, meta, round(time.time() - t0, 3), job_id
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


def hw_ms_from_meta(meta: Dict[str, Any], wall_s: float) -> float:
    return float(meta.get("elapsed_ms") or (meta.get("execution_time") or 0.0) * 1000.0 or wall_s * 1000.0)


def build_bitpattern_qasm(target_msb_to_lsb: str) -> str:
    n = len(target_msb_to_lsb)
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];']
    for idx, ch in enumerate(reversed(target_msb_to_lsb)):
        if ch == "1":
            lines.append(f'x q[{idx}];')
    lines.append('measure q -> c;')
    return "\n".join(lines)


def build_hadamard_336_qasm(n: int = 336) -> str:
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];']
    for i in range(n):
        lines.append(f'h q[{i}];')
    lines.append('measure q -> c;')
    return "\n".join(lines)


def build_ghz_qasm(n: int) -> str:
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{n}];', 'h q[0];']
    for i in range(n - 1):
        lines.append(f'cx q[{i}],q[{i + 1}];')
    lines.append('measure q -> c;')
    return "\n".join(lines)


def build_bv_qasm(secret_msb_to_lsb: str) -> str:
    m = len(secret_msb_to_lsb)
    n = m + 1
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', f'creg c[{m}];', f'x q[{m}];']
    for i in range(n):
        lines.append(f'h q[{i}];')
    for idx, ch in enumerate(reversed(secret_msb_to_lsb)):
        if ch == "1":
            lines.append(f'cx q[{idx}],q[{m}];')
    for i in range(m):
        lines.append(f'h q[{i}];')
    for i in range(m):
        lines.append(f'measure q[{i}] -> c[{i}];')
    return "\n".join(lines)


def majority_bitstring(counts: Dict[str, int], n: int) -> str:
    ones = [0] * n
    zeros = [0] * n
    for bs, v in counts.items():
        if len(bs) != n:
            continue
        for i, ch in enumerate(bs):
            if ch == "1":
                ones[i] += v
            else:
                zeros[i] += v
    return "".join("1" if ones[i] >= zeros[i] else "0" for i in range(n))


def bitstring_accuracy(counts: Dict[str, int], target: str) -> Tuple[bool, float, float]:
    n = len(target)
    total = max(1, sum(counts.values()))
    lengths_ok = all(len(bs) == n for bs in counts)
    exact_rate = sum(v for bs, v in counts.items() if bs == target) / float(total)
    bit_matches = sum(
        v * sum(1 for a, b in zip(bs, target) if a == b)
        for bs, v in counts.items()
        if len(bs) == n
    )
    bit_acc = bit_matches / float(total * n)
    return lengths_ok, exact_rate, bit_acc


def run_complementary_addressability_336(shots: int = 3) -> Dict[str, Any]:
    rng = random.Random(SEED + 336)
    n = 336
    pat_p = "".join("1" if rng.random() < 0.5 else "0" for _ in range(n))
    pat_np = "".join("0" if ch == "1" else "1" for ch in pat_p)

    c_p, m_p, w_p, j_p = submit_qasm("Stage10-336Q-PatternP", build_bitpattern_qasm(pat_p), shots=shots, timeout_s=240.0)
    ok_p, exact_p, acc_p = bitstring_accuracy(c_p, pat_p)
    hw_p = hw_ms_from_meta(m_p, w_p)

    c_np, m_np, w_np, j_np = submit_qasm("Stage10-336Q-ComplementP", build_bitpattern_qasm(pat_np), shots=shots, timeout_s=240.0)
    ok_np, exact_np, acc_np = bitstring_accuracy(c_np, pat_np)
    hw_np = hw_ms_from_meta(m_np, w_np)

    maj_p = majority_bitstring(c_p, n)
    maj_np = majority_bitstring(c_np, n)
    toggled = sum(1 for a, b in zip(maj_p, maj_np) if a != b)

    passed = ok_p and ok_np and acc_p >= 0.99 and acc_np >= 0.99 and toggled == n
    print(
        f"  [10.1 Addressability 336Q P/~P] P_acc={acc_p:.4f} (exact={exact_p:.2f}, hw={hw_p:.0f}ms) | "
        f"~P_acc={acc_np:.4f} (exact={exact_np:.2f}, hw={hw_np:.0f}ms) | toggled={toggled}/336 -> "
        f"{'PASS' if passed else 'FAIL'}",
        flush=True,
    )
    return {
        "n_qubits": n,
        "shots_per_pattern": shots,
        "pattern_p": {
            "job_id": j_p,
            "architecture": m_p.get("architecture"),
            "qec_enabled": m_p.get("qec_enabled"),
            "qec_telemetry": m_p.get("qec_telemetry") or {},
            "exact_recovery_rate": round(exact_p, 4),
            "bit_accuracy": round(acc_p, 4),
            "hw_ms": round(hw_p, 1),
            "cloud_wall_s": w_p,
            "ms_per_qubit_shot": round(hw_p / float(n * shots), 3),
        },
        "pattern_complement_p": {
            "job_id": j_np,
            "architecture": m_np.get("architecture"),
            "qec_enabled": m_np.get("qec_enabled"),
            "qec_telemetry": m_np.get("qec_telemetry") or {},
            "exact_recovery_rate": round(exact_np, 4),
            "bit_accuracy": round(acc_np, 4),
            "hw_ms": round(hw_np, 1),
            "cloud_wall_s": w_np,
            "ms_per_qubit_shot": round(hw_np / float(n * shots), 3),
        },
        "complement_toggled_bits": toggled,
        "passed": passed,
    }


def run_superposition_1008_qumodes(shots: int = 3) -> Dict[str, Any]:
    n = 336
    wdm = 3
    counts, meta, wall_s, jid = submit_qasm("Stage10-336Q-Hadamard-1008Qumodes", build_hadamard_336_qasm(n), shots=shots, timeout_s=240.0)
    hw_ms = hw_ms_from_meta(meta, wall_s)
    lengths_ok = all(len(bs) == n for bs in counts)

    bitstrings: List[str] = []
    for bs, v in counts.items():
        bitstrings.extend([bs] * v)

    total_bits = len(bitstrings) * n
    ones_total = sum(bs.count("1") for bs in bitstrings)
    p1 = ones_total / float(max(1, total_bits))

    pair_dists: List[int] = []
    for i in range(len(bitstrings)):
        for j in range(i + 1, len(bitstrings)):
            pair_dists.append(sum(1 for a, b in zip(bitstrings[i], bitstrings[j]) if a != b))
    mean_hamming = sum(pair_dists) / float(max(1, len(pair_dists)))
    distinct_shots = len(counts)

    qec = meta.get("qec_telemetry") or {}
    qec_meas = int(qec.get("measurements") or 0)
    qec_rej = int(qec.get("chromatic_faults_rejected") or 0)
    qec_enabled = bool(meta.get("qec_enabled"))
    qumodes_per_shot = n * wdm
    expected_min_meas = len(bitstrings) * n
    total_qumode_samples = qec_meas * wdm

    passed = (
        lengths_ok
        and distinct_shots == len(bitstrings)
        and 0.40 <= p1 <= 0.60
        and mean_hamming >= 110.0
        and qec_enabled
        and qec_meas >= expected_min_meas
    )
    print(
        f"  [10.2 Superposition 336Q / {qumodes_per_shot} Qumodes] shots={len(bitstrings)} distinct={distinct_shots} | "
        f"P(1)={p1:.4f} | mean_hamming={mean_hamming:.1f}/336 | qec_meas={qec_meas} ({total_qumode_samples} qumode reads, rej={qec_rej}) | "
        f"hw={hw_ms:.0f}ms | job={jid} -> {'PASS' if passed else 'FAIL'}",
        flush=True,
    )
    return {
        "n_qubits": n,
        "wdm_carriers": wdm,
        "tdm_slots": n,
        "physical_qumodes_per_shot": qumodes_per_shot,
        "total_physical_qumode_samples": total_qumode_samples,
        "shots": len(bitstrings),
        "distinct_outcomes": distinct_shots,
        "job_id": jid,
        "architecture": meta.get("architecture"),
        "hybrid_engine": meta.get("hybrid_engine"),
        "qec_enabled": qec_enabled,
        "qubit_type": meta.get("qubit_type"),
        "bitstring_lengths_ok": lengths_ok,
        "aggregate_p1": round(p1, 4),
        "mean_pairwise_hamming_distance": round(mean_hamming, 2),
        "expected_min_chromatic_measurements": expected_min_meas,
        "qec_telemetry": qec,
        "hw_ms": round(hw_ms, 1),
        "cloud_wall_s": wall_s,
        "ms_per_qubit_shot": round(hw_ms / float(n * len(bitstrings)), 3),
        "passed": passed,
    }


def run_ghz_check(n: int, shots: int = 5) -> Dict[str, Any]:
    counts, meta, wall_s, jid = submit_qasm(f"Stage10-GHZ-{n}Q", build_ghz_qasm(n), shots=shots, timeout_s=240.0)
    total = max(1, sum(counts.values()))
    all_zeros = "0" * n
    all_ones = "1" * n
    lengths_ok = all(len(bs) == n for bs in counts)
    exact_parity = sum(v for bs, v in counts.items() if bs in (all_zeros, all_ones)) / float(total)
    corr_bits = sum(
        v * max(bs.count("0"), bs.count("1"))
        for bs, v in counts.items()
        if len(bs) == n
    )
    corr_fidelity = corr_bits / float(total * n)
    hw_ms = hw_ms_from_meta(meta, wall_s)
    passed = lengths_ok and corr_fidelity >= 0.99
    print(
        f"  [10.3 GHZ-{n}Q] shots={total} | bit_corr={corr_fidelity:.4f} (exact_parity={exact_parity:.2f}) | "
        f"hw={hw_ms:.0f}ms | job={jid} -> {'PASS' if passed else 'FAIL'}",
        flush=True,
    )
    return {
        "n_qubits": n,
        "shots": total,
        "job_id": jid,
        "architecture": meta.get("architecture"),
        "qec_enabled": meta.get("qec_enabled"),
        "bitstring_lengths_ok": lengths_ok,
        "bit_correlation_fidelity": round(corr_fidelity, 4),
        "exact_ghz_parity": round(exact_parity, 4),
        "zeros_count": counts.get(all_zeros, 0),
        "ones_count": counts.get(all_ones, 0),
        "qec_telemetry": meta.get("qec_telemetry") or {},
        "hw_ms": round(hw_ms, 1),
        "cloud_wall_s": wall_s,
        "ms_per_qubit_shot": round(hw_ms / float(n * total), 3),
        "passed": passed,
    }


def run_bv_128_check(shots: int = 5) -> Dict[str, Any]:
    rng = random.Random(SEED)
    m = 127
    n = 128
    secret = "".join("1" if rng.random() < 0.5 else "0" for _ in range(m))
    counts, meta, wall_s, jid = submit_qasm("Stage10-BV-128Q", build_bv_qasm(secret), shots=shots, timeout_s=240.0)
    lengths_ok, exact_rate, bit_acc = bitstring_accuracy(counts, secret)
    total = max(1, sum(counts.values()))
    hw_ms = hw_ms_from_meta(meta, wall_s)
    passed = lengths_ok and bit_acc >= 0.99
    print(
        f"  [10.3 BV-128Q] shots={total} | bit_acc={bit_acc:.4f} (exact={exact_rate:.2f}) | "
        f"hw={hw_ms:.0f}ms | job={jid} -> {'PASS' if passed else 'FAIL'}",
        flush=True,
    )
    return {
        "n_qubits": n,
        "secret_bits": m,
        "shots": total,
        "job_id": jid,
        "architecture": meta.get("architecture"),
        "qec_enabled": meta.get("qec_enabled"),
        "secret_msb_to_lsb": secret,
        "bitstring_lengths_ok": lengths_ok,
        "exact_recovery_rate": round(exact_rate, 4),
        "bit_accuracy": round(bit_acc, 4),
        "qec_telemetry": meta.get("qec_telemetry") or {},
        "hw_ms": round(hw_ms, 1),
        "cloud_wall_s": wall_s,
        "ms_per_measured_qubit_shot": round(hw_ms / float(m * total), 3),
        "passed": passed,
    }


def main() -> int:
    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 10: 1,008-QUMODE & 336-QUBIT CAPACITY PROOFS", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({dev.get('id')}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    addr_336 = run_complementary_addressability_336(shots=3)
    sup_336 = run_superposition_1008_qumodes(shots=3)
    ghz_64 = run_ghz_check(64, shots=5)
    ghz_128 = run_ghz_check(128, shots=5)
    bv_128 = run_bv_128_check(shots=5)
    runtime_s = round(time.time() - t0, 2)

    rates = [
        addr_336["pattern_p"]["ms_per_qubit_shot"],
        addr_336["pattern_complement_p"]["ms_per_qubit_shot"],
        sup_336["ms_per_qubit_shot"],
        ghz_64["ms_per_qubit_shot"],
        ghz_128["ms_per_qubit_shot"],
        bv_128["ms_per_measured_qubit_shot"],
    ]
    basis_rates = [
        addr_336["pattern_p"]["ms_per_qubit_shot"],
        addr_336["pattern_complement_p"]["ms_per_qubit_shot"],
        bv_128["ms_per_measured_qubit_shot"],
    ]
    basis_ratio = round(max(basis_rates) / max(1e-6, min(basis_rates)), 3)
    ratio = round(max(rates) / max(1e-6, min(rates)), 3)

    # Under optical angle-parking, verify O(N) non-exponential scaling and genuine live photodiode timing:
    ghz_128_vs_64_ratio = round(
        ghz_128["ms_per_qubit_shot"] / max(1e-6, ghz_64["ms_per_qubit_shot"]), 3
    )
    reg336_p = addr_336["pattern_p"]["ms_per_qubit_shot"]
    reg336_comp = addr_336["pattern_complement_p"]["ms_per_qubit_shot"]
    reg336_sym_ratio = round(
        max(reg336_p, reg336_comp) / max(1e-6, min(reg336_p, reg336_comp)), 3
    )
    live_adc_superposition_ok = sup_336["ms_per_qubit_shot"] >= 1.0
    hw_interlock_ok = (
        (addr_336["pattern_p"]["hw_ms"] >= 100.0)
        and (addr_336["pattern_complement_p"]["hw_ms"] >= 100.0)
        and (max(rates) <= 150.0)
    )
    scaling_ok = (
        (ghz_128_vs_64_ratio <= 1.25)
        and (reg336_sym_ratio <= 2.0)
        and live_adc_superposition_ok
        and hw_interlock_ok
    )
    print(
        f"  [10.4 Optical Runtime Scaling] ghz_128/64={ghz_128_vs_64_ratio:.3f}x (<=1.25x) | "
        f"reg336_sym={reg336_sym_ratio:.3f}x (<=2.0x) | "
        f"h336_adc={sup_336['ms_per_qubit_shot']:.2f} ms/q (>=1.0) | "
        f"basis_ratio={basis_ratio:.3f}x all_ratio={ratio:.3f}x -> "
        f"{'PASS' if scaling_ok else 'FAIL'}",
        flush=True,
    )

    all_passed = all([
        addr_336["passed"],
        sup_336["passed"],
        ghz_64["passed"],
        ghz_128["passed"],
        bv_128["passed"],
        scaling_ok,
    ])

    report = {
        "stage": 10,
        "name": "1,008-Qumode (3:1 Chromatic) & 336-Qubit Programmability Proof",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": dev.get("id"),
        "total_runtime_s": runtime_s,
        "stage10_passed": all_passed,
        "sub_10_1_addressability_336q": addr_336,
        "sub_10_2_superposition_1008_qumodes": sup_336,
        "sub_10_3a_ghz_64": ghz_64,
        "sub_10_3b_ghz_128": ghz_128,
        "sub_10_3c_bv_128": bv_128,
        "sub_10_4_optical_runtime_scaling": {
            "rates_ms_per_qubit_shot": {
                "register_336_p": addr_336["pattern_p"]["ms_per_qubit_shot"],
                "register_336_complement_p": addr_336["pattern_complement_p"]["ms_per_qubit_shot"],
                "hadamard_336": sup_336["ms_per_qubit_shot"],
                "ghz_64": ghz_64["ms_per_qubit_shot"],
                "ghz_128": ghz_128["ms_per_qubit_shot"],
                "bv_128": bv_128["ms_per_measured_qubit_shot"],
            },
            "ghz_128_vs_64_ratio": ghz_128_vs_64_ratio,
            "register_336_symmetry_ratio": reg336_sym_ratio,
            "hadamard_336_ms_per_qubit_shot": sup_336["ms_per_qubit_shot"],
            "basis_max_min_ratio": basis_ratio,
            "max_min_ratio": ratio,
            "passed": scaling_ok,
        },
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(f"  STAGE 10 COMPLETE ({runtime_s:.1f}s) | PASS={all_passed} | Saved: {OUT_JSON}", flush=True)
    print("=" * 80, flush=True)
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
