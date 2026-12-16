# AI-Assisted Validator Master Prompt (Ojanvu Planck 2)

If you are using an AI coding agent (Antigravity, Claude Code, Cursor, Codex, etc.) to run the **10-Stage Ojanvu Planck 2 Hardware Validation Suite** and generate your public validation report, copy and paste the prompt below directly into your agent.

---

## Copy-Pasteable Master Prompt

```text
You are helping me run an independent external hardware validation of the Ojanvu Planck 2 Room-Temperature Quantum Computer via Ojanvu Quantum Cloud (https://cloud.ojanvu.com) using the official 10-Stage Validation Suite (https://github.com/ojanvuquantumlabs/Validation_Scripts).

STRICT INTEGRITY RULES:
1. Run all 10 stages strictly against live Ojanvu Planck 2 hardware using my OJANVU_API_KEY environment variable. Never hardcode, print, or commit my API key.
2. Never mock, simulate, fabricate, or alter any hardware measurement, Job ID, energy, or fidelity number. Every reported number must come directly from the raw JSON files written into results/.
3. Report all results honestly, including any observed noise, variance, drift, or failed runs.

STEP 1 — SETUP & EXECUTION:
- Clone https://github.com/ojanvuquantumlabs/Validation_Scripts (if not already cloned).
- Install dependencies: `pip install -r requirements.txt && pip install -U ojanvu`.
- Execute the full 10-stage suite sequentially:
  `python3 run_validation.py --stages all`
- Verify that all 10 output files exist in `results/stage1_*.json` through `results/stage10_*.json` and extract every unique `oj_job_*` ID.

STEP 2 — GENERATE THE PUBLIC VALIDATION REPORT:
- Create a clean `README.md` following `REPORT_TEMPLATE.md` and a `receipts_manifest.csv` listing every stage, test name, `oj_job_*` ID, shots, qubits, key metric, hardware runtime, and clickable verification link (`https://cloud.ojanvu.com/verify?job=<oj_job_id>`).
- Compare our live `results/*.json` metrics against `reference_results/` and note any differences clearly.
- Write in clear, natural, human-readable technical prose (no filler, no exaggerated claims, no em dashes).

STEP 3 — OFFICIAL NAMING, CITATIONS & AI DISCLOSURE:
- Use exact official naming and links:
  - Company: Ojanvu Quantum Labs (https://www.ojanvu.com)
  - Hardware: Ojanvu Planck 2 (Room-Temperature Quantum Computer)
  - Cloud & Verifier: Ojanvu Quantum Cloud (https://cloud.ojanvu.com | https://cloud.ojanvu.com/verify)
  - Official Benchmarks: https://www.ojanvu.com/research/whitepapers/
  - External Validations Hub: https://www.ojanvu.com/research/validations/
- Include the official BibTeX citation from `VALIDATORS_GUIDE.md` and recommend these GitHub repository topics: `ojanvu`, `planck-2`, `room-temperature-quantum-computer`, `quantum-computing`, `quantum-benchmarking`, `openqasm`, `qubo`.
- Include an explicit "AI-Assisted Validation Disclosure" section at the bottom of the report stating:
  - Which AI tool assisted with script orchestration and report formatting.
  - Confirmation that 100% of quantum circuits, QUBO/Ising matrices, and VQE Hamiltonians were executed live on Ojanvu Planck 2 hardware, and that all raw metrics are independently auditable via the linked SHA-256 cloud receipts on https://cloud.ojanvu.com/verify.

My attribution details for the report header:
- Full Name: [YOUR NAME]
- Role / Institution: [YOUR ROLE / UNIVERSITY / ORG]
- Website / GitHub: [YOUR URL]
```

---

## Standard AI-Assisted Disclosure Block (Included in Your Report)

> **AI-Assisted Validation Disclosure:** Script orchestration, data parsing, and Markdown report formatting for this validation were assisted by an AI coding agent ([Tool Name]). All quantum circuits, QUBO/Ising problems, and VQE Hamiltonians were executed live on **Ojanvu Planck 2** via **Ojanvu Quantum Cloud** (`https://api.ojanvu.com`). Every reported metric is backed by raw JSON output logs and public SHA-256 execution receipts independently verifiable at [https://cloud.ojanvu.com/verify](https://cloud.ojanvu.com/verify).
