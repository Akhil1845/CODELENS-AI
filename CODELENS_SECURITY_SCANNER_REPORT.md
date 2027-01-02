# CodeLens AI — Security Scanner Report

**Task:** `UNASSIGNED-04`  
**Owner:** AKHIL / Project Owner

| Scanner | Installed Locally | Live Execution Result | Automated Tests |
| --- | --- | --- | --- |
| **Bandit** (`.venv\Scripts\bandit.exe`) | **Yes** | Executed against vulnerable Python fixture (`shell=True`); returned real findings (`Bandit B404`, `B607`, `B602`) | `test_bandit_live_and_semgrep_trivy_parsing_and_errors` (**Passed**) |
| **Semgrep** | **No** (`pip install semgrep` / Linux Docker) | Gracefully reported unavailable with install hint (`all_external_available: False`) | JSON parsing + malformed JSON error handling tested (**Passed**) |
| **Trivy** | **No** (`winget install AquaSecurity.Trivy`) | Gracefully reported unavailable with install hint | JSON CVE parsing + `TimeoutExpired` handling tested (**Passed**) |

**Code Fix Applied:** Replaced the slow 5s `bandit --version` subprocess probe in `security_qa/security/static_scanners.py` with `importlib.util.find_spec("bandit")` + `.venv` binary resolution.
