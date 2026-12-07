# Planck 2 Validation Scope

This document defines what Planck 2 claims physically and how to interpret the benchmark outputs in this suite. Validators are encouraged to submit blind circuits and matrices of their own alongside running the scripts in `benchmarks/`.

## Supported System Limits

| Parameter | Limit / Specification | Notes |
| :--- | :--- | :--- |
| Physical optical qumodes | 1,008 orthogonal qumodes (3 WDM x 336 TDM) | Three optical wavelengths multiplexed across 336 time-division slots per shot with 3:1 chromatic fault rejection (verified in Stage 10) |
| Logical qubits (OpenQASM 2.0) | Up to 336 logical qubits (128Q Clifford / MBQC) | 336Q register readout verified in Stage 10; correlated multi-qubit Clifford / MBQC stabilizer feedforward up to 128Q verified via 64Q/128Q GHZ and 128Q BV in Stage 10 and 32Q mirror circuits in Stage 4 |
| Supported gate set | 1Q: `h`, `x`, `y`, `z`, `s`, `sdg`, `t`, `tdg`, `rx`, `ry`, `rz`, `u1`, `u2`, `u3`, `id`<br>2Q: `cx`, `cz`, `swap`<br>Control: `measure`, `if` | Supports mid-circuit measurement and classical `if` feedforward |
| QUBO / Ising solver | Up to 336 variables | `/v1/solve/qubo` and `/v1/solve/ising`; TNO Q-Score tested through N=336 |
| Optical VQE | 1-qubit (`2x2` active-space) | `/v1/solve/hamiltonian` and analytical TI (`/v1/solve/fep`) |
| Operating envelope | Room temperature (no cryogenics) | 3-wavelength optical bench with 3:1 chromatic fault rejection; 50 W PSU ceiling (15-25 W nominal) |

## 1. Architecture Class

Planck 2 is a Classical-Optical Hybrid processor. Multi-qubit Clifford and measurement-based stabilizer evolution runs in an `O(N^2)` classical control frame, paired with physical RGB laser, retarder, and photodiode measurements.

- It does **not** implement multi-qubit non-Gaussian entanglement.
- In Stage 4 (`stage4_qcvv_pygsti_rb_mirror.py`), CHSH Bell (`|S| = 1.4333 <= 2.0` in the reference run) and IBM Quantum Volume (`V_Q = 1`) act as negative controls. Multi-qubit non-Clifford interference circuits in Stage 5 (`fredkin`, `simon_n6`, `ising_n10`) fail as expected on a classical-optical hybrid architecture. Physical non-Gaussian multi-qubit entanglement is the Planck 3 hardware milestone.

## 2. Single-Qubit Gates vs. Multi-Qubit Width

- In Stage 4, `pyGSTi` (`smq1Q_XY`, CPTP fit) and 1-qubit Clifford Randomized Benchmarking (`m = 1..128`) compose single-qubit gates in the control frame before a single physical optical measurement per shot. Planck 2 has no optical recirculation cavity, so `m` RB gates do not correspond to `m` sequential optical passes.
- Multi-qubit mirror circuits (`2Q..32Q` in Stage 4) execute `N` physical optical pulses per shot, one per measured qubit.

## 3. QUBO and Ising Solver (Up to N=336)

Stages 1, 6, and 7 evaluate QUBO and Ising problems up to `N = 336` variables (`Q-Score = 336` in Stage 6). This solver runs on the device's on-board processor as an optically seeded hybrid QUBO/Ising accelerator, rather than 336 entangled quantum-annealing qubits.

## 4. Optical VQE and TI Control (Stage 8)

- Each VQE point solves a 2x2 (1-qubit) active-space Hamiltonian. The `<Z>` expectation (`p0`) comes from physical photodiode counts, while `<X>` is reconstructed from `p0` under pure-state coherence rather than a second basis-rotated optical measurement.
- For `HeH+`, the script logs both the error against the exact 2x2 subspace (`<= 0.0002 kcal/mol` in the reference run) and the truncation gap against the full 3x3 singlet FCI (`0.44 kcal/mol` at equilibrium and larger at stretched geometries).
- In the analytical TI check (`sub 8.5`), the hardware endpoint integrates `h11 - h00` per leg (`dg_a`, `dg_b`), whereas the script's reference field `exact_ddg` compares `ddg` against `E_gs(B) - E_gs(A) = -1.0`. Check `hw_dg_a` and `hw_dg_b` directly when verifying per-leg integration.

## 5. Lab Metrology Boundaries

- **NIST Randomness (Stage 2):** The script captures 2,048 raw bits (and ~507 Von Neumann bits) per run so the test completes in a few minutes. Official NIST SP 800-90B Entropy Source Validation requires at least 1,000,000 samples.
- **Energy-to-Solution (Stage 9):** Reported energy per solve is bounded analytically from measured hardware solve time multiplied by the 50 W PSU ceiling (`<= 230.8 J/solve` for `N = 336`) and the 15-25 W nominal draw window. Formal IEEE P3329 certification requires an inline AC watt-meter over an extended soak.
- **Independent Verification:** Once your API key is active, you can test live optical execution directly by contacting us during a scheduled slot while submitting a job, or by running custom unseen QASM circuits and QUBO matrices via `https://api.ojanvu.com`.
