# Independent Hardware Validation Report: Ojanvu Planck 2

**Validator:** [Your Full Name]  
**Role / Affiliation:** [Your Role, Lab, University, or Open-Source Project]  
**Hardware Tested:** [Ojanvu Planck 2 (Room-Temperature Quantum Computer)](https://www.ojanvu.com/systems/planck-2/) via [Ojanvu Quantum Cloud](https://cloud.ojanvu.com)  
**SDK Version:** `ojanvu v1.0.11`  
**Date:** [Month Year]

---

## 1. Executive Summary
[2 to 4 sentences summarizing what you tested on Ojanvu Planck 2, total live jobs and shots run, key quantitative outcomes, and how Planck 2 compared to your classical baseline.]

---

## 2. Workloads & Experimental Setup
- **Problem / Benchmark:** [e.g., 336-qubit multi-basis entanglement, 512-variable dense QUBO, QED-C, or domain use case]
- **Dataset / Reference Paper:** [Cite public dataset URL and peer-reviewed paper DOI]
- **Classical Baseline:** [e.g., Matched CPU Simulated Annealing, HiGHS MILP, exact statevector/Clifford simulator]
- **Hardware Access:** Remote execution on Ojanvu Quantum Cloud (`https://api.ojanvu.com`)

---

## 3. Verified Live Results & Public SHA-256 Receipts

Every result below can be independently verified on [Ojanvu Quantum Cloud Verifier](https://cloud.ojanvu.com/verify):

| Test / Workload | Width / Scale | Shots | Planck 2 Result | Classical Baseline | Hardware Time | Verifiable Cloud Receipt |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| [Example: 336Q Bell XX] | 336Q | 128 | `+0.9985` | Ideal `+1.0000` | `3.43 s` | [oj_job_xxxxxxxx](https://cloud.ojanvu.com/verify?job=oj_job_xxxxxxxx) |
| [Example: 512-Var Dense QUBO] | 512 vars | 64 | `-241.60` | CPU SA `-238.10` | `1.24 s` | [oj_job_yyyyyyyy](https://cloud.ojanvu.com/verify?job=oj_job_yyyyyyyy) |

---

## 4. Key Observations & Honest Limitations
- **Strengths Observed:** [e.g., Native 512-variable dense QUBO with zero graph splitting, 336Q multi-basis entanglement, room-temperature operation]
- **Limitations / Edge Cases:** [Document any noise, shot variance, or parameter sensitivity honestly]

---

## 5. Reproduction Instructions
```bash
pip install -U ojanvu numpy
export OJANVU_API_KEY="oj_live_your_key_here"
python3 scripts/run_benchmark.py
```

---

## 6. References & Official Links
- **Ojanvu Quantum Labs:** https://www.ojanvu.com
- **Ojanvu Quantum Cloud:** https://cloud.ojanvu.com
- **Public SHA-256 Receipt Verifier:** https://cloud.ojanvu.com/verify
- **Official Benchmarks & Whitepaper:** https://www.ojanvu.com/research/whitepapers/
- **Testing & Validation Reports Hub:** https://www.ojanvu.com/research/validations/
