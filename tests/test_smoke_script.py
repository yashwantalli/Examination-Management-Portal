"""Run the post-deploy smoke test against a real HTTP server started from the test app."""
import importlib.util
import os
import threading

import pytest
from werkzeug.serving import make_server

from app import create_app, init_database
from config import TestConfig
from models import db

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "smoke_test.py")


def _load_script():
    spec = importlib.util.spec_from_file_location("smoke_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def live_url():
    class Cfg(TestConfig):
        ADMIN_EMAIL = "smoke-admin@emp.local"
        ADMIN_PASSWORD = "Smoke-Test-123"

    app = create_app(Cfg)
    with app.app_context():
        # On a shared PostgreSQL test database an earlier test may have left an admin behind;
        # start from empty tables so this app's own admin account is the one that exists.
        db.drop_all()
        init_database(app)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=5)
    with app.app_context():
        db.session.remove()
        db.drop_all()


def test_every_check_passes_against_a_healthy_app(live_url):
    results = _load_script().run(live_url, "smoke-admin@emp.local", "Smoke-Test-123")
    failures = [r for r in results if not r[1]]
    assert not failures, failures
    assert len(results) >= 12


def test_script_reports_failure_for_a_wrong_admin_password(live_url):
    results = _load_script().run(live_url, "smoke-admin@emp.local", "not-the-password")
    assert any(name == "admin can sign in" and not ok for name, ok, _ in results)


def test_script_reports_failure_when_nothing_is_listening():
    results = _load_script().run("http://127.0.0.1:9")
    assert results == [("site is reachable", False, results[0][2])]
