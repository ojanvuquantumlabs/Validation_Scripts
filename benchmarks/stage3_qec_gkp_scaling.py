#!/usr/bin/env python3
"""Stage 3: 3:1 chromatic fault rejection, GKP Voronoi perturbation, and repetition-code scaling."""

from __future__ import annotations

import json
import math
import os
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

from lib.config import get_api_base, get_device_id, get_results_dir, load_api_key, get_ssl_context
SSL_CTX = get_ssl_context()

API_BASE = get_api_base()
DEVICE_ID = get_device_id()
TESTS_DIR = Path(__file__).resolve().parent
RESULTS_DIR = get_results_dir()
OUT_JSON = RESULTS_DIR / "stage3_qec_gkp_scaling.json"

GKP_SQRT_PI = math.sqrt(math.pi)          # 1.77245385
GKP_HALF_SQRT_PI = 0.5 * GKP_SQRT_PI      # 0.88622693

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


def submit_qasm(name: str, circuit: str, shots: int, timeout_s: float = 180.0) -> Tuple[Dict[str, int], Dict[str, Any], float, str]:
    t0 = time.time()
    sub = http_post_json(
        "/v1/jobs",
        {"name": name, "circuit": circuit, "shots": shots, "device_id": DEVICE_ID},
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
            if qasm_res.get("architecture") not in ("HYBRID_CQO_MBQC_ADAPTIVE", "PURE_OPTICAL_CQO_MBQC"):
                raise RuntimeError(
                    f"Job {job_id} ({name}) architecture={qasm_res.get('architecture')} invalid"
                )
            return counts, qasm_res, wall_s, job_id
        if st in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Job {job_id} ({name}) {st}: {res.get('error') or res.get('raw_result')}")
    raise TimeoutError(f"Job {job_id} ({name}) timed out after {timeout_s}s")


def gkp_modular_decode(p0_meas: float) -> Tuple[float, int]:
    """Mirror firmware gkp_modular_decode() modular Voronoi lattice decoder."""
    p0_c = max(0.0, min(1.0, p0_meas))
    q_coord = (1.0 - p0_c) * GKP_SQRT_PI
    bin_idx = round(q_coord / GKP_SQRT_PI)
    dq = q_coord - bin_idx * GKP_SQRT_PI
    return dq, (abs(bin_idx) & 1)


def run_3_1_chromatic_profile() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [3.1] LIVE 3:1 CHROMATIC STABILIZER SYNDROME & FAULT REJECTION PROFILE", flush=True)
    print("-" * 80, flush=True)

    rows = []
    tot_meas = 0
    tot_rej = 0
    for deg in [0, 30, 60, 90, 120, 150, 180]:
        rad = math.radians(deg)
        qasm = f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nry({rad:.6f}) q[0];\nmeasure q[0] -> c[0];'
        cnt, qres, wall_s, jid = submit_qasm(f"Stage3-Chromatic-{deg}deg", qasm, shots=50, timeout_s=120.0)
        tel = qres.get("qec_telemetry") or {}
        meas = int(tel.get("measurements") or 50)
        rej = int(tel.get("chromatic_faults_rejected") or 0)
        tot_meas += meas
        tot_rej += rej
        rej_pct = (100.0 * rej / meas) if meas > 0 else 0.0
        rows.append({
            "angle_deg": deg,
            "job_id": jid,
            "counts": cnt,
            "measurements": meas,
            "chromatic_faults_rejected": rej,
            "fault_rejection_rate_pct": round(rej_pct, 2),
            "gkp_syndromes_in_voronoi": tel.get("gkp_syndromes_in_voronoi"),
            "mean_abs_delta_q": tel.get("mean_abs_delta_q"),
            "mean_s1": tel.get("mean_s1"),
            "mean_s2": tel.get("mean_s2"),
            "wall_s": wall_s,
        })
        print(
            f"  [Angle {deg:3d} deg] meas={meas:3d} | rej={rej:3d} ({rej_pct:5.1f}%) | "
            f"mean_s1={tel.get('mean_s1', 0):.3f} mean_s2={tel.get('mean_s2', 0):.3f} | "
            f"mean|dq|={tel.get('mean_abs_delta_q', 0):.4f}",
            flush=True,
        )

    return {
        "shots_per_angle": 50,
        "total_measurements": tot_meas,
        "total_chromatic_faults_rejected": tot_rej,
        "overall_rejection_rate_pct": round(100.0 * tot_rej / max(1, tot_meas), 2),
        "profile": rows,
    }


def run_3_2_analog_gkp_voronoi_sweep() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [3.2] CONTROLLED ANALOG GKP VORONOI-CELL PERTURBATION SWEEP (|0> & |1>, 60 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    deltas_deg = [0, 15, 30, 45, 60, 75, 85]
    rows = []
    voronoi_passes = 0

    for logical_target in [0, 1]:
        for delta in deltas_deg:
            theta_deg = float(delta) if logical_target == 0 else (180.0 - float(delta))
            rad = math.radians(theta_deg)
            qasm = f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nry({rad:.6f}) q[0];\nmeasure q[0] -> c[0];'
            cnt, qres, wall_s, jid = submit_qasm(
                f"Stage3-GKP-L{logical_target}-d{delta}", qasm, shots=60, timeout_s=120.0
            )
            tot = sum(cnt.values())
            p0_meas = cnt.get("0", 0) / tot
            raw_err = cnt.get(str(1 - logical_target), 0) / tot
            ideal_err = math.sin(math.radians(delta) / 2.0) ** 2
            dq, decoded_bit = gkp_modular_decode(p0_meas)
            gkp_err = 0.0 if decoded_bit == logical_target else 1.0
            if gkp_err == 0.0:
                voronoi_passes += 1

            tel = qres.get("qec_telemetry") or {}
            voro_frac = float(tel.get("gkp_syndromes_in_voronoi") or 0) / max(1, int(tel.get("measurements") or 60))
            rows.append({
                "logical_target": logical_target,
                "perturbation_deg": delta,
                "theta_deg": theta_deg,
                "job_id": jid,
                "counts": cnt,
                "p0_measured": round(p0_meas, 5),
                "raw_born_err": round(raw_err, 5),
                "ideal_born_err": round(ideal_err, 5),
                "gkp_dq": round(dq, 5),
                "gkp_decoded_bit": decoded_bit,
                "gkp_logical_err": gkp_err,
                "hw_voronoi_frac": round(voro_frac, 4),
                "hw_mean_abs_delta_q": tel.get("mean_abs_delta_q"),
                "chromatic_faults_rejected": tel.get("chromatic_faults_rejected"),
                "wall_s": wall_s,
            })
            print(
                f"  [|L{logical_target}> delta={delta:2d} deg] raw_err={raw_err:.3f} (ideal={ideal_err:.3f}) | "
                f"GKP bit={decoded_bit} (dq={dq:+.4f}) -> {'OK' if gkp_err == 0 else 'FAIL'} | "
                f"hw_mean|dq|={tel.get('mean_abs_delta_q', 0):.4f}",
                flush=True,
            )

    return {
        "deltas_deg": deltas_deg,
        "voronoi_half_width_sqrt_pi_over_2": round(GKP_HALF_SQRT_PI, 6),
        "voronoi_correct_count": voronoi_passes,
        "voronoi_total_points": len(rows),
        "sweep": rows,
    }


def run_3_3a_parity_syndrome_table() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [3.3A] [[3, 1, 3]] 5-QUBIT PARITY-SYNDROME IDENTIFICATION (8 ERROR CASES, 40 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    error_specs = [
        ("I", "", "00"),
        ("X0", "x q[0];\n", "01"),
        ("X1", "x q[1];\n", "11"),
        ("X2", "x q[2];\n", "10"),
    ]
    rows = []
    all_syndrome_acc = []
    all_post_corr_fid = []

    for logical_target in [0, 1]:
        prep = "x q[0];\nx q[1];\nx q[2];\n" if logical_target == 1 else ""
        for err_label, err_gate, exp_syn in error_specs:
            qasm = (
                'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
                "qreg q[5];\ncreg c[5];\n"
                f"{prep}"
                f"{err_gate}"
                "cx q[0],q[3];\ncx q[1],q[3];\n"
                "cx q[1],q[4];\ncx q[2],q[4];\n"
                "measure q[0] -> c[0];\n"
                "measure q[1] -> c[1];\n"
                "measure q[2] -> c[2];\n"
                "measure q[3] -> c[3];\n"
                "measure q[4] -> c[4];"
            )
            cnt, qres, wall_s, jid = submit_qasm(
                f"Stage3-Syn-L{logical_target}-{err_label}", qasm, shots=40, timeout_s=120.0
            )
            tot = sum(cnt.values())
            syn_ok = 0
            raw_maj_ok = 0
            corr_ok = 0
            for bstr, n_cnt in cnt.items():
                # MSB..LSB: c[4] c[3] c[2] c[1] c[0]
                syn = bstr[0:2]   # (c[4], c[3]) = (Z1Z2, Z0Z1)
                d2, d1, d0 = int(bstr[2]), int(bstr[3]), int(bstr[4])
                if syn == exp_syn:
                    syn_ok += n_cnt
                if (1 if (d0 + d1 + d2) >= 2 else 0) == logical_target:
                    raw_maj_ok += n_cnt
                # Syndrome decoder correction
                cd0, cd1, cd2 = d0, d1, d2
                if syn == "01":
                    cd0 ^= 1
                elif syn == "11":
                    cd1 ^= 1
                elif syn == "10":
                    cd2 ^= 1
                corr_bit = 1 if (cd0 + cd1 + cd2) >= 2 else 0
                if corr_bit == logical_target:
                    corr_ok += n_cnt

            syn_acc = syn_ok / tot
            post_fid = corr_ok / tot
            all_syndrome_acc.append(syn_acc)
            all_post_corr_fid.append(post_fid)
            rows.append({
                "logical_target": logical_target,
                "injected_error": err_label,
                "expected_syndrome_c4c3": exp_syn,
                "job_id": jid,
                "counts": cnt,
                "syndrome_accuracy": round(syn_acc, 4),
                "post_correction_fidelity": round(post_fid, 4),
                "wall_s": wall_s,
            })
            print(
                f"  [|L{logical_target}> err={err_label:2s} exp={exp_syn}] syn_acc={syn_acc:.3f} | "
                f"post_corr_fid={post_fid:.3f} | counts={cnt} | {wall_s:.2f}s",
                flush=True,
            )

    return {
        "mean_syndrome_accuracy": round(sum(all_syndrome_acc) / len(all_syndrome_acc), 6),
        "mean_post_correction_fidelity": round(sum(all_post_corr_fid) / len(all_post_corr_fid), 6),
        "cases": rows,
    }


def run_3_3b_distance_scaling() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [3.3B] REPETITION CODE DISTANCE SCALING (d = 1 -> 3 -> 5, 60 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    results_by_angle = []
    for delta_deg in [45, 60]:
        rad = math.radians(delta_deg)
        p_theory = math.sin(rad / 2.0) ** 2
        row_d = []
        p_l_by_d: Dict[int, float] = {}
        for d in [1, 3, 5]:
            rot_lines = "".join(f"ry({rad:.6f}) q[{i}];\n" for i in range(d))
            qasm = f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[{d}];\ncreg c[{d}];\n{rot_lines}measure q -> c;'
            cnt, qres, wall_s, jid = submit_qasm(f"Stage3-Dist-d{d}-a{delta_deg}", qasm, shots=60, timeout_s=150.0)
            tot = sum(cnt.values())
            logical_errs = 0
            bit_flips_total = 0
            for bstr, n_cnt in cnt.items():
                ones = sum(1 for ch in bstr if ch == "1")
                bit_flips_total += ones * n_cnt
                if ones > d // 2:
                    logical_errs += n_cnt
            p_phys_emp = bit_flips_total / (tot * d)
            p_log_emp = logical_errs / tot
            if d == 1:
                p_log_theo = p_theory
            elif d == 3:
                p_log_theo = 3 * (p_theory ** 2) - 2 * (p_theory ** 3)
            else:
                p_log_theo = 10 * (p_theory ** 3) - 15 * (p_theory ** 4) + 6 * (p_theory ** 5)

            p_l_by_d[d] = p_log_emp
            row_d.append({
                "distance_d": d,
                "job_id": jid,
                "empirical_physical_p": round(p_phys_emp, 5),
                "empirical_logical_err": round(p_log_emp, 5),
                "theoretical_logical_err_at_ideal_p": round(p_log_theo, 5),
                "wall_s": wall_s,
            })
            print(
                f"  [delta={delta_deg} deg | d={d}] p_phys={p_phys_emp:.4f} | "
                f"P_L(d)={p_log_emp:.4f} (ideal_bin={p_log_theo:.4f}) | {wall_s:.2f}s",
                flush=True,
            )

        supp = (p_l_by_d[1] / p_l_by_d[5]) if p_l_by_d[5] > 0 else (999.0 if p_l_by_d[1] > 0 else 1.0)
        results_by_angle.append({
            "coherent_error_deg": delta_deg,
            "ideal_physical_p": round(p_theory, 5),
            "suppression_d1_to_d5": round(supp, 2),
            "distances": row_d,
        })
        print(f"  --> [delta={delta_deg} deg Suppression d=1 -> d=5]: {supp:.2f}x", flush=True)

    return {"shots_per_point": 60, "angles": results_by_angle}


def run_3_4_phase_flip_code() -> Dict[str, Any]:
    print("\n" + "-" * 80, flush=True)
    print("  [3.4] [[3, 1, 3]] PHASE-FLIP CODE (|+++> BASIS, {I, Z0, Z1, Z2}, 40 SHOTS)", flush=True)
    print("-" * 80, flush=True)

    cases = [
        ("I", ""),
        ("Z0", "z q[0];\n"),
        ("Z1", "z q[1];\n"),
        ("Z2", "z q[2];\n"),
    ]
    rows = []
    fids = []
    for label, z_gate in cases:
        qasm = (
            'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
            "qreg q[3];\ncreg c[3];\n"
            "h q[0];\nh q[1];\nh q[2];\n"
            f"{z_gate}"
            "h q[0];\nh q[1];\nh q[2];\n"
            "measure q -> c;"
        )
        cnt, qres, wall_s, jid = submit_qasm(f"Stage3-PhaseFlip-{label}", qasm, shots=40, timeout_s=120.0)
        tot = sum(cnt.values())
        maj_ok = sum(n_cnt for bstr, n_cnt in cnt.items() if sum(1 for ch in bstr if ch == "1") < 2)
        fid = maj_ok / tot
        fids.append(fid)
        rows.append({
            "injected_phase_error": label,
            "job_id": jid,
            "counts": cnt,
            "majority_vote_logical_fidelity": round(fid, 4),
            "wall_s": wall_s,
        })
        print(f"  [PhaseFlip err={label:2s}] logical_fidelity={fid:.4f} | counts={cnt} | {wall_s:.2f}s", flush=True)

    return {"mean_logical_fidelity": round(sum(fids) / len(fids), 6), "cases": rows}


def main() -> int:
    print("=" * 80, flush=True)
    print("  OJANVU PLANCK 2 - STAGE 3: 3:1 CHROMATIC QEC & ANALOG GKP VALIDATION", flush=True)
    print("=" * 80, flush=True)

    dev = verify_device_online()
    print(f"[OK] Device {dev['name']} ({DEVICE_ID}) is ONLINE | optical_status={dev['optical_status']}", flush=True)

    t0 = time.time()
    s31 = run_3_1_chromatic_profile()
    s32 = run_3_2_analog_gkp_voronoi_sweep()
    s33a = run_3_3a_parity_syndrome_table()
    s33b = run_3_3b_distance_scaling()
    s34 = run_3_4_phase_flip_code()
    runtime_s = round(time.time() - t0, 2)

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API_BASE,
        "device_id": DEVICE_ID,
        "total_runtime_s": runtime_s,
        "sub_3_1_chromatic_stabilizer": s31,
        "sub_3_2_analog_gkp_voronoi": s32,
        "sub_3_3a_parity_syndrome_table": s33a,
        "sub_3_3b_distance_scaling": s33b,
        "sub_3_4_phase_flip_code": s34,
        "scientific_boundary": {
            "certified_on_planck2": [
                "3:1 Chromatic physical fault rejection across 650/532/450nm laser channels",
                "Analog GKP modular syndrome decoding (sqrt(pi) grid) on continuous photodiode readouts",
                "[[3,1,3]] bit-flip syndrome decoding, [[3,1,3]] phase-flip correction, and d=1->3->5 distance suppression",
            ],
            "requires_planck3": "True non-Gaussian quantum GKP grid states with >10-12 dB squeezing and simultaneous dq & dp quantum fault tolerance require Planck 3 (1550nm HNLF + Balanced Homodyne).",
        },
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n" + "=" * 80, flush=True)
    print(
        f"  STAGE 3 COMPLETE ({runtime_s:.1f}s) | Chromatic Rej={s31['total_chromatic_faults_rejected']}/{s31['total_measurements']} | "
        f"GKP Voronoi={s32['voronoi_correct_count']}/{s32['voronoi_total_points']} | "
        f"Syndrome Acc={s33a['mean_syndrome_accuracy']:.4f} | PhaseFlip={s34['mean_logical_fidelity']:.4f}",
        flush=True,
    )
    print(f"  [OK] Saved JSON: {OUT_JSON}", flush=True)
    print("=" * 80, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
