# External Validator Guide: Ojanvu Planck 2

This guide explains how independent researchers, university labs, and engineers can test the **Ojanvu Planck 2 Room-Temperature Quantum Computer** over **Ojanvu Quantum Cloud**, structure a reproducible public report, and get featured with full attribution on [ojanvu.com/research/validations](https://www.ojanvu.com/research/validations/).

---

## 1. Quick Start

1. **Create a Cloud Account & API Key:** Sign in at [https://cloud.ojanvu.com](https://cloud.ojanvu.com) and generate your API key (`oj_live_...`).
2. **Install the Latest SDK (`ojanvu v1.0.11+`):**
   ```bash
   pip install -U ojanvu numpy
   export OJANVU_API_KEY="oj_live_your_key_here"
   ```
3. **Run the Official Validation Suite or Your Own Workload:**
   ```bash
   python3 run_validation.py --all
   ```
   Or submit custom OpenQASM 2.0 circuits, dense QUBO matrices, sparse BQM graphs, linear systems, or batched circuits (`client.run_batch(...)` via `POST /v1/jobs/batch`).

---

## 2. Recommended Validation Tracks

You are welcome to run our reference suite, standard academic benchmarks, or your own industry use case. Popular tracks include:

| Track | What to Test on Planck 2 | Key Metrics to Report |
| :--- | :--- | :--- |
| **336-Qubit Circuit & Entanglement** | 336Q SPAM, Parallel Bell ZZ/XX/YY (168 pairs), 2D 16x21 Cluster State, 336Q GHZ + phase-flip negative controls, QEC codes | Pair fidelity, crosstalk delta, GME lower bound, TVD, `execution_mode`, hardware runtime |
| **QED-C Application-Oriented Benchmarks** | Bernstein-Vazirani, Deutsch-Jozsa, Hidden Shift (up to 336Q), QFT, QPE, Hamiltonian Simulation, QUOPS | Exact bitstring fidelity, Hellinger/polarization fidelity, depth vs. width |
| **512-Variable Native Dense QUBO** | All-to-all 500 to 512-variable QUBOs (130,816 couplings): Portfolio, 5G MIMO, BiqMac, QUBO-SVM, or custom matrices | Verified energy `x^T Q x`, comparison vs. matched CPU Simulated Annealing, runtime |
| **Large-Scale Sparse BQM (Up to 1M)** | `N = 200` to `10,000+` sparse MaxCut, QOBLIB, or Stanford Gset graphs via `/v1/solve/qubo/hybrid` | Energy / cut ratio vs. classical baselines (HiGHS, SA, Tabu), shot billing, runtime |
| **Coherent Linear Systems & VQE** | `Ax = b` up to `26x26` (`/v1/solve/linear`) and closed-loop VQE Hamiltonians (`client.solve_hamiltonian`) | Relative residual `||Ax-b||/||b||`, cosine fidelity, kcal/mol error vs. exact FCI |
| **Cloud Transport & Batching** | `POST /v1/jobs/batch` (up to 20 circuits/call), HTTP/2 keep-alive, concurrency | Wall-clock speedup, p50/p95 latency, zero HTTP 429s |

---

## 3. How to Publish a Verifiable Report

To make your results independently auditable by the quantum community, structure your public GitHub repository (or report folder) as follows:

```text
your-planck2-validation/
├── README.md                  # Executive summary + results table (use REPORT_TEMPLATE.md)
├── receipts_manifest.csv      # Columns: test_name, job_id, verify_url, shots, qubits, metric, time_s
├── scripts/                   # Reproducible Python / OpenQASM scripts
├── data/                      # Raw JSON/CSV outputs from Planck 2 and classical baselines
└── figures/                   # Clean charts (PNG + SVG/PDF)
```

### Verification Rules
- **Clickable SHA-256 Receipts:** Link every `oj_job_*` ID directly to the public verifier:
  `https://cloud.ojanvu.com/verify?job=<oj_job_id>`
- **Honest Scope:** Report both wins and any observed noise, roll-off, or limitations. Transparent reporting builds credibility for both your institution and Ojanvu.
- **No Secrets:** Never commit your `OJANVU_API_KEY`. Always read it from `os.environ["OJANVU_API_KEY"]`.

---

## 4. Official Naming, Links, Topics & Citation

Using consistent naming and links helps researchers, search engines, and AI indexing systems accurately connect your validation report to Ojanvu Planck 2:

- **Company:** `Ojanvu Quantum Labs` ([https://www.ojanvu.com](https://www.ojanvu.com))
- **Hardware:** `Ojanvu Planck 2 (Room-Temperature Quantum Computer)`
- **Cloud Platform:** `Ojanvu Quantum Cloud` ([https://cloud.ojanvu.com](https://cloud.ojanvu.com))
- **Public Receipt Verifier:** [https://cloud.ojanvu.com/verify](https://cloud.ojanvu.com/verify)
- **Official Benchmarks & Whitepaper:** [https://www.ojanvu.com/research/whitepapers/](https://www.ojanvu.com/research/whitepapers/)
- **Published Industry Use Cases (48 Live PoCs):** [https://www.ojanvu.com/usecases/](https://www.ojanvu.com/usecases/)
- **External Validations Hub:** [https://www.ojanvu.com/research/validations/](https://www.ojanvu.com/research/validations/)

### Recommended GitHub Repository Topics
Add these topics to your GitHub repository so other quantum researchers can discover your report:
`ojanvu`, `planck-2`, `room-temperature-quantum-computer`, `quantum-computing`, `quantum-benchmarking`, `openqasm`, `qubo`

### BibTeX Citation
```bibtex
@misc{ojanvu_planck2_2026,
  title        = {Ojanvu Planck 2: Room-Temperature Quantum Computer and Cloud Validation Suite},
  author       = {{Ojanvu Quantum Labs}},
  year         = {2026},
  howpublished = {\url{https://www.ojanvu.com/research/whitepapers/}},
  note         = {Live hardware cloud: https://cloud.ojanvu.com | Public SHA-256 verifier: https://cloud.ojanvu.com/verify}
}
```

---

## 5. Submit Your Report & Request Shot Credits

Once your report is published on GitHub, arXiv, or your institutional webpage:
1. Send your repository URL, name, role, and institution to **contact@ojanvu.com** (or submit via [ojanvu.com/contact](https://www.ojanvu.com/contact/)).
2. We will verify your `oj_job_*` receipts and permanently feature your report with full attribution on [https://www.ojanvu.com/research/validations/](https://www.ojanvu.com/research/validations/).
3. Need additional shot credits for a larger benchmark or academic paper? Email **contact@ojanvu.com** with your project scope and cloud email address.
