from unittest.mock import Mock

from devops.deployment.iac_validation import validate_kubernetes_manifest, validate_terraform_syntax


def test_kubernetes_structural_validation() -> None:
    valid = validate_kubernetes_manifest("apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: example\n")
    assert valid["valid"] and valid["scope"] == "structural"
    assert not validate_kubernetes_manifest("apiVersion: v1\nkind: Pod\nmetadata: {}")['valid']
    assert not validate_kubernetes_manifest("[broken")['valid']
    assert not validate_kubernetes_manifest("---\n")['valid']


def test_terraform_unavailable_is_not_valid(monkeypatch) -> None:
    monkeypatch.setattr("devops.deployment.iac_validation.shutil.which", lambda _: None)
    result = validate_terraform_syntax('resource "x" "y" {}')
    assert result["valid"] is None and result["status"] == "unavailable"


def test_terraform_runs_only_offline_syntax_check(monkeypatch) -> None:
    monkeypatch.setattr("devops.deployment.iac_validation.shutil.which", lambda _: "/usr/bin/terraform")
    run = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr("devops.deployment.iac_validation.subprocess.run", run)
    assert validate_terraform_syntax('resource "x" "y" {}')["valid"] is True
    assert run.call_args.args[0][1:4] == ["fmt", "-write=false", "-no-color"]
    run.return_value.returncode = 1
    assert validate_terraform_syntax("invalid {")["valid"] is False
