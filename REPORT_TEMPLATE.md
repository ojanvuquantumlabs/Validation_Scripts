# 10-Stage External Hardware Validation Report: Ojanvu Planck 2

**Validator:** [Your Full Name]  
**Role / Institution:** [Your Role, Lab, University, or Organization]  
**Hardware Tested:** [Ojanvu Planck 2 (Room-Temperature Quantum Computer)](https://www.ojanvu.com/systems/planck-2/) via [Ojanvu Quantum Cloud](https://cloud.ojanvu.com)  
**Suite Executed:** [ojanvuquantumlabs/Validation_Scripts](https://github.com/ojanvuquantumlabs/Validation_Scripts) (`Stages 1–10`)  
**Date:** [Month Year]

---

## 1. Executive Summary
[2 to 3 sentences summarizing your external execution of the 10-stage validation suite on Ojanvu Planck 2, total live jobs and shots executed, and overall pass/fail summary.]

---

## 2. 10-Stage Verified Results & Public SHA-256 Receipts

| Stage | Validation Suite | Status | Key Measured Metric | Representative Cloud Receipt |
| :---: | :--- | :---: | :--- | :--- |
| **1** | Cloud Bridge & QUBO/Ising Solver (`N=1..336`) | PASS | [e.g. Energy / Gap] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **2** | Optical SPAM, Born Sweep & NIST RNG | PASS | [e.g. F_RO = 0.9975] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **3** | Chromatic QEC, GKP Voronoi & Distance Scaling | PASS | [e.g. Logical Survival] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **4** | QCVV: pyGSTi (CPTP), RB, MBQC, Mirror & CHSH | PASS | [e.g. 1Q Fidelity / CHSH] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **5** | Open Gate Suites (QASMBench, QED-C, MQT) | PASS | [e.g. Mean Hellinger] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **6** | TNO-Quantum Q-Score (`N=16..336`) | PASS | [e.g. Max Q-Score] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **7** | QOBLIB, QPLIB, Dense Ising & TTS99 | PASS | [e.g. vs. CPU SA] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **8** | Optical VQE (`H2`, `HeH+`, `LiH`) & TI Control | PASS | [e.g. kcal/mol Error] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **9** | Longitudinal Stability, Drift & Energy Bound | PASS | [e.g. 30/30 Completion] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| **10** | Qubit & Qumode Capacity (`64Q`, `128Q`, `336Q`) | PASS | [e.g. 336/336 Channels] | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |

---

## 3. Observations & Notes
- **Verified Highlights:** [List key observations]
- **Anomalies / Variance:** [Note any drift, failed shots, or edge cases honestly]

---

## 4. Reproduction Command
```bash
git clone https://github.com/ojanvuquantumlabs/Validation_Scripts.git
cd Validation_Scripts
pip install -r requirements.txt && pip install -U ojanvu
export OJANVU_API_KEY="oj_live_your_key_here"
python3 run_validation.py --stages all
```

---

## 5. Official Links
- **Ojanvu Quantum Labs:** https://www.ojanvu.com
- **Ojanvu Quantum Cloud:** https://cloud.ojanvu.com
- **Public SHA-256 Receipt Verifier:** https://cloud.ojanvu.com/verify
- **Testing & Validation Reports Hub:** https://www.ojanvu.com/research/validations/
