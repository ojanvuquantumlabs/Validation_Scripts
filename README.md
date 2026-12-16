# Ojanvu Planck 2 Hardware Validation Suite

This repository contains the live cloud validation scripts for the **Ojanvu Planck 2 Room-Temperature Quantum Computer** ([https://www.ojanvu.com](https://www.ojanvu.com) | [https://cloud.ojanvu.com](https://cloud.ojanvu.com)). Each benchmark submits OpenQASM circuits, QUBO/Ising matrices, linear systems, or VQE Hamiltonians over HTTPS to a physical Planck 2 device and writes raw JSON outputs (including public SHA-256 verifiable `oj_job_*` IDs at [https://cloud.ojanvu.com/verify](https://cloud.ojanvu.com/verify)) for independent review.

- **External Validators Start Here:** Read [VALIDATORS_GUIDE.md](VALIDATORS_GUIDE.md) for step-by-step instructions to run all 10 stages, official naming, BibTeX citation, GitHub topics, and how to get featured with your institution on [ojanvu.com/research/validations](https://www.ojanvu.com/research/validations/).
- **Using an AI Coding Agent?** Copy the ready-to-use master prompt from [AI_VALIDATOR_PROMPT.md](AI_VALIDATOR_PROMPT.md) (includes strict live-hardware rules and AI-assisted disclosure).
- **Ready-to-Use Report Template:** Copy [REPORT_TEMPLATE.md](REPORT_TEMPLATE.md) directly into your validation repository.
- **Technical Scope:** Read [SCOPE.md](SCOPE.md) before evaluating results so the hardware model and measurement boundaries are clear.

## System Specifications

| Capability | Supported Scope | Validated In |
| :--- | :--- | :--- |
| Programmable qubits (OpenQASM 2.0 / 3.0) | Up to 336 programmable qubits (full 336Q multi-qubit Clifford / MBQC stabilizer feedforward) | Stages 2, 3, 4, 5, 10 |
| Single-qubit gates (1Q, native optical) | `h`, `x`, `y`, `z`, `s`, `sdg`, `t`, `tdg`, `sx`, `sxdg`, `rx`, `ry`, `rz`, `p`, `u`, `u1..u3`, `id` | Stages 2, 3, 4, 5, 10 |
| Multi-qubit Clifford & control (native) | `cx`, `cz`, `swap`, `measure`, mid-circuit classical `if` feedforward | Stages 3, 4, 5, 10 |
| Multi-qubit non-Clifford (`Hybrid Execution`) | `cx`, `cz`, `rzz`, `cp`, `cu1`, `cphase`, `crz` (`k = 1..5` cut gates, up to 8 entangled qubits, automatic `cx; rz; cx -> rzz` fusion) | `hybrid_gate_knitting_verify.py`, Stages 4, 5 |
| QUBO / Ising & Cloud BQM solver | Up to 512 native dense all-to-all variables (`/v1/solve/qubo`, `/v1/solve/ising`; baseline scripts test through N=336) and up to 1,000,000 sparse Cloud BQM variables (`/v1/solve/qubo/hybrid`) | Stages 1, 6, 7, 9 |
| Coherent Linear Solver & Optical VQE | Up to 26x26 linear systems (`/v1/solve/linear`); 1-qubit (`2x2` active-space) VQE + analytical TI (`/v1/solve/hamiltonian`, `/v1/solve/fep`) | Stage 8, QOBLIB 03-birkhoff |
| Operating environment | Room temperature optical bench (no cryogenics), 50 W max PSU (15-25 W nominal) | Stages 2, 3, 9 |

See [SCOPE.md](SCOPE.md) for architecture and metrology boundaries (including single-qubit vs. multi-qubit optical pulsing and non-entangling limits).

## Layout

```text
Validation_Scripts/
├── run_validation.py        Sequential test runner (Stages 1 to 10)
├── setup_benchmarks.sh      Clones third-party suites and compiles NIST tools (macOS/Linux/WSL)
├── setup_benchmarks.ps1     Clones third-party suites for native Windows (Stages 1, 3-10)
├── requirements.txt         Python package dependencies
├── SCOPE.md                 Architecture boundaries and measurement notes
├── lib/
│   └── config.py            Environment, path, TLS, and API key helpers
├── benchmarks/
│   ├── stage1_bridge_and_solver.py
│   ├── stage2_optics_spam_rng.py
│   ├── stage3_qec_gkp_scaling.py
│   ├── stage4_qcvv_pygsti_rb_mirror.py
│   ├── stage5_gate_suites.py
│   ├── stage6_qscore.py
│   ├── stage7_qubo_ising_tts.py
│   ├── stage8_optical_vqe.py
│   ├── stage9_stability_energy.py
│   └── stage10_qubit_capacity.py
├── reference_results/       Reference JSON outputs from a full live run
└── results/                 Output directory created during local runs
```

## Validation Stages

| Stage | Script | Coverage |
| :---: | :--- | :--- |
| 1 | `stage1_bridge_and_solver.py` | API/Studio health check, 2-qubit Bell circuit, N=32 Ising/QUBO, N=336 Max-Cut |
| 2 | `stage2_optics_spam_rng.py` | SPAM readout confusion matrix, 13-point Born sweep, NIST SP 800-90B and SP 800-22 RNG tests |
| 3 | `stage3_qec_gkp_scaling.py` | 3:1 chromatic fault rejection, GKP Voronoi perturbation sweep, d=1/3/5 repetition scaling |
| 4 | `stage4_qcvv_pygsti_rb_mirror.py` | Sandia `pyGSTi` (CPTP), 1Q Clifford RB, mid-circuit MBQC teleportation, 2Q-32Q mirror circuits, CHSH, QV |
| 5 | `stage5_gate_suites.py` | OpenQASM circuits from PNNL QASMBench, QED-C, and MQT Bench |
| 6 | `stage6_qscore.py` | TNO-Quantum Q-Score Max-Cut (N=16..336) and Max-Clique (N=16..64) sweeps |
| 7 | `stage7_qubo_ising_tts.py` | QOBLIB MIS, QPLIB QUBO, dense Gaussian Ising spin-glass (N=16..336), TTS99 trials |
| 8 | `stage8_optical_vqe.py` | Optical VQE curves (H2, HeH+, LiH, active-space) and analytical TI control |
| 9 | `stage9_stability_energy.py` | 30-job longitudinal loop (Born-90, Bell-2Q, MaxCut-336), drift slope, P3329 energy bound |
| 10 | `stage10_qubit_capacity.py` | 336Q P/~P addressability, 336Q Hadamard & 1,008-qumode 3:1 telemetry, 64Q/128Q GHZ + 128Q BV, optical runtime scaling |

## Setup

Python 3.10 or newer, git, and the C++ build libraries for Stage 2's NIST SP 800-90B tools are required:

- macOS: `brew install libdivsufsort jsoncpp libomp openssl@3`
- Ubuntu/Debian: `sudo apt install build-essential libbz2-dev libdivsufsort-dev libjsoncpp-dev libssl-dev`

```bash
git clone https://github.com/ojanvuquantumlabs/Validation_Scripts.git
cd Validation_Scripts

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

./setup_benchmarks.sh
```

`setup_benchmarks.sh` downloads these external repositories into `external_benchmarks/` and compiles `ea_non_iid` and `ea_iid`:

- `usnistgov/SP800-90B_EntropyAssessment` (Stage 2)
- `pnnl/QASMBench` (Stage 5)
- `SRI-International/QC-App-Oriented-Benchmarks` (Stage 5)
- `munich-quantum-toolkit/bench` (Stage 5)
- `TNO-Quantum/qscore` (Stage 6)
- `ZIB-AOPT/QOBLIB` (`07-independentset` sparse checkout, Stage 7)
- `ml-uhh/qubo-benchmark` (Stage 7)

### Windows Setup (PowerShell)

Only **Stage 2** requires compiling NIST's C++ binary (`ea_non_iid`). All other stages (**1, 3, 4, 5, 6, 7, 8, 9, 10**) run natively on Windows:

```powershell
git clone https://github.com/ojanvuquantumlabs/Validation_Scripts.git
cd Validation_Scripts

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Clone external benchmark datasets for Stages 5, 6, and 7 (no C++ compiler needed)
.\setup_benchmarks.ps1

# Run all 9 native Windows stages (skipping Stage 2)
python run_validation.py --stages 1,3-10
```

- **Standalone stages (zero external repos needed):** `python run_validation.py --stages 1,3,4,8,9,10`
- **To run Stage 2 on Windows:** use **WSL (Ubuntu)** and run `sudo apt install -y build-essential libbz2-dev libdivsufsort-dev libjsoncpp-dev libssl-dev && bash setup_benchmarks.sh && python3 run_validation.py --stages 2`.

## Running Tests

Export your validator API key (or copy `.env.example` to `.env`, which is gitignored):

```bash
export OJANVU_API_KEY="your_api_key_here"
```

Preview resolved paths and commands without submitting jobs:

```bash
python3 run_validation.py --stages all --dry-run
```

Run a quick 3-stage check (bridge, optics/RNG, and VQE):

```bash
python3 run_validation.py --stages 1,2,8 --stop-on-fail
```

Run all 10 stages sequentially:

```bash
python3 run_validation.py --stages all --stop-on-fail
```

Stages must run sequentially because queued jobs execute on a single physical bench. Do not launch parallel terminals against the same API endpoint.

You can also run any stage directly:

```bash
python3 benchmarks/stage4_qcvv_pygsti_rb_mirror.py
```

### Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `OJANVU_API_KEY` | required | Validator API key (can also live in `./.env` or `OJANVU_ENV_FILE`) |
| `OJANVU_API_BASE` | `https://api.ojanvu.com` | Cloud API base URL |
| `OJANVU_DEVICE_ID` | `auto` | Optional: pin a specific device ID instead of using automatic cloud routing |
| `OJANVU_RESULTS_DIR` | `./results` | Directory for generated JSON and RNG binary files |
| `OJANVU_EXTERNAL_DIR` | `./external_benchmarks` | Location of cloned third-party benchmark suites |

## Reference Outputs

`reference_results/` holds the JSON outputs recorded from a complete 10-stage hardware run (`stage1_bridge_and_solver.json` through `stage10_qubit_capacity.json`). Each file includes per-circuit `job_id`s, counts, energies, and timing data for direct comparison against new runs in `results/`.
