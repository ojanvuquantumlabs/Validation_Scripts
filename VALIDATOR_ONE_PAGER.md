# Ojanvu Planck 2: External Validator Overview

We are inviting independent researchers, professors, and hardware groups to evaluate the **Ojanvu Planck 2** processor over our live cloud API (`https://api.ojanvu.com`).

Planck 2 is a room-temperature Classical-Optical Hybrid system multiplexing 1,008 orthogonal physical optical qumodes (3 wavelengths across 336 time-division slots, 3:1 chromatic redundancy) into **336 programmable logical qubits** inside a 50 W maximum power envelope.

## Hardware Scope & Boundaries

| Capability | Claimed Scope | Explicit Boundary |
| :--- | :--- | :--- |
| Physical optical qumodes | 1,008 qumodes per shot (3 WDM x 336 TDM) | Optical interlock aborts execution if light paths are blocked |
| Programmable logical qubits | 336 logical qubits (OpenQASM 2.0 `q[0..335]`) | Single-qubit gate suites (`pyGSTi`, RB) compile in the control frame before 1 physical readout; multi-qubit circuits (`2Q..336Q`) pulse every measured qubit optically |
| Multi-qubit Clifford / MBQC | Up to 128 correlated qubits (`O(N^2)` stabilizer frame + optical readout) | Classical-optical hybrid: **no native physical non-Gaussian entanglement** (`CHSH |S| <= 2.0` natively, `V_Q = 1`); physical multi-qubit entanglement is the Planck 3 milestone |
| Non-Clifford Gate Knitting (`Hybrid Execution`) | `k = 1..5` cut `CX`/`CZ` gates (up to 8 entangled qubits, packed into 336 physical optical wires) | Executes all 1-qubit subcircuits physically on Planck 2 and reconstructs entangled correlations via Mitarai-Fujii gate knitting; explicitly badged `Hybrid Execution` (`HYBRID_CIRCUIT_CUTTING`) |
| QUBO / Ising solver | Up to 336 variables (`/v1/solve/qubo`, `/v1/solve/ising`) | On-board optically seeded hybrid accelerator, not 336 entangled annealing qubits |
| Optical VQE | 1-qubit (`2x2`) active-space Hamiltonians + TI | Photodiode `⟨Z⟩` measurement + pure-state `⟨X⟩` reconstruction |

## Self-Validation Reference Baseline

All scripts and sanitized JSON outputs (with per-job IDs) are public in [ojanvuquantumlabs/Validation_Scripts](https://github.com/ojanvuquantumlabs/Validation_Scripts):

- **Capacity & 1,008-Qumode Proof (Stage 10, 3/3 repeat runs passed):** `336/336` complementary `P/~P` bit toggles (`99.90%-100.00%` accuracy), 336Q Hadamard `P(1)=0.4375` across `1,008` qubit measurements (`3,024` 3-carrier reads over 3 shots), `1.0000` correlation on 64Q/128Q GHZ, `99.84%-100.00%` bit accuracy on 128Q Bernstein-Vazirani, `1.014x` basis pulse-time scaling (`~89 ms/qubit-shot`).
- **Optics, SPAM & RNG (Stage 2):** Readout assignment fidelity `F_RO = 0.9975`; Born sweep `R^2 = 0.9612`; NIST SP 800-22 `10/10` on Von Neumann-debiased stream (note: official NIST ESV requires `>= 1,000,000` samples vs. `2,048` raw / `507` VN in this quick suite).
- **QEC & QCVV (Stages 3-5):** `13/14` analog GKP Voronoi points and `1.0000` `[[3,1,3]]` repetition fidelity; `pyGSTi (CPTP)` gate fidelity `0.9998`; Mirror `2Q-32Q` up to `1.0000`; `26` open-source circuits (`QED-C 0.9652`, `MQT 0.8979`, `QASMBench 0.6700`, with expected failures on non-Clifford multi-qubit interference).
- **Combinatorial, VQE & Stability (Stages 6-9):** TNO Q-Score `336`; beats simulated annealing on dense 256-variable (`-2.79%`) and 336-variable (`-0.41%`) Ising spin glasses; `H2` / `LiH` / active-space `2x2` VQE within `0.0049 kcal/mol` of exact `2x2` ground state; `30/30` longitudinal stability loop (`<= 230.8 J/solve` at 50 W PSU ceiling; exact wall power requires an inline AC watt-meter).

## Participating as an External Validator

1. **What you get:** A dedicated `OJANVU_API_KEY`, scheduled solo access to the physical bench, and full access to the Python/Node SDK (`ojanvu==1.0.6` on PyPI and npm) plus the open-source validation repo.
2. **Reproduce & probe blindly:** Run the automated suite (`python3 run_validation.py --stages all`) or submit your own unseen OpenQASM circuits and QUBO/Ising matrices to `https://api.ojanvu.com`.
3. **Optional live hardware check:** During a short video call, submit jobs from your machine while we physically block an optical channel to verify the hardware optical interlock in real time.

## Contact

- **Organization:** Ojanvu Quantum Labs
- **Repository:** https://github.com/ojanvuquantumlabs/Validation_Scripts
- **Email / Access Requests:** `contact@ojanvu.com`
