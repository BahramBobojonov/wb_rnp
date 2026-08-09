import json
from pathlib import Path


def test_railway_runs_hourly_without_restart_loop():
    config = json.loads(Path("railway.json").read_text(encoding="utf-8"))

    assert config["deploy"]["cronSchedule"] == "0 * * * *"
    assert config["deploy"]["restartPolicyType"] == "NEVER"


def test_docker_runs_pipeline_as_non_root_user():
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")

    assert "FROM python:3.13-slim" in dockerfile
    assert "USER app" in dockerfile
    assert 'CMD ["python", "-m", "wb_rnp.cli", "run"]' in dockerfile


def test_readme_documents_environment_names_without_example_secrets():
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "WB_ANALYTICS_TOKEN_MAIN" in readme
    assert "WB_PROMOTION_TOKEN_SECOND" in readme
    assert "WB_PRICES_TOKEN_THIRD" in readme
    assert "paste-token" not in readme.lower()


def test_sql_migration_is_packaged_with_the_python_module():
    pyproject = Path("pyproject.toml").read_text(encoding="utf-8")

    assert 'wb_rnp = ["sql/*.sql"]' in pyproject
