import os
import sys
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server import app

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "prism-web"


def test_token_endpoint():
    resp = client.get("/api/token?room=unit-test-room&identity=test-user&lang=es")
    assert resp.status_code == 200
    data = resp.json()
    assert "token" in data
    assert len(data["token"]) > 20
    assert data["room"] == "unit-test-room"
    assert data["identity"] == "test-user"
    assert data["lang"] == "es"


def test_sip_config_endpoint_redacts_secrets():
    resp = client.get("/api/sip/config")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "inbound_trunk" in data
    assert "dispatch_rule" in data
    assert data["dispatch_rule"]["rule"]["dispatchRuleIndividual"]["roomPrefix"] == "prism-sip-"
    assert data["inbound_trunk"]["trunk"]["auth_password"] == "***REDACTED***"


def test_cors_blocks_untrusted_origin_and_disables_credentials():
    allowed = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert allowed.headers.get("access-control-allow-credentials") is None

    untrusted = client.get("/health", headers={"Origin": "https://evil.example"})
    assert untrusted.headers.get("access-control-allow-origin") is None


def test_serve_index():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "PRISM" in resp.text
    assert "posthog-viz-card" in resp.text
    assert "prism-telemetry" in resp.text
    assert "function escapeHtml" in resp.text
