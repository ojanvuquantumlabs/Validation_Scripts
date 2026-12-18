#!/usr/bin/env python3
"""Stage 2: Optical SPAM confusion matrix, 13-point Born sweep, and NIST SP 800-90B/22 RNG checks."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.special import erfc, gammaincc


REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from lib.config import get_api_base, get_device_id, get_external_dir, get_results_dir, load_api_key, get_ssl_context, attach_device_id, select_online_device, http_json_request
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
DEVICE_ID = get_device_id()
TESTS_DIR = Path(__file__).resolve().parent
RESULTS_DIR = get_results_dir()
EA_CPP_DIR = get_external_dir() / "SP800-90B_EntropyAssessment" / "cpp"
EA_NON_IID_BIN = EA_CPP_DIR / "ea_non_iid"
EA_IID_BIN = EA_CPP_DIR / "ea_iid"
OUT_JSON = RESULTS_DIR / "stage2_optics_spam_rng.json"

API_KEY = load_api_key()


def http_get_json(path: str, timeout: float = 20.0) -> Any:
    return http_json_request("GET", f"{API_BASE}{path}", API_KEY, SSL_CTX, timeout=timeout)


def http_post_json(path: str, payload: Dict[str, Any], timeout: float = 40.0) -> Any:
    return http_json_request("POST", f"{API_BASE}{path}", API_KEY, SSL_CTX, payload=payload, timeout=timeout)


def verify_device_online() -> Dict[str, Any]:
    devs = http_get_json("/v1/devices").get("devices", [])
    return select_online_device(devs, DEVICE_ID)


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


def submit_qasm(name: str, circuit: str, shots: int, timeout_s: float = 180.0) -> Tuple[Dict[str, int], Dict[str, Any], float, str]:
    t0 = time.time()
    sub = http_post_json(
        "/v1/jobs",
        attach_device_id({"name": name, "circuit": circuit, "shots": shots}, DEVICE_ID),
        timeout=40.0,
    )
    job_id = sub["job_id"]
    while time.time() - t0 < timeout_s:
        time.sleep(0.5)
        res = http_get_json(f"/v1/jobs/{job_id}", timeout=20.0)
        st = res.get("status", "UNKNOWN")
        if st == "COMPLETED":
            wall_s = round(time.time() - t0, 3)
            counts, qasm_res = extract_qasm_telemetry(res)
            if not counts:
                raise RuntimeError(f"Job {job_id} ({name}) returned empty counts: {res}")
            arch_val = qasm_res.get("architecture")
            if arch_val not in (None, "") and ("mock" in str(arch_val).lower() or "sim" in str(arch_val).lower()):
                raise RuntimeError(
                    f"Job {job_id} ({name}) architecture={qasm_res.get('architecture')} invalid"
                )
            return counts, qasm_res, wall_s, job_id
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


def run_2_1_spam() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [2.1] SPAM CONFUSION MATRIX (SPAM-0 & SPAM-1, 200 SHOTS EACH)", flush=True)
    print("-" * 80, flush=True)

    c0_qasm = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nmeasure q[0] -> c[0];'
    c1_qasm = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nx q[0];\nmeasure q[0] -> c[0];'

    cnt0, q0, wall0, jid0 = submit_qasm("Stage2-SPAM-0", c0_qasm, shots=200, timeout_s=180.0)
    tot0 = sum(cnt0.values())
    p0_0 = cnt0.get("0", 0) / tot0
    p1_0 = cnt0.get("1", 0) / tot0
    print(f"  [SPAM-0] job={jid0} | P(0|0)={p0_0:.4f}, P(1|0)={p1_0:.4f} | counts={cnt0} | {wall0:.2f}s", flush=True)

    cnt1, q1, wall1, jid1 = submit_qasm("Stage2-SPAM-1", c1_qasm, shots=200, timeout_s=180.0)
    tot1 = sum(cnt1.values())
    p1_1 = cnt1.get("1", 0) / tot1
    p0_1 = cnt1.get("0", 0) / tot1
    print(f"  [SPAM-1] job={jid1} | P(1|1)={p1_1:.4f}, P(0|1)={p0_1:.4f} | counts={cnt1} | {wall1:.2f}s", flush=True)

    f_ro = 0.5 * (p0_0 + p1_1)
    readout_err = 1.0 - f_ro
    asym = abs(p0_0 - p1_1)
    print(f"  --> Assignment Fidelity F_RO = {f_ro:.4f} | Readout Error = {readout_err:.4f} | Asym = {asym:.4f}", flush=True)

    return {
        "shots_per_state": 200,
        "spam_0": {"job_id": jid0, "counts": cnt0, "p0_given_0": round(p0_0, 6), "p1_given_0": round(p1_0, 6), "qec_telemetry": q0.get("qec_telemetry"), "wall_s": wall0},
        "spam_1": {"job_id": jid1, "counts": cnt1, "p1_given_1": round(p1_1, 6), "p0_given_1": round(p0_1, 6), "qec_telemetry": q1.get("qec_telemetry"), "wall_s": wall1},
        "confusion_matrix": [[round(p0_0, 6), round(p1_0, 6)], [round(p0_1, 6), round(p1_1, 6)]],
        "assignment_fidelity_f_ro": round(f_ro, 6),
        "readout_error": round(readout_err, 6),
        "asymmetry": round(asym, 6),
    }


def run_2_2_born_sweep() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [2.2] 13-POINT BORN-RULE / MALUS SWEEP (0..180 DEG, 15 DEG STEPS, 60 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    angles_deg = list(range(0, 181, 15))
    points = []
    meas_y = []
    ideal_y = []
    total_rej = 0

    for deg in angles_deg:
        rad = math.radians(deg)
        qasm = f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nry({rad:.6f}) q[0];\nmeasure q[0] -> c[0];'
        cnt, qres, wall_s, jid = submit_qasm(f"Stage2-Born-{deg}deg", qasm, shots=60, timeout_s=120.0)
        tot = sum(cnt.values())
        p1 = cnt.get("1", 0) / tot
        ideal = math.sin(rad / 2.0) ** 2
        bias = p1 - ideal
        tel = qres.get("qec_telemetry") or {}
        rej = int(tel.get("chromatic_faults_rejected") or 0)
        total_rej += rej
        meas_y.append(p1)
        ideal_y.append(ideal)
        points.append({
            "angle_deg": deg,
            "job_id": jid,
            "counts": cnt,
            "p1_measured": round(p1, 6),
            "p1_ideal": round(ideal, 6),
            "signed_bias": round(bias, 6),
            "abs_err": round(abs(bias), 6),
            "chromatic_faults_rejected": rej,
            "mean_abs_delta_q": tel.get("mean_abs_delta_q"),
            "hw_ms": qres.get("elapsed_ms"),
            "wall_s": wall_s,
        })
        print(
            f"  [Born {deg:3d} deg] P(1)={p1:.3f} (ideal={ideal:.3f}, bias={bias:+.3f}) | "
            f"rej={rej:3d} | hw={qres.get('elapsed_ms')}ms | {wall_s:.2f}s",
            flush=True,
        )

    y = np.array(meas_y, dtype=float)
    yhat = np.array(ideal_y, dtype=float)
    ss_res = float(np.sum((y - yhat) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    rmse = float(math.sqrt(ss_res / len(y)))
    mae = float(np.mean(np.abs(y - yhat)))
    mean_bias = float(np.mean(y - yhat))
    max_abs = float(np.max(np.abs(y - yhat)))
    print(
        f"  --> Born Summary: R^2={r2:.5f} | RMSE={rmse:.5f} | MAE={mae:.5f} | "
        f"MaxErr={max_abs:.4f} | Total Chromatic Rejected={total_rej}",
        flush=True,
    )

    return {
        "angles_deg": angles_deg,
        "shots_per_point": 60,
        "r2": round(r2, 6),
        "rmse": round(rmse, 6),
        "mae": round(mae, 6),
        "mean_signed_bias": round(mean_bias, 6),
        "max_abs_err": round(max_abs, 6),
        "total_chromatic_faults_rejected": total_rej,
        "points": points,
    }


def run_2_3_capture_hadamard_bits() -> Tuple[List[int], Dict[str, Any]]:
    print("\n" + "-" * 80, flush=True)
    print("  [2.3] CHRONOLOGICAL RAW OPTICAL HADAMARD CAPTURE (16 x 128Q @ 1 SHOT = 2,048 BITS)", flush=True)
    print("-" * 80, flush=True)

    qasm = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[128];\ncreg c[128];\nh q;\nmeasure q -> c;'
    raw_bits: List[int] = []
    jobs = []
    tot_meas = 0
    tot_rej = 0
    tot_voro = 0

    for blk in range(16):
        cnt, qres, wall_s, jid = submit_qasm(f"Stage2-QRNG-128Q-B{blk+1:02d}", qasm, shots=1, timeout_s=180.0)
        if len(cnt) != 1 or sum(cnt.values()) != 1:
            raise RuntimeError(f"Expected single 1-shot outcome for block {blk+1}, got {cnt}")
        bitstr = next(iter(cnt.keys()))
        if len(bitstr) != 128:
            raise RuntimeError(f"Expected 128-bit outcome, got length {len(bitstr)}: {bitstr}")
        # Firmware formats MSB..LSB: c[127]..c[0]; reverse to recover physical measurement order q[0]..q[127]
        chrono = [1 if ch == "1" else 0 for ch in bitstr[::-1]]
        raw_bits.extend(chrono)
        ones = sum(chrono)
        tel = qres.get("qec_telemetry") or {}
        tot_meas += int(tel.get("measurements") or 0)
        tot_rej += int(tel.get("chromatic_faults_rejected") or 0)
        tot_voro += int(tel.get("gkp_syndromes_in_voronoi") or 0)
        jobs.append({
            "block": blk + 1,
            "job_id": jid,
            "ones": ones,
            "zeros": 128 - ones,
            "hw_ms": qres.get("elapsed_ms"),
            "wall_s": wall_s,
            "qec_telemetry": tel,
        })
        print(
            f"  [Block {blk+1:2d}/16] job={jid} | ones={ones:3d}/128 ({ones/128:.3f}) | "
            f"rej={tel.get('chromatic_faults_rejected', 0)} | hw={qres.get('elapsed_ms')}ms | {wall_s:.2f}s",
            flush=True,
        )

    assert len(raw_bits) == 2048
    p1_overall = sum(raw_bits) / len(raw_bits)
    vn_bits = []
    for k in range(0, len(raw_bits) - 1, 2):
        b0, b1 = raw_bits[k], raw_bits[k + 1]
        if b0 == 0 and b1 == 1:
            vn_bits.append(0)
        elif b0 == 1 and b1 == 0:
            vn_bits.append(1)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    raw_1b_path = RESULTS_DIR / "stage2_raw_optical_2048bits_1byte_per_bit.bin"
    raw_packed_path = RESULTS_DIR / "stage2_raw_optical_2048bits_packed.bin"
    vn_1b_path = RESULTS_DIR / "stage2_vn_debiased_bits.bin"

    raw_1b_path.write_bytes(bytes(raw_bits))
    packed = bytearray()
    for i in range(0, len(raw_bits), 8):
        byte_val = 0
        for j in range(8):
            byte_val = (byte_val << 1) | raw_bits[i + j]
        packed.append(byte_val)
    raw_packed_path.write_bytes(bytes(packed))
    vn_1b_path.write_bytes(bytes(vn_bits))

    print(
        f"  --> Captured 2,048 raw optical bits: P(1)={p1_overall:.4f} ({sum(raw_bits)}/2048) | "
        f"VN debiased={len(vn_bits)} bits (P(1)={sum(vn_bits)/max(1,len(vn_bits)):.4f})",
        flush=True,
    )

    meta = {
        "n_raw_bits": len(raw_bits),
        "raw_ones": sum(raw_bits),
        "raw_p1": round(p1_overall, 6),
        "n_vn_bits": len(vn_bits),
        "vn_ones": sum(vn_bits),
        "vn_p1": round(sum(vn_bits) / max(1, len(vn_bits)), 6),
        "raw_1byte_per_bit_file": str(raw_1b_path),
        "raw_packed_file": str(raw_packed_path),
        "vn_1byte_per_bit_file": str(vn_1b_path),
        "aggregate_qec_telemetry": {
            "total_measurements": tot_meas,
            "chromatic_faults_rejected": tot_rej,
            "gkp_syndromes_in_voronoi": tot_voro,
        },
        "blocks": jobs,
    }
    meta["_vn_bits"] = vn_bits
    return raw_bits, meta


# NIST SP 800-22 STATISTICAL TEST SUITE
def sp800_22_monobit(bits: List[int]) -> Dict[str, Any]:
    n = len(bits)
    s_n = sum(1 if b else -1 for b in bits)
    s_obs = abs(s_n) / math.sqrt(n)
    p = float(erfc(s_obs / math.sqrt(2.0)))
    return {"test": "Monobit Frequency", "p_value": round(p, 6), "pass_0_01": p >= 0.01, "ones_frac": round(sum(bits) / n, 5)}


def sp800_22_block_frequency(bits: List[int], M: int) -> Dict[str, Any]:
    n = len(bits)
    N = n // M
    chi2 = 0.0
    for i in range(N):
        pi = sum(bits[i * M : (i + 1) * M]) / float(M)
        chi2 += 4.0 * M * ((pi - 0.5) ** 2)
    p = float(gammaincc(N / 2.0, chi2 / 2.0))
    return {"test": f"Block Frequency (M={M})", "blocks": N, "p_value": round(p, 6), "pass_0_01": p >= 0.01}


def sp800_22_runs(bits: List[int]) -> Dict[str, Any]:
    n = len(bits)
    pi = sum(bits) / float(n)
    tau = 2.0 / math.sqrt(n)
    if abs(pi - 0.5) >= tau:
        return {"test": "Runs", "p_value": 0.0, "pass_0_01": False, "note": f"|pi-0.5|={abs(pi-0.5):.4f} >= tau={tau:.4f}"}
    v_obs = 1 + sum(1 for i in range(n - 1) if bits[i] != bits[i + 1])
    num = abs(v_obs - 2.0 * n * pi * (1.0 - pi))
    den = 2.0 * math.sqrt(2.0 * n) * pi * (1.0 - pi)
    p = float(erfc(num / den))
    return {"test": "Runs", "v_obs": v_obs, "p_value": round(p, 6), "pass_0_01": p >= 0.01}


def sp800_22_longest_run_of_ones_m8(bits: List[int]) -> Dict[str, Any]:
    # NIST SP 800-22 Section 2.4 table for M=8, K=3
    M = 8
    N = len(bits) // M
    v = [0, 0, 0, 0]
    for i in range(N):
        blk = bits[i * M : (i + 1) * M]
        best = 0
        cur = 0
        for b in blk:
            cur = cur + 1 if b == 1 else 0
            if cur > best:
                best = cur
        if best <= 1:
            v[0] += 1
        elif best == 2:
            v[1] += 1
        elif best == 3:
            v[2] += 1
        else:
            v[3] += 1
    pis = [0.2148, 0.3672, 0.2305, 0.1875]
    chi2 = sum(((v[i] - N * pis[i]) ** 2) / (N * pis[i]) for i in range(4))
    p = float(gammaincc(3.0 / 2.0, chi2 / 2.0))
    return {"test": "Longest Run of Ones (M=8)", "bins": v, "p_value": round(p, 6), "pass_0_01": p >= 0.01}


def sp800_22_dft(bits: List[int]) -> Dict[str, Any]:
    n = len(bits)
    x = np.array([1.0 if b else -1.0 for b in bits], dtype=float)
    s = np.fft.fft(x)
    mags = np.abs(s[: n // 2])
    T = math.sqrt(math.log(1.0 / 0.05) * n)
    N0 = 0.95 * n / 2.0
    N1 = int(np.sum(mags < T))
    d = (N1 - N0) / math.sqrt(n * 0.95 * 0.05 / 4.0)
    p = float(erfc(abs(d) / math.sqrt(2.0)))
    return {"test": "DFT (Spectral)", "N1": N1, "N0": round(N0, 1), "p_value": round(p, 6), "pass_0_01": p >= 0.01}


def sp800_22_cumsum(bits: List[int], forward: bool = True) -> Dict[str, Any]:
    n = len(bits)
    seq = [1 if b else -1 for b in bits]
    if not forward:
        seq = list(reversed(seq))
    s = 0
    z = 0
    for val in seq:
        s += val
        if abs(s) > z:
            z = abs(s)
    if z == 0:
        return {"test": f"Cumulative Sums ({'Fwd' if forward else 'Rev'})", "z": 0, "p_value": 1.0, "pass_0_01": True}

    from math import floor, ceil
    def norm_cdf(u: float) -> float:
        return 0.5 * (1.0 + math.erf(u / math.sqrt(2.0)))

    s1 = 0.0
    k_start = int(floor((-n / z + 1) / 4.0))
    k_end = int(floor((n / z - 1) / 4.0))
    for k in range(k_start, k_end + 1):
        s1 += norm_cdf((4 * k + 1) * z / math.sqrt(n)) - norm_cdf((4 * k - 1) * z / math.sqrt(n))

    s2 = 0.0
    k2_start = int(floor((-n / z - 3) / 4.0))
    k2_end = int(floor((n / z - 1) / 4.0))
    for k in range(k2_start, k2_end + 1):
        s2 += norm_cdf((4 * k + 3) * z / math.sqrt(n)) - norm_cdf((4 * k + 1) * z / math.sqrt(n))

    p = max(0.0, min(1.0, 1.0 - s1 + s2))
    return {"test": f"Cumulative Sums ({'Fwd' if forward else 'Rev'})", "z": z, "p_value": round(p, 6), "pass_0_01": p >= 0.01}


def _psi2(bits: List[int], m: int) -> float:
    if m <= 0:
        return 0.0
    n = len(bits)
    ext = bits + bits[: m - 1]
    counts: Dict[Tuple[int, ...], int] = {}
    for i in range(n):
        pat = tuple(ext[i : i + m])
        counts[pat] = counts.get(pat, 0) + 1
    total = sum(c * c for c in counts.values())
    return ((2 ** m) / float(n)) * total - n


def sp800_22_serial_m2(bits: List[int]) -> List[Dict[str, Any]]:
    m = 2
    psi2_2 = _psi2(bits, 2)
    psi2_1 = _psi2(bits, 1)
    psi2_0 = 0.0
    del1 = psi2_2 - psi2_1
    del2 = psi2_2 - 2.0 * psi2_1 + psi2_0
    p1 = float(gammaincc(2 ** (m - 2), max(0.0, del1) / 2.0))
    p2 = float(gammaincc(2 ** (m - 3), max(0.0, del2) / 2.0))
    return [
        {"test": "Serial (m=2, p1)", "p_value": round(p1, 6), "pass_0_01": p1 >= 0.01},
        {"test": "Serial (m=2, p2)", "p_value": round(p2, 6), "pass_0_01": p2 >= 0.01},
    ]


def sp800_22_approx_entropy_m2(bits: List[int]) -> Dict[str, Any]:
    n = len(bits)
    m = 2
    def phi(mm: int) -> float:
        ext = bits + bits[: mm - 1]
        counts: Dict[Tuple[int, ...], int] = {}
        for i in range(n):
            pat = tuple(ext[i : i + mm])
            counts[pat] = counts.get(pat, 0) + 1
        return sum((c / float(n)) * math.log(c / float(n)) for c in counts.values())

    apen = phi(m) - phi(m + 1)
    chi2 = 2.0 * n * (math.log(2.0) - apen)
    p = float(gammaincc(2 ** (m - 1), max(0.0, chi2) / 2.0))
    return {"test": "Approximate Entropy (m=2)", "apen": round(apen, 6), "p_value": round(p, 6), "pass_0_01": p >= 0.01}


def run_sp800_22_suite(bits: List[int], block_M: int) -> Dict[str, Any]:
    results = [
        sp800_22_monobit(bits),
        sp800_22_block_frequency(bits, M=block_M),
        sp800_22_runs(bits),
        sp800_22_longest_run_of_ones_m8(bits),
        sp800_22_dft(bits),
        sp800_22_cumsum(bits, forward=True),
        sp800_22_cumsum(bits, forward=False),
        *sp800_22_serial_m2(bits),
        sp800_22_approx_entropy_m2(bits),
    ]
    passed_cnt = sum(1 for r in results if r["pass_0_01"])
    return {"n_bits": len(bits), "passed": passed_cnt, "total": len(results), "tests": results}


# NIST SP 800-90B HEALTH TESTS & C++ TOOL INVOCATION
def sp800_90b_health_tests(bits: List[int], h_est: float) -> Dict[str, Any]:
    # Repetition Count Test (RCT): C = 1 + ceil(-log2(alpha) / H), alpha = 2^-20 -> 20 / H
    h_safe = max(0.1, min(1.0, h_est))
    rct_cutoff = 1 + math.ceil(20.0 / h_safe)
    max_run = 0
    cur_run = 0
    prev = None
    for b in bits:
        cur_run = (cur_run + 1) if b == prev else 1
        prev = b
        if cur_run > max_run:
            max_run = cur_run
    rct_pass = max_run < rct_cutoff

    # Adaptive Proportion Test (APT): binary window W = 1024
    W = min(1024, len(bits))
    apt_max = 0
    apt_windows = []
    for start in range(0, len(bits) - W + 1, W):
        win = bits[start : start + W]
        target = win[0]
        cnt = sum(1 for b in win if b == target)
        apt_windows.append({"window_start": start, "target_symbol": target, "count": cnt, "W": W})
        if cnt > apt_max:
            apt_max = cnt
    # Binomial 99.9999% bound at p = 2^-H for comparison
    p_max = 2.0 ** (-h_safe)
    return {
        "rct": {"max_run_observed": max_run, "cutoff_C": rct_cutoff, "h_used": round(h_safe, 4), "pass": rct_pass},
        "apt": {"window_size": W, "max_symbol_count": apt_max, "p_max_bound": round(p_max, 4), "windows": apt_windows},
    }


def run_official_ea_non_iid(bin_path: Path, mode_flag: str = "-i") -> Dict[str, Any]:
    if not EA_NON_IID_BIN.exists():
        print(
            f"  [WARN] Official NIST ea_non_iid binary missing at {EA_NON_IID_BIN}; skipping C++ EA (run ./setup_benchmarks.sh to enable).",
            flush=True,
        )
        return {"skipped": True, "returncode": None, "estimates": {}}
    rel = os.path.relpath(bin_path, EA_CPP_DIR)
    proc = subprocess.run(
        [str(EA_NON_IID_BIN), mode_flag, "-a", "-v", rel, "1"],
        cwd=str(EA_CPP_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = proc.stdout + ("\n" + proc.stderr if proc.stderr.strip() else "")
    parsed: Dict[str, float] = {}
    patterns = {
        "most_common_value": r"Most Common Value Estimate\s*=\s*([+-]?\d+(?:\.\d+)?)\s*/\s*1 bit",
        "collision": r"Collision Test Estimate\s*=\s*([+-]?\d+(?:\.\d+)?)\s*/\s*1 bit",
        "markov": r"Markov Test Estimate\s*=\s*([+-]?\d+(?:\.\d+)?)\s*/\s*1 bit",
        "compression": r"Compression Test Estimate\s*=\s*([+-]?\d+(?:\.\d+)?)\s*/\s*1 bit",
        "t_tuple": r"T-Tuple Test Estimate\s*=\s*([+-]?\d+(?:\.\d+)?)\s*/\s*1 bit",
        "lrs": r"LRS Test Estimate\s*=\s*([+-]?\d+(?:\.\d+)?)\s*/\s*1 bit",
        "h_original": r"H_original:\s*([+-]?\d+(?:\.\d+)?)",
        "h_bitstring": r"H_bitstring:\s*([+-]?\d+(?:\.\d+)?)",
        "min_h": r"min\(H_original,\s*H_bitstring\):\s*([+-]?\d+(?:\.\d+)?)",
    }
    for key, pat in patterns.items():
        m = re.search(pat, out)
        if m:
            parsed[key] = float(m.group(1))
    return {"returncode": proc.returncode, "mode": mode_flag, "estimates": parsed, "raw_stdout": out.strip()}


def run_official_ea_iid(bin_path: Path, mode_flag: str = "-c") -> Dict[str, Any]:
    if not EA_IID_BIN.exists():
        return {"skipped": True}
    rel = os.path.relpath(bin_path, EA_CPP_DIR)
    proc = subprocess.run(
        [str(EA_IID_BIN), mode_flag, "-a", "-v", rel, "1"],
        cwd=str(EA_CPP_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = proc.stdout + ("\n" + proc.stderr if proc.stderr.strip() else "")
    m_h = re.search(r"(?:H_original|H_bitstring|min\(H_original,\s*H_bitstring\)):\s*([+-]?\d+(?:\.\d+)?)", out)
    return {
        "returncode": proc.returncode,
        "mode": mode_flag,
        "iid_passed": ("IID = True" in out or "Chi square tests: Passed" in out),
        "h_est": float(m_h.group(1)) if m_h else None,
        "raw_stdout": out.strip(),
    }


def run_2_5_full_qrng_1m() -> Dict[str, Any]:
    """Full-scale 1,000,000-bit /v1/qrng/raw + 131,072-bit pure /v1/qrng/seed NIST audit."""
    print("\n" + "-" * 80, flush=True)
    print("  [2.5] FULL-SCALE DEDICATED QRNG AUDIT (1,000,000 RAW BITS + 131,072 PURE SEED BITS)", flush=True)
    print("-" * 80, flush=True)

    raw_bits: List[int] = []
    raw_jobs: List[Dict[str, Any]] = []
    for b in range(25):
        payload = http_get_json("/v1/qrng/raw?samples=10000", timeout=60.0)
        res = payload.get("result") or payload
        jid = str(payload.get("job_id") or "")
        rct_ok = bool(res.get("rct_pass", True))
        apt_ok = bool(res.get("apt_pass", True))
        if not (rct_ok and apt_ok):
            raise RuntimeError(f"QRNG raw batch {b+1} failed 90B health test (rct={rct_ok}, apt={apt_ok}, job={jid})")
        hex_str = str(res.get("hex") or "")
        batch_bits: List[int] = []
        for ch in hex_str:
            v = int(ch, 16)
            batch_bits.extend([(v >> 3) & 1, (v >> 2) & 1, (v >> 1) & 1, v & 1])
        raw_bits.extend(batch_bits)
        raw_jobs.append({"batch": b + 1, "job_id": jid, "bits": len(batch_bits), "rct_pass": rct_ok, "apt_pass": apt_ok})
        if (b + 1) % 5 == 0 or b == 0:
            print(f"  [QRNG Raw {b+1:2d}/25] job={jid} | bits={len(raw_bits):,} | rct={rct_ok} apt={apt_ok}", flush=True)

    raw_1m_path = RESULTS_DIR / "stage2_qrng_raw_1M_1byte_per_bit.bin"
    raw_1m_path.write_bytes(bytes(raw_bits))
    ea_raw_1m = run_official_ea_non_iid(raw_1m_path, mode_flag="-i")
    mcv_raw_1m = ea_raw_1m["estimates"].get("most_common_value") or max(
        0.1, -math.log2(max(sum(raw_bits), len(raw_bits) - sum(raw_bits)) / len(raw_bits))
    )
    health_1m = sp800_90b_health_tests(raw_bits, h_est=mcv_raw_1m)
    print(f"  [QRNG 1M Raw 90B (-i)] RC={ea_raw_1m['returncode']} | estimates={ea_raw_1m['estimates']}", flush=True)
    print(f"  [QRNG 1M Health RCT]   max_run={health_1m['rct']['max_run_observed']} (< {health_1m['rct']['cutoff_C']}): {'PASS' if health_1m['rct']['pass'] else 'FAIL'}", flush=True)

    seed_bits: List[int] = []
    seed_jobs: List[Dict[str, Any]] = []
    seed_payload = attach_device_id({"bytes": 256}, DEVICE_ID)
    for b in range(64):
        payload = http_post_json("/v1/qrng/seed?sync=true", seed_payload, timeout=60.0)
        res = payload.get("result") or payload
        jid = str(payload.get("job_id") or "")
        seed_hex = str(res.get("seed_hex") or "")
        if not seed_hex:
            raise RuntimeError(f"QRNG seed batch {b+1} returned no seed_hex (job={jid})")
        rct_ok = bool(res.get("rct_pass", True))
        apt_ok = bool(res.get("apt_pass", True))
        if not (rct_ok and apt_ok):
            raise RuntimeError(f"QRNG seed batch {b+1} failed 90B health test (rct={rct_ok}, apt={apt_ok}, job={jid})")
        raw_bytes = bytes.fromhex(seed_hex)
        for byte_val in raw_bytes:
            for bit_i in range(7, -1, -1):
                seed_bits.append((byte_val >> bit_i) & 1)
        seed_jobs.append({"batch": b + 1, "job_id": jid, "bytes": len(raw_bytes), "rct_pass": rct_ok, "apt_pass": apt_ok})
        if (b + 1) % 16 == 0 or b == 0:
            print(f"  [QRNG Seed {b+1:2d}/64] job={jid} | pure_bits={len(seed_bits):,} | rct={rct_ok} apt={apt_ok}", flush=True)

    seed_1b_path = RESULTS_DIR / "stage2_qrng_seed_131k_1byte_per_bit.bin"
    seed_1b_path.write_bytes(bytes(seed_bits))
    sts_seed = run_sp800_22_suite(seed_bits, block_M=1024)
    ea_seed_iid = run_official_ea_iid(seed_1b_path, mode_flag="-c")
    print(f"  [NIST 800-22 Pure Seed ({sts_seed['n_bits']:,}b)] Passed {sts_seed['passed']}/{sts_seed['total']}", flush=True)
    for r in sts_seed["tests"]:
        print(f"      - {r['test']:<28s} p={r['p_value']:.4f}  [{'PASS' if r['pass_0_01'] else 'FAIL'}]", flush=True)

    return {
        "raw_bits_count": len(raw_bits),
        "raw_1m_file": str(raw_1m_path),
        "raw_batches": raw_jobs,
        "official_sp800_90b_raw_1m": ea_raw_1m,
        "health_tests_raw_1m": health_1m,
        "pure_seed_bits_count": len(seed_bits),
        "pure_seed_file": str(seed_1b_path),
        "seed_batches": seed_jobs,
        "sp800_22_pure_seed": sts_seed,
        "official_sp800_90b_pure_seed_iid": ea_seed_iid,
    }


def main() -> int:
    full_qrng = ("--full-qrng" in sys.argv[1:]) or (os.environ.get("OJANVU_FULL_QRNG", "").strip().lower() in ("1", "true", "yes"))
    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 2: OPTICS, SPAM & NIST RANDOMNESS VALIDATION", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({dev.get('id')}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    spam = run_2_1_spam()
    born = run_2_2_born_sweep()
    raw_bits, bit_meta = run_2_3_capture_hadamard_bits()
    vn_bits = bit_meta.pop("_vn_bits")

    print("\n" + "-" * 80, flush=True)
    print("  [2.4] OFFICIAL NIST SP 800-90B + SP 800-22 ENTROPY & STATISTICAL AUDIT", flush=True)
    print("-" * 80, flush=True)

    raw_1b_path = Path(bit_meta["raw_1byte_per_bit_file"])
    vn_1b_path = Path(bit_meta["vn_1byte_per_bit_file"])

    ea_raw = run_official_ea_non_iid(raw_1b_path, mode_flag="-i")
    ea_vn = run_official_ea_non_iid(vn_1b_path, mode_flag="-c")
    ea_vn_iid = run_official_ea_iid(vn_1b_path, mode_flag="-c")

    mcv_raw = ea_raw["estimates"].get("most_common_value") or max(0.1, -math.log2(max(sum(raw_bits), len(raw_bits) - sum(raw_bits)) / len(raw_bits)))
    health = sp800_90b_health_tests(raw_bits, h_est=mcv_raw)

    sts_raw = run_sp800_22_suite(raw_bits, block_M=64)
    sts_vn = run_sp800_22_suite(vn_bits, block_M=32)

    print(f"  [NIST 800-90B Raw (-i)]   RC={ea_raw['returncode']} | estimates={ea_raw['estimates']}", flush=True)
    print(f"  [NIST 800-90B VN  (-c)]   RC={ea_vn['returncode']} | estimates={ea_vn['estimates']}", flush=True)
    print(f"  [Health RCT/APT Raw]      max_run={health['rct']['max_run_observed']} (< {health['rct']['cutoff_C']}): {'PASS' if health['rct']['pass'] else 'FAIL'}", flush=True)
    print(f"  [NIST 800-22 Raw ({sts_raw['n_bits']}b)]   Passed {sts_raw['passed']}/{sts_raw['total']}", flush=True)
    for r in sts_raw["tests"]:
        print(f"      - {r['test']:<28s} p={r['p_value']:.4f}  [{'PASS' if r['pass_0_01'] else 'FAIL'}]", flush=True)
    print(f"  [NIST 800-22 VN  ({sts_vn['n_bits']}b)]   Passed {sts_vn['passed']}/{sts_vn['total']}", flush=True)
    for r in sts_vn["tests"]:
        print(f"      - {r['test']:<28s} p={r['p_value']:.4f}  [{'PASS' if r['pass_0_01'] else 'FAIL'}]", flush=True)

    full_qrng_report: Optional[Dict[str, Any]] = None
    if full_qrng:
        full_qrng_report = run_2_5_full_qrng_1m()

    runtime_s = round(time.time() - t0, 2)
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": dev.get("id"),
        "total_runtime_s": runtime_s,
        "sub_2_1_spam": spam,
        "sub_2_2_born_sweep": born,
        "sub_2_3_hadamard_bitstream": bit_meta,
        "sub_2_4_nist_assessment": {
            "official_sp800_90b_raw": ea_raw,
            "official_sp800_90b_vn": ea_vn,
            "official_sp800_90b_vn_iid": ea_vn_iid,
            "health_tests_raw": health,
            "sp800_22_raw": sts_raw,
            "sp800_22_vn": sts_vn,
            "note": (
                "Full 1,000,000-bit /v1/qrng/raw + 131,072-bit pure /v1/qrng/seed audit included in sub_2_5_full_qrng_1m."
                if full_qrng_report
                else "Vendor self-assessment on 2,048 live optical bits; pass --full-qrng for 1,000,000-bit /v1/qrng NIST audit."
            ),
        },
    }
    if full_qrng_report is not None:
        report["sub_2_5_full_qrng_1m"] = full_qrng_report

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(
        f"  STAGE 2 COMPLETE ({runtime_s:.1f}s) | SPAM F_RO={spam['assignment_fidelity_f_ro']:.4f} | "
        f"Born R^2={born['r2']:.4f} | SP800-22 VN={sts_vn['passed']}/{sts_vn['total']}",
        flush=True,
    )
    print(f"  [OK] Saved JSON: {OUT_JSON}", flush=True)
    print("=" * 80, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
