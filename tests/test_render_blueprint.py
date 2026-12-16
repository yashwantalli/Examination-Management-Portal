"""Guards for render.yaml: a typo here would only show up as a failed deploy."""
import os
import re

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def blueprint():
    with open(os.path.join(ROOT, "render.yaml"), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@pytest.fixture(scope="module")
def service(blueprint):
    (svc,) = blueprint["services"]
    return svc


def _env(service):
    return {item["key"]: item for item in service["envVars"]}


def test_service_is_the_docker_image_with_a_health_check(service):
    assert service["type"] == "web"
    assert service["runtime"] == "docker"
    assert service["healthCheckPath"] == "/health"
    assert service["autoDeployTrigger"] == "checksPass"


def test_every_env_var_is_one_the_app_actually_reads(service):
    with open(os.path.join(ROOT, "config.py"), encoding="utf-8") as fh:
        config_source = fh.read()
    read_by_app = set(re.findall(r'"((?:EMP_[A-Z_]+)|DATABASE_URL)"', config_source))
    unknown = set(_env(service)) - read_by_app
    assert not unknown, f"render.yaml sets variables config.py never reads: {unknown}"


def test_production_settings_that_validate_config_insists_on(service):
    env = _env(service)
    assert env["EMP_ENV"]["value"] == "production"
    assert env["EMP_SECRET_KEY"]["generateValue"] is True
    assert env["EMP_ADMIN_PASSWORD"]["sync"] is False  # asked for in the dashboard, never committed
    assert env["EMP_TRUST_PROXY"]["value"] == "1"
    assert "value" not in env["EMP_ADMIN_PASSWORD"]


def test_database_is_wired_in_and_sits_next_to_the_service(blueprint, service):
    (db,) = blueprint["databases"]
    source = _env(service)["DATABASE_URL"]["fromDatabase"]
    assert source == {"name": db["name"], "property": "connectionString"}
    assert db["region"] == service["region"]
    assert db["plan"]  # omitting it would silently create a paid database
