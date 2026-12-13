# Ojanvu Planck 2: External Validator Overview

We are inviting independent researchers, professors, and hardware groups to evaluate the **Ojanvu Planck 2** processor over our live cloud API (`https://api.ojanvu.com`).

Planck 2 is a room-temperature Classical-Optical Hybrid system providing **336 programmable cloud qubits** (OpenQASM 2.0/3.0), **512 native dense all-to-all QUBO variables**, **up to 1,000,000 sparse Cloud BQM variables**, and a **26x26 coherent linear solver** inside a 50 W maximum power envelope.

## Hardware Scope & Boundaries

| Capability | Claimed Scope | Explicit Boundary |
| :--- | :--- | :--- |
| Programmable qubits (1Q native) | 336 programmable qubits (OpenQASM 2.0/3.0 `q[0..335]`; 1Q gates: `h, x, y, z, s, sdg, t, tdg, sx, sxdg, rx, ry, rz, p, u, u1..u3, id`) | Single-qubit gate suites (`pyGSTi`, RB) compile in the control frame before physical optical readout; multi-qubit circuits (`2Q..336Q`) pulse every measured qubit optically |
| Multi-qubit Clifford & control (native) | Up to 128 correlated qubits (`cx, cz, swap, measure, if` in `O(N^2)` stabilizer frame + optical readout) | Classical-optical hybrid: **no native physical non-Gaussian entanglement** (`CHSH |S| <= 2.0` natively, `V_Q = 1`); physical non-Gaussian entanglement and deep random `SU(4)` layers are the Planck 3 milestone |
| Non-Clifford Gate Knitting (`Hybrid Execution`) | `k = 1..5` cut entangling gates (`cx, cz, rzz, cp, cu1, cphase, crz`, automatic `cx; rz; cx -> rzz` fusion, up to 8 entangled qubits packed into 336 wires) | Executes all 1-qubit subcircuits physically on Planck 2 in 1 job and reconstructs entangled correlations via angle-dependent Mitarai-Fujii gate knitting; explicitly badged `Hybrid Execution` (`HYBRID_CIRCUIT_CUTTING`) |
| QUBO / Ising & Cloud BQM solver | Up to 512 native dense all-to-all variables (`/v1/solve/qubo`, `/v1/solve/ising`); up to 1,000,000 sparse Cloud BQM variables (`/v1/solve/qubo/hybrid`) | On-board optically seeded hybrid accelerator, not 512 entangled annealing qubits |
| Coherent Linear Solver & Optical VQE | Up to 26x26 linear systems (`/v1/solve/linear`); 1-qubit (`2x2`) active-space VQE + TI (`/v1/solve/hamiltonian`, `/v1/solve/fep`) | Optical `<Z>` measurement + pure-state `<X>` reconstruction for active-space VQE |

## Self-Validation Reference Baseline

All scripts and sanitized JSON outputs (with per-job IDs) are public in [ojanvuquantumlabs/Validation_Scripts](https://github.com/ojanvuquantumlabs/Validation_Scripts):

- **Capacity & 1,008-Qumode Proof (Stage 10, 3/3 repeat runs passed):** `336/336` complementary `P/~P` bit toggles (`99.90%-100.00%` accuracy), 336Q Hadamard `P(1)=0.4375` across `1,008` qubit measurements (`3,024` 3-carrier reads over 3 shots), `1.0000` correlation on 64Q/128Q GHZ, `99.84%-100.00%` bit accuracy on 128Q Bernstein-Vazirani, `1.014x` basis pulse-time scaling (`~89 ms/qubit-shot`).
- **Optics, SPAM & RNG (Stage 2):** Readout assignment fidelity `F_RO = 0.9975`; Born sweep `R^2 = 0.9612`; NIST SP 800-22 `10/10` on Von Neumann-debiased stream (note: official NIST ESV requires `>= 1,000,000` samples vs. `2,048` raw / `507` VN in this quick suite).
- **QEC & QCVV (Stages 3-5):** `13/14` analog GKP Voronoi points and `1.0000` `[[3,1,3]]` repetition fidelity; `pyGSTi (CPTP)` gate fidelity `0.9998`; Mirror `2Q-32Q` up to `1.0000`; `26` open-source circuits (`QED-C 0.9676`, `MQT 0.9009`, `QASMBench 0.7117`, including `teleportation_n3 0.9802` and `QEDC-QFT-3Q 0.9994` via `Hybrid Execution` gate knitting, with expected failures on `k > 5` non-Clifford interference).
- **Combinatorial, VQE & Stability (Stages 6-9):** TNO Q-Score `336`; beats simulated annealing on dense 256-variable (`-2.79%`) and 336-variable (`-0.41%`) Ising spin glasses; `H2` / `LiH` / active-space `2x2` VQE within `0.0049 kcal/mol` of exact `2x2` ground state; `30/30` longitudinal stability loop (`<= 230.8 J/solve` at 50 W PSU ceiling; exact wall power requires an inline AC watt-meter).

## Participating as an External Validator

1. **What you get:** A dedicated `OJANVU_API_KEY`, scheduled solo access to the physical bench, and full access to the official `ojanvu` Python and Node.js SDKs (on PyPI and npm) plus the open-source validation repo.
2. **Reproduce & probe blindly:** Run the automated suite (`python3 run_validation.py --stages all`) or submit your own unseen OpenQASM circuits and QUBO/Ising matrices to `https://api.ojanvu.com`.
3. **Optional live hardware check:** During a short video call, submit jobs from your machine while we physically block an optical channel to verify the hardware optical interlock in real time.

## Contact

- **Organization:** Ojanvu Quantum Labs
- **Repository:** https://github.com/ojanvuquantumlabs/Validation_Scripts
- **Email / Access Requests:** `contact@ojanvu.com`
