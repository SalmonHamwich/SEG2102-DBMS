# SEG2102 MongoDB scan selection

This project studies whether a fixed stored-sample selector can improve scan choice while preserving exact MongoDB query results. The current release validates the offline configuration. See the [research methodology](docs/research/METHODOLOGY.md) and the [offline validation record](evidence/M0_VALIDATION.txt).

## Offline setup

The verified environment is Python 3.14.7 on macOS arm64.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -B -m optimizer.config config/formal.json
.venv/bin/python -B -m unittest discover -s tests -v
```

The commands validate the project without a MongoDB service. The config contains non-secret settings. Nulls mark the pending database namespace and port, measured repetitions and p95 aggregation scope.

## Academic disclosure

Member B directed the research and approved the scope and publication. Codex assisted with repository analysis, the configuration validator, tests and documentation. Gemini and Antigravity independently reviewed the foundation. Historical feasibility observations and the corresponding limitations are described in the methodology.
