# External Validator Guide: Reproducing the 10-Stage Planck 2 Suite

This guide gives independent researchers, university labs, and engineers exact instructions to run the **10-Stage Ojanvu Planck 2 Hardware Validation Suite** externally on **Ojanvu Quantum Cloud**, publish a reproducible report with public SHA-256 receipts, and get featured with your institution on [ojanvu.com/research/validations](https://www.ojanvu.com/research/validations/).

---

## 1. Setup & Quick Start

1. **Get an API Key:** Create an account at [https://cloud.ojanvu.com](https://cloud.ojanvu.com) and generate your API key (`oj_live_...`).
2. **Clone & Install Dependencies:**
   ```bash
   git clone https://github.com/ojanvuquantumlabs/Validation_Scripts.git
   cd Validation_Scripts
   pip install -r requirements.txt
   pip install -U ojanvu
   export OJANVU_API_KEY="oj_live_your_key_here"
   ```
3. **Run All 10 Stages Sequentially (or Selected Stages):**
   ```bash
   # Run the full 10-stage suite
   python3 run_validation.py --stages all

   # Or run a subset (e.g., Stages 1 to 5, or specific stages)
   python3 run_validation.py --stages 1-5
   python3 run_validation.py --stages 1,2,10
   ```
   Every stage automatically writes its raw hardware telemetry and `oj_job_*` IDs into `results/stage<N>_*.json`.

---

## 2. The 10 Validation Stages

| Stage | Script (`benchmarks/`) | Output File (`results/`) | What It Validates on Planck 2 |
| :---: | :--- | :--- | :--- |
| **1** | `stage1_bridge_and_solver.py` | `stage1_bridge_and_solver.json` | Cloud Bridge & QUBO/Ising Solver (`N = 1..336`) |
| **2** | `stage2_optics_spam_rng.py` | `stage2_optics_spam_rng.json` | Optical SPAM Readout, Born Sweep & NIST SP 800-90B/22 |
| **3** | `stage3_qec_gkp_scaling.py` | `stage3_qec_gkp_scaling.json` | Chromatic QEC, GKP Voronoi & Distance Scaling |
| **4** | `stage4_qcvv_pygsti_rb_mirror.py` | `stage4_qcvv_pygsti_rb_mirror.json` | QCVV: pyGSTi (CPTP), RB, Dynamic MBQC, Mirror & CHSH/QV |
| **5** | `stage5_gate_suites.py` | `stage5_gate_suites.json` | Open Gate Suites: QASMBench, QED-C & MQT Bench |
| **6** | `stage6_qscore.py` | `stage6_qscore.json` | TNO-Quantum Q-Score (`N = 16..336`) |
| **7** | `stage7_qubo_ising_tts.py` | `stage7_qubo_ising_tts.json` | QOBLIB, QPLIB, Dense Ising & TTS99 |
| **8** | `stage8_optical_vqe.py` | `stage8_optical_vqe.json` | Optical VQE (`H2`, `HeH+`, `LiH`, Active Space) & TI Control |
| **9** | `stage9_stability_energy.py` | `stage9_stability_energy.json` | Longitudinal Stability, Drift & P3329 Energy Bound |
| **10** | `stage10_qubit_capacity.py` | `stage10_qubit_capacity.json` | Qubit & Qumode Capacity (`64Q`, `128Q`, `336Q`) |

You can compare your live `results/*.json` directly against our baseline logs in `reference_results/`.

---

## 3. How to Publish Your Independent Report

1. Copy [REPORT_TEMPLATE.md](REPORT_TEMPLATE.md) as the `README.md` of your public GitHub repository (or report folder).
2. Include your raw `results/stage1_*.json` through `results/stage10_*.json` files (never commit your `OJANVU_API_KEY`).
3. Link every `oj_job_*` ID directly to the public SHA-256 verifier:
   `https://cloud.ojanvu.com/verify?job=<oj_job_id>`
4. Report all 10 stages honestly, including any variance, noise, or anomalies observed.

---

## 4. Official Naming, Links, GitHub Topics & Citation

Use consistent naming and links in your README, paper, or blog post so researchers and search engines can connect your validation directly to Ojanvu Planck 2:

- **Company:** `Ojanvu Quantum Labs` ([https://www.ojanvu.com](https://www.ojanvu.com))
- **Hardware:** `Ojanvu Planck 2 (Room-Temperature Quantum Computer)`
- **Cloud Platform:** `Ojanvu Quantum Cloud` ([https://cloud.ojanvu.com](https://cloud.ojanvu.com))
- **Public Receipt Verifier:** [https://cloud.ojanvu.com/verify](https://cloud.ojanvu.com/verify)
- **Official Benchmarks & Whitepaper:** [https://www.ojanvu.com/research/whitepapers/](https://www.ojanvu.com/research/whitepapers/)
- **External Validations Hub:** [https://www.ojanvu.com/research/validations/](https://www.ojanvu.com/research/validations/)

### Recommended GitHub Topics
`ojanvu`, `planck-2`, `room-temperature-quantum-computer`, `quantum-computing`, `quantum-benchmarking`, `openqasm`, `qubo`

### BibTeX Citation
```bibtex
@misc{ojanvu_planck2_validation_2026,
  title        = {Ojanvu Planck 2: 10-Stage Room-Temperature Quantum Hardware Validation Suite},
  author       = {{Ojanvu Quantum Labs}},
  year         = {2026},
  howpublished = {\url{https://github.com/ojanvuquantumlabs/Validation_Scripts}},
  note         = {Live hardware cloud: https://cloud.ojanvu.com | Public SHA-256 verifier: https://cloud.ojanvu.com/verify}
}
```

---

## 5. Submit Your Report & Request Shot Credits

Once your 10-stage results are published on GitHub or your institutional webpage:
1. Email your repository link, full name, role, and institution to **contact@ojanvu.com** (or submit at [ojanvu.com/contact](https://www.ojanvu.com/contact/)).
2. We will verify your `oj_job_*` receipts and permanently feature your report with full credit on [https://www.ojanvu.com/research/validations/](https://www.ojanvu.com/research/validations/).
3. Need extra shot credits to complete all 10 stages? Reply or email **contact@ojanvu.com** with your cloud account email.
