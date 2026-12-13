# Planck 2 Validation Scope

This document defines what Planck 2 claims physically and how to interpret the benchmark outputs in this suite. Validators are encouraged to submit blind circuits and matrices of their own alongside running the scripts in `benchmarks/`.

## Supported System Limits

| Parameter | Limit / Specification | Notes |
| :--- | :--- | :--- |
| Programmable qubits (OpenQASM 2.0 / 3.0) | Up to 336 programmable qubits (128Q Clifford / MBQC) | 336Q register readout verified in Stage 10; correlated multi-qubit Clifford / MBQC stabilizer feedforward up to 128Q verified via 64Q/128Q GHZ and 128Q BV in Stage 10 and 32Q mirror circuits in Stage 4 |
| Single-qubit gates (1Q, native) | `h`, `x`, `y`, `z`, `s`, `sdg`, `t`, `tdg`, `sx`, `sxdg`, `rx`, `ry`, `rz`, `p`, `u`, `u1`, `u2`, `u3`, `id` | Native physical optical execution across up to 336 programmable qubits |
| Multi-qubit Clifford & control (native) | `cx`, `cz`, `swap`, `measure`, classical `if` | Native stabilizer feedforward up to 128 correlated qubits |
| Multi-qubit non-Clifford (`Hybrid Execution`) | `cx`, `cz`, `rzz`, `cp`, `cu1`, `cphase`, `crz` (plus automatic `cx; rz; cx -> rzz` fusion) | Parallel-Packed Physical Gate Knitting (`k = 1..5` cuts, up to 8 entangled qubits, packed into 336 physical wires in 1 job), explicitly badged `Hybrid Execution` |
| QUBO / Ising & Cloud BQM solver | Up to 512 native dense all-to-all variables; up to 1,000,000 sparse Cloud BQM variables | `/v1/solve/qubo`, `/v1/solve/ising`, `/v1/solve/qubo/hybrid`; Stage 6 baseline tests through N=336 (TNO Q-Score 512 verified on native 512 core) |
| Coherent Linear Solver & Optical VQE | Up to 26x26 linear systems (`/v1/solve/linear`); 1-qubit (`2x2` active-space) VQE + TI (`/v1/solve/hamiltonian`, `/v1/solve/fep`) | Verified on Stage 8 and 40/40 QOBLIB `03-birkhoff` instances |
| Operating envelope | Room temperature (no cryogenics) | Ambient optical bench; 50 W PSU ceiling (15-25 W nominal) |

## 1. Architecture Class & Hybrid Circuit Cutting

Planck 2 is a room-temperature Classical-Optical Hybrid processor. Multi-qubit Clifford and measurement-based stabilizer evolution runs in an `O(N^2)` classical control frame paired with physical optical measurements.

- It does **not** claim native physical multi-qubit non-Gaussian entanglement. Physical non-Gaussian multi-qubit entanglement is the Planck 3 hardware milestone.
- On native execution without circuit cutting, CHSH Bell (`|S| <= 2.0`) and IBM Quantum Volume (`V_Q = 1`) act as negative controls, and deeper multi-qubit non-Clifford interference circuits (`fredkin`, `simon_n6`, `ising_n10` in Stage 5) fail as expected on a classical-optical hybrid architecture.
- **Hybrid Execution (Parallel-Packed Physical Gate Knitting):** For OpenQASM 2.0/3.0 circuits containing `k = 1..5` non-Clifford entangling gates (`cx`, `cz`, `rzz`, `cp`, `cu1`, `cphase`, `crz`, up to 8 entangled qubits), the Planck 2 compiler automatically applies pre-cut peephole fusion (`cx; rz(theta); cx -> rzz(theta)`) and decomposes each entangling gate via published Mitarai-Fujii (2021) / Piveteau-Sutter (2023) angle-dependent 6-channel gate knitting with bit-flip readout twirling. All deduplicated 1-qubit subcircuits are packed side-by-side onto Planck 2's 336-qubit physical optical register and executed in a single physical hardware run, followed by classical quasiprobability recombination and probability simplex projection. Every such run is explicitly tagged `execution_mode: "HYBRID_CIRCUIT_CUTTING"` (`Hybrid Execution` badge in the UI and SDK) so native optical behavior and hybrid reconstructed entanglement are never conflated.
- Verified live on Planck 2 (`alpha`, `benchmarks/hybrid_gate_knitting_verify.py`, Stage 4.5, Stage 5):
  - `k = 1` CHSH Bell settings: `|S| = 2.7667` in official Stage 4.5 (97.8% of ideal `2.8284`, single-circuit fidelity `0.9987`).
  - `k = 2` PNNL QASMBench `teleportation_n3` (`F_H = 0.9802`, up from `0.4003`), 3-qubit GHZ + rotations (`F = 0.9993`), 2-qubit `cx-rz-cx` VQE (`F = 0.9981`, fused to `k = 1`, 26 wires), 3-qubit `CZ + T + RY` (`F = 0.9994`), 3-qubit native `rzz + crz` (`F = 0.9995`).
  - `k = 3` Official `QEDC-QFT-3Q` (`F = 0.9994`, `3x cu1`), 3-qubit triangle QAOA (`F = 0.9998`), 3-qubit 6-`CX` QAOA (`3x cx-rz-cx` fused to 3 `rzz`, 54 wires, `F = 0.9886`), 4-qubit entangled chain (`F = 0.9936`).
  - `k = 4` 5-qubit entangled chain (`F = 0.9839`, `TVD = 0.0302`).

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
