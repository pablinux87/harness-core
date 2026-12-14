# Knowledge Pilot fixtures (Phase 2.5.2) — SYNTHETIC ONLY

**100% fictional corpus.** No real ACME/client/tenant/credential data.

## STATUS (2026-09-30)

- `corpus/` and `adversarial-corpus/` are **ACTIVE test fixtures** — the knowledge
  root used by `core/context/tests/run_tests.sh` and consumed by the context suite
  (`test_context_resolution.py`, `test_context_adversarial_v2.py`,
  `test_step1_discovery_vs_scope.py`, `test_step2_informational_retrieval.py`) and
  by `core/context/cli.py` as the default corpus. **Do not delete them.**
  Cross-client / adversarial isolation coverage lives in
  `test_context_adversarial_v2.py` (the replacement for the removed pilot evaluator).
- `indexes/` and `adversarial-indexes/` are **derived** (gitignored; regenerable).
  Rebuild retrieval indexes with:
  `cd ~/harness-devops && PYTHONPATH=. python -m core.retrieval.cli rebuild`

## Decommissioned (2026-09-30)

`run_pilot.sh` and `evaluate_pilot.py` were removed at HARNESS PRO closure:
no active consumers, no unique data (`results/` was empty), and their coverage is
superseded by the context test suite above. They carried pre-cutover paths
(`scripts/harness_env.sh`, `.venv`, `/mnt/d/AGENT`) and were not part of any suite.

## Layout

```text
tests/knowledge-pilot/
├── README.md                 (this file)
├── corpus/                   (ACTIVE fixture — Markdown SoT for the pilot)
├── adversarial-corpus/       (ACTIVE fixture — adversarial cases)
├── indexes/                  (derived; disposable, gitignored)
├── adversarial-indexes/      (derived; disposable, gitignored)
└── results/                  (derived; evaluation output, gitignored)
```

## Constraints

Never point a pilot run at the real Knowledge or client trees
(`knowledge/`, `D:\ACME`). The fixtures are synthetic and isolated.
