# Passive A/B results

This directory contains generated analysis, the full comparison manifest, CSV and
offline HTML/SVG charts. Raw per-run manifests/resources/health/logs and compressed
cycle data are in the neighboring `../ab-idle-5x60-2026-12-03.zip` archive.

Extract that archive into a new directory before running:

```powershell
.\.venv\Scripts\python.exe backend/tools/analyze_comparison.py EXTRACTED-DIRECTORY
```

Do not treat this idle-only comparison as validation of powered motion. Read
`docs/ab-idle-results.md` and `docs/passive-ab-comparison.md` for interpretation,
the measurement definitions and limits.
