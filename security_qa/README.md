# Security and QA Module (`security_qa/`)

**Owner:** Member 7 — Security and QA

## Responsibilities
- Static security checks & Bandit/Semgrep runner integration (`security/`, `vulnerability/`)
- Secret scanning with masked evidence (`secrets/`)
- Dependency & Trivy scanner integration (`dependencies/`)
- License file inspection (`licenses/`)
- Prompt-injection & input-safety policies (`policies/`)
- Threat model synthesis from confirmed surfaces (`threat_model/`)
- Automated sandboxed test execution & pytest draft scaffolding (`testing/`, `test_generation/`, `coverage/`)

## Integrity Rules
- If Bandit, Semgrep, Trivy, or Docker is unavailable in the environment, record it in `scanners_unavailable` or `status=blocked`. Never fabricate scanner output or fake passing tests.
