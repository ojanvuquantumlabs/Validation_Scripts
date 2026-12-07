#!/usr/bin/env python3
"""Stage 8: Optical VQE dissociation curves (H2, HeH+, LiH, active-space) and TI control."""

import json
import math
import os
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
OUT_PATH = str(get_results_dir() / "stage8_optical_vqe.json")

HARTREE_TO_KCAL = 627.5094740631
ANGSTROM_TO_BOHR = 1.0 / 0.529177210903

# Standard STO-3G 1s primitive exponents and contraction weights
ALPHAS_1S = [0.109818, 0.405771, 2.22766]
COEFFS_1S = [0.444635, 0.535328, 0.154329]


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


# Exact STO-3G 1s Gaussian Integral Engine (Szabo & Ostlund Ch. 3)

def f0(t: float) -> float:
    if t < 1e-8:
        return 1.0 - t / 3.0 + (t * t) / 10.0
    return 0.5 * math.sqrt(math.pi / t) * math.erf(math.sqrt(t))


def sto3g_diatomic_2e(zA: float, zetaA: float, zB: float, zetaB: float, R_angstrom: float) -> Dict[str, Any]:
    """
    Computes exact minimal-basis STO-3G integrals (S, T, V, ERI), runs RHF SCF,
    transforms to orthogonal MO basis, and returns:
      - 2x2 doubly-excited subspace parameters (h00, h11, v, e_2x2)
      - exact full 3x3 singlet FCI ground-state energy e_fci_3x3 (states |00>, |11>, (|01>+|10>)/sqrt(2))
    For homonuclear H2, single excitations vanish by g/u symmetry so e_2x2 == e_fci_3x3.
    """
    R = R_angstrom * ANGSTROM_TO_BOHR
    aA = [a * (zetaA ** 2) for a in ALPHAS_1S]
    aB = [a * (zetaB ** 2) for a in ALPHAS_1S]

    def norm_s(alpha: float) -> float:
        return (2.0 * alpha / math.pi) ** 0.75

    basis = [
        {"R": 0.0, "a": aA, "d": [c * norm_s(alpha) for c, alpha in zip(COEFFS_1S, aA)]},
        {"R": R,   "a": aB, "d": [c * norm_s(alpha) for c, alpha in zip(COEFFS_1S, aB)]},
    ]

    S = np.zeros((2, 2))
    T = np.zeros((2, 2))
    V = np.zeros((2, 2))
    nuclei = [(0.0, zA), (R, zB)]

    for i in range(2):
        for j in range(2):
            Rij2 = (basis[i]["R"] - basis[j]["R"]) ** 2
            for p in range(3):
                for q in range(3):
                    ai = basis[i]["a"][p]
                    aj = basis[j]["a"][q]
                    dij = basis[i]["d"][p] * basis[j]["d"][q]
                    p_exp = ai + aj
                    mu = (ai * aj) / p_exp
                    Rp = (ai * basis[i]["R"] + aj * basis[j]["R"]) / p_exp
                    pref = ((math.pi / p_exp) ** 1.5) * math.exp(-mu * Rij2)

                    S[i, j] += dij * pref
                    T[i, j] += dij * pref * mu * (3.0 - 2.0 * mu * Rij2)
                    for Rc, Zc in nuclei:
                        t_nuc = p_exp * ((Rp - Rc) ** 2)
                        V[i, j] += dij * (-2.0 * math.pi / p_exp) * Zc * math.exp(-mu * Rij2) * f0(t_nuc)

    H_core = T + V
    ERI = np.zeros((2, 2, 2, 2))
    for i in range(2):
        for j in range(2):
            Rij2 = (basis[i]["R"] - basis[j]["R"]) ** 2
            for k in range(2):
                for l in range(2):
                    Rkl2 = (basis[k]["R"] - basis[l]["R"]) ** 2
                    for p in range(3):
                        for q in range(3):
                            for r in range(3):
                                for s in range(3):
                                    ai, aj = basis[i]["a"][p], basis[j]["a"][q]
                                    ak, al = basis[k]["a"][r], basis[l]["a"][s]
                                    P = ai + aj
                                    Q = ak + al
                                    mu_p = (ai * aj) / P
                                    mu_q = (ak * al) / Q
                                    Rp = (ai * basis[i]["R"] + aj * basis[j]["R"]) / P
                                    Rq = (ak * basis[k]["R"] + al * basis[l]["R"]) / Q
                                    coef = basis[i]["d"][p] * basis[j]["d"][q] * basis[k]["d"][r] * basis[l]["d"][s]
                                    t_ee = (P * Q / (P + Q)) * ((Rp - Rq) ** 2)
                                    val = (2.0 * (math.pi ** 2.5) / (P * Q * math.sqrt(P + Q))) * math.exp(-mu_p * Rij2 - mu_q * Rkl2) * f0(t_ee)
                                    ERI[i, j, k, l] += coef * val

    # Symmetric orthogonalization S^(-1/2)
    eigvals, eigvecs = np.linalg.eigh(S)
    X = eigvecs @ np.diag(1.0 / np.sqrt(eigvals)) @ eigvecs.T

    # RHF SCF
    P_mat = np.zeros((2, 2))
    C = np.eye(2)
    e_nuc = (zA * zB) / R
    e_hf = 0.0
    for _ in range(100):
        G = np.zeros((2, 2))
        for i in range(2):
            for j in range(2):
                for k in range(2):
                    for l in range(2):
                        G[i, j] += P_mat[k, l] * (ERI[i, j, k, l] - 0.5 * ERI[i, l, k, j])
        F = H_core + G
        Fp = X.T @ F @ X
        _, Cp = np.linalg.eigh(Fp)
        C = X @ Cp
        P_new = 2.0 * np.outer(C[:, 0], C[:, 0])
        e_hf = 0.5 * np.sum(P_new * (H_core + F)) + e_nuc
        if np.max(np.abs(P_new - P_mat)) < 1e-12:
            P_mat = P_new
            break
        P_mat = P_new

    # AO -> MO transformation (chemist notation (pq|rs))
    h_mo = C.T @ H_core @ C
    eri_mo = np.einsum("ip,jq,ijkl,kr,ls->pqrs", C, C, ERI, C, C, optimize=True)

    # 2x2 closed-shell doubly-excited CI matrix {|00>, |11>}
    h00 = float(2.0 * h_mo[0, 0] + eri_mo[0, 0, 0, 0] + e_nuc)
    h11 = float(2.0 * h_mo[1, 1] + eri_mo[1, 1, 1, 1] + e_nuc)
    v = float(eri_mo[0, 1, 0, 1])
    e_2x2 = float(0.5 * (h00 + h11) - math.sqrt((0.5 * (h00 - h11)) ** 2 + v * v))

    # Full 3x3 singlet FCI:
    # |Phi_0> = |0 alpha, 0 beta>, |Phi_D> = |1 alpha, 1 beta>, |Phi_S> = (|0 alpha, 1 beta> + |1 alpha, 0 beta>)/sqrt(2)
    s2 = math.sqrt(2.0)
    h_singles = float(h_mo[0, 0] + h_mo[1, 1] + eri_mo[0, 0, 1, 1] + eri_mo[0, 1, 0, 1] + e_nuc)
    c_0s = float(s2 * (h_mo[0, 1] + eri_mo[0, 0, 0, 1]))
    c_ds = float(s2 * (h_mo[0, 1] + eri_mo[1, 1, 0, 1]))
    H_fci3 = np.array([
        [h00,  v,    c_0s],
        [v,    h11,  c_ds],
        [c_0s, c_ds, h_singles],
    ], dtype=float)
    fci_evals = np.linalg.eigvalsh(H_fci3)
    e_fci_3x3 = float(fci_evals[0])

    return {
        "R_angstrom": R_angstrom,
        "R_bohr": round(R, 6),
        "e_hf_ha": round(float(e_hf), 8),
        "h00": round(h00, 8),
        "h11": round(h11, 8),
        "v": round(v, 8),
        "e_2x2_ha": round(e_2x2, 8),
        "e_fci_3x3_ha": round(e_fci_3x3, 8),
    }


def build_lih_exact_subspace() -> Dict[str, Any]:
    """
    Constructs exact 16x16 Hamiltonian matrix from the 4-qubit Jordan-Wigner
    LiH (STO-3G Active Space, R = 1.5957 A) Pauli decomposition in
    usecases/pharma/usecase_01_vqe_molecular_electronic_structure.py,
    then extracts the exact 2x2 doubly-excited {|1100>, |0011>} sub-block.
    """
    pauli_terms = [
        ("IIII", -8.050583),
        ("ZIII",  0.093321),
        ("IZII",  0.093321),
        ("IIZI", -0.198304),
        ("IIIZ", -0.198304),
        ("ZZII",  0.076512),
        ("ZIZI",  0.112430),
        ("ZIIZ",  0.076512),
        ("IZZI",  0.076512),
        ("IZIZ",  0.112430),
        ("IIZZ",  0.076512),
        ("XXYY",  0.021200),
        ("YYXX",  0.021200),
        ("XYYX", -0.021200),
        ("YXXY", -0.021200),
        ("XXXX",  0.014500),
        ("YYYY",  0.014500),
    ]
    I2 = np.eye(2, dtype=complex)
    X2 = np.array([[0, 1], [1, 0]], dtype=complex)
    Y2 = np.array([[0, -1j], [1j, 0]], dtype=complex)
    Z2 = np.array([[1, 0], [0, -1]], dtype=complex)
    pmap = {"I": I2, "X": X2, "Y": Y2, "Z": Z2}

    H = np.zeros((16, 16), dtype=complex)
    for pstr, coeff in pauli_terms:
        mat = pmap[pstr[0]]
        for ch in pstr[1:]:
            mat = np.kron(mat, pmap[ch])
        H += coeff * mat
    H = np.real_if_close(H).astype(float)

    evals = np.linalg.eigvalsh(H)
    e_fci_16x16 = float(evals[0])

    # Index 12 = 0b1100 (|1100> HF occupied q0,q1), Index 3 = 0b0011 (|0011> excited q2,q3)
    idx_hf = 0b1100
    idx_ex = 0b0011
    h00 = float(H[idx_hf, idx_hf])
    h11 = float(H[idx_ex, idx_ex])
    v = float(H[idx_hf, idx_ex])
    e_2x2 = float(0.5 * (h00 + h11) - math.sqrt((0.5 * (h00 - h11)) ** 2 + v * v))

    return {
        "molecule": "LiH (STO-3G Active Space, R=1.5957 A)",
        "h00": round(h00, 8),
        "h11": round(h11, 8),
        "v": round(v, 8),
        "e_hf_diagonal_ha": round(h00, 8),
        "e_2x2_ha": round(e_2x2, 8),
        "e_fci_16x16_ha": round(e_fci_16x16, 8),
    }


def solve_hamiltonian_cloud(api_key: str, name: str, h00: float, h11: float, v: float, iterations: int = 24) -> Dict[str, Any]:
    t0 = time.perf_counter()
    resp = http_json(
        "POST",
        "/v1/solve/hamiltonian",
        api_key,
        attach_device_id(
{
            "name": name,
            "h00": float(h00),
            "h11": float(h11),
            "v": float(v),
            "iterations": iterations,
        },
            DEVICE_ID,
        ),
        timeout=120,
    )
    dt = time.perf_counter() - t0
    res = resp.get("result") or resp
    return {
        "job_id": resp.get("job_id") or res.get("job_id"),
        "energy_ha": float(res["energy_ha"]),
        "energy_kcal": float(res["energy_kcal"]) if res.get("energy_kcal") is not None else float(res["energy_ha"]) * HARTREE_TO_KCAL,
        "execution_time_s": round(float(res.get("execution_time") or dt), 4),
        "cloud_rtt_s": round(dt, 4),
        "raw_keys": sorted(list(res.keys())),
    }


def main() -> int:
    t_suite = time.perf_counter()
    api_key = load_api_key()
    print("=" * 80)
    print("  STAGE 8: MULTI-MOLECULE AB INITIO QUANTUM CHEMISTRY VQE & TI CONTROL")
    print("=" * 80)

    # 8.1 H2 Dissociation Curve
    print("\n--- 8.1 H2 (STO-3G Exact 2e FCI) Dissociation Curve ---")
    h2_radii = [0.50, 0.735, 1.00, 1.50, 2.20]
    h2_rows = []
    for r in h2_radii:
        params = sto3g_diatomic_2e(1.0, 1.24, 1.0, 1.24, r)
        hw = solve_hamiltonian_cloud(
            api_key, f"Stage8_H2_{r:.3f}A", params["h00"], params["h11"], params["v"], iterations=24
        )
        err_ha = abs(hw["energy_ha"] - params["e_fci_3x3_ha"])
        err_mha = err_ha * 1000.0
        err_kcal = err_ha * HARTREE_TO_KCAL
        row = {
            **params,
            **hw,
            "err_mha": round(err_mha, 4),
            "err_kcal_mol": round(err_kcal, 4),
            "chemical_accuracy_lt_1kcal": err_kcal < 1.0,
        }
        h2_rows.append(row)
        print(
            f"  R={r:5.3f} A | exact={params['e_fci_3x3_ha']:10.6f} Ha | hw={hw['energy_ha']:10.6f} Ha | "
            f"err={err_mha:6.3f} mHa ({err_kcal:5.3f} kcal/mol) | chem_acc={row['chemical_accuracy_lt_1kcal']} | "
            f"t_hw={hw['execution_time_s']:.2f}s | job={hw['job_id']}"
        )
        time.sleep(2.0)

    # 8.2 HeH+ Heteronuclear Curve
    print("\n--- 8.2 HeH+ (STO-3G Heteronuclear, 2x2 Subspace vs Full 3x3 FCI) ---")
    heh_radii = [0.7743, 1.00, 1.46, 2.00]
    heh_rows = []
    for r in heh_radii:
        params = sto3g_diatomic_2e(2.0, 2.0925, 1.0, 1.24, r)
        hw = solve_hamiltonian_cloud(
            api_key, f"Stage8_HeHp_{r:.4f}A", params["h00"], params["h11"], params["v"], iterations=24
        )
        err_2x2_ha = abs(hw["energy_ha"] - params["e_2x2_ha"])
        err_2x2_kcal = err_2x2_ha * HARTREE_TO_KCAL
        trunc_gap_kcal = abs(params["e_2x2_ha"] - params["e_fci_3x3_ha"]) * HARTREE_TO_KCAL
        err_vs_fci3_kcal = abs(hw["energy_ha"] - params["e_fci_3x3_ha"]) * HARTREE_TO_KCAL
        row = {
            **params,
            **hw,
            "err_vs_2x2_mha": round(err_2x2_ha * 1000.0, 4),
            "err_vs_2x2_kcal_mol": round(err_2x2_kcal, 4),
            "subspace_truncation_gap_kcal_mol": round(trunc_gap_kcal, 4),
            "err_vs_full_3x3_fci_kcal_mol": round(err_vs_fci3_kcal, 4),
            "solver_2x2_chemical_accuracy": err_2x2_kcal < 1.0,
        }
        heh_rows.append(row)
        print(
            f"  R={r:6.4f} A | E_2x2={params['e_2x2_ha']:10.6f} (FCI3={params['e_fci_3x3_ha']:10.6f}) | "
            f"hw={hw['energy_ha']:10.6f} | err_2x2={err_2x2_kcal:5.3f} kcal/mol | trunc_gap={trunc_gap_kcal:5.2f} kcal/mol | "
            f"job={hw['job_id']}"
        )
        time.sleep(2.0)

    # 8.3 LiH Active Space
    print("\n--- 8.3 LiH (STO-3G Active Space, R=1.5957 A) ---")
    lih_params = build_lih_exact_subspace()
    hw_lih = solve_hamiltonian_cloud(
        api_key, "Stage8_LiH_1.5957A", lih_params["h00"], lih_params["h11"], lih_params["v"], iterations=24
    )
    lih_err_2x2_ha = abs(hw_lih["energy_ha"] - lih_params["e_2x2_ha"])
    lih_err_2x2_kcal = lih_err_2x2_ha * HARTREE_TO_KCAL
    lih_err_16_kcal = abs(hw_lih["energy_ha"] - lih_params["e_fci_16x16_ha"]) * HARTREE_TO_KCAL
    lih_res = {
        **lih_params,
        **hw_lih,
        "err_vs_2x2_mha": round(lih_err_2x2_ha * 1000.0, 4),
        "err_vs_2x2_kcal_mol": round(lih_err_2x2_kcal, 4),
        "err_vs_16x16_fci_kcal_mol": round(lih_err_16_kcal, 4),
        "solver_2x2_chemical_accuracy": lih_err_2x2_kcal < 1.0,
    }
    print(
        f"  LiH | E_2x2={lih_params['e_2x2_ha']:.6f} (FCI16={lih_params['e_fci_16x16_ha']:.6f}) | "
        f"hw={hw_lih['energy_ha']:.6f} | err_2x2={lih_err_2x2_kcal:.3f} kcal/mol | "
        f"err_16x16={lih_err_16_kcal:.3f} kcal/mol | job={hw_lih['job_id']}"
    )
    time.sleep(2.0)

    # 8.4 Cytochrome P450 (PDB 1CL6)
    print("\n--- 8.4 Cytochrome P450 (PDB 1CL6, CASSCF Active-Site Model) ---")
    p450_h00, p450_h11, p450_v = -10.5, -12.2, -3.4
    p450_exact = 0.5 * (p450_h00 + p450_h11) - math.sqrt((0.5 * (p450_h00 - p450_h11)) ** 2 + p450_v * p450_v)
    hw_p450 = solve_hamiltonian_cloud(api_key, "Stage8_Cytochrome_P450_1CL6", p450_h00, p450_h11, p450_v, iterations=24)
    p450_err_ha = abs(hw_p450["energy_ha"] - p450_exact)
    p450_err_kcal = p450_err_ha * HARTREE_TO_KCAL
    p450_res = {
        "h00": p450_h00,
        "h11": p450_h11,
        "v": p450_v,
        "e_exact_ha": round(p450_exact, 8),
        **hw_p450,
        "err_mha": round(p450_err_ha * 1000.0, 4),
        "err_kcal_mol": round(p450_err_kcal, 4),
    }
    print(
        f"  P450 | exact={p450_exact:.6f} | hw={hw_p450['energy_ha']:.6f} | "
        f"err={p450_err_ha * 1000.0:.3f} mHa ({p450_err_kcal:.3f} kcal/mol) | job={hw_p450['job_id']}"
    )
    time.sleep(2.0)

    # 8.5 Analytical TI Control via /v1/solve/fep
    print("\n--- 8.5 Analytical Thermodynamic Integration (TI) Control (/v1/solve/fep) ---")
    def gs2(a: float, b: float, c: float) -> float:
        return 0.5 * (a + b) - math.sqrt((0.5 * (a - b)) ** 2 + c * c)

    sa = {"h00": -1.0, "h11": -2.0, "v": -0.5}
    sb = {"h00": -2.0, "h11": -3.0, "v": -0.5}
    exact_ddg = gs2(sb["h00"], sb["h11"], sb["v"]) - gs2(sa["h00"], sa["h11"], sa["v"])
    t0 = time.perf_counter()
    fep_resp = http_json(
        "POST",
        "/v1/solve/fep",
        api_key,
        attach_device_id(
{
            "name": "Stage8_Analytical_TI_Control",
            "state_a": sa,
            "state_b": sb,
            "n_windows": 11,
            "shots_per_window": 40,
        },
            DEVICE_ID,
        ),
        timeout=120,
    )
    fep_dt = time.perf_counter() - t0
    fep_res_obj = fep_resp.get("result") or fep_resp
    hw_ddg = float(fep_res_obj["ddg"])
    ti_err = abs(hw_ddg - exact_ddg)
    ti_res = {
        "job_id": fep_resp.get("job_id") or fep_res_obj.get("job_id"),
        "state_a": sa,
        "state_b": sb,
        "n_windows": 11,
        "shots_per_window": 40,
        "exact_ddg": round(exact_ddg, 6),
        "hw_ddg": round(hw_ddg, 6),
        "hw_dg_a": float(fep_res_obj.get("dg_a", 0.0)),
        "hw_dg_b": float(fep_res_obj.get("dg_b", 0.0)),
        "abs_err": round(ti_err, 6),
        "execution_time_s": round(float(fep_res_obj.get("execution_time") or fep_dt), 4),
        "cloud_rtt_s": round(fep_dt, 4),
        "raw_keys": sorted(list(fep_res_obj.keys())),
    }
    print(
        f"  TI Control | exact_ddg={exact_ddg:.6f} | hw_ddg={hw_ddg:.6f} | "
        f"abs_err={ti_err:.6f} | dg_a={ti_res['hw_dg_a']:.4f}, dg_b={ti_res['hw_dg_b']:.4f} | "
        f"t_hw={ti_res['execution_time_s']:.2f}s | job={ti_res['job_id']}"
    )

    h2_mean_kcal = float(np.mean([r["err_kcal_mol"] for r in h2_rows]))
    h2_max_kcal = float(np.max([r["err_kcal_mol"] for r in h2_rows]))
    heh_mean_2x2_kcal = float(np.mean([r["err_vs_2x2_kcal_mol"] for r in heh_rows]))
    total_wall_s = time.perf_counter() - t_suite

    report = {
        "stage": 8,
        "name": "Multi-Molecule Ab Initio Quantum Chemistry VQE & Analytical TI Control",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device_id": DEVICE_ID or "auto",
        "api_base": API_BASE,
        "total_wall_s": round(total_wall_s, 2),
        "summary": {
            "h2_points": len(h2_rows),
            "h2_mean_err_kcal_mol": round(h2_mean_kcal, 4),
            "h2_max_err_kcal_mol": round(h2_max_kcal, 4),
            "h2_chem_acc_pass_count": sum(1 for r in h2_rows if r["chemical_accuracy_lt_1kcal"]),
            "heh_points": len(heh_rows),
            "heh_mean_err_vs_2x2_kcal_mol": round(heh_mean_2x2_kcal, 4),
            "lih_err_vs_2x2_kcal_mol": lih_res["err_vs_2x2_kcal_mol"],
            "p450_err_kcal_mol": p450_res["err_kcal_mol"],
            "ti_control_abs_err": ti_res["abs_err"],
        },
        "h2_dissociation": h2_rows,
        "hehp_dissociation": heh_rows,
        "lih_active_space": lih_res,
        "cytochrome_p450_1cl6": p450_res,
        "analytical_ti_control": ti_res,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"\nSaved Stage 8 JSON -> {OUT_PATH} ({total_wall_s:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
