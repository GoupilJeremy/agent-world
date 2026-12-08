# 🛡️ Agent World - Attack Protection Service Tests
# Version: 0.5.0
# Description: Tests unitaires pour la protection XSS/CSRF/SQL Injection (US-070)

"""
Unit tests for the AttackProtectionService (EPIC 10 - US-070).

Couvre la sanitisation XSS, la détection d'injection SQL, la validation
CSRF et la validation des identifiants SQL.
"""

import pytest
from flask import Flask, jsonify, request

from backend.services.attack_protection_service import (
    AttackProtectionService,
    generate_csrf_token,
    is_sql_injection,
    sanitize_payload,
    sanitize_text,
    validate_identifier,
)


@pytest.fixture
def service():
    """Service avec origine autorisée configurée."""
    return AttackProtectionService(allowed_origins=["https://app.example.com"])


@pytest.fixture
def app(service):
    """Application Flask minimale avec le service de protection actif."""
    app = Flask(__name__)
    app.config["TESTING"] = True
    service.init_app(app)

    @app.route("/api/echo", methods=["POST"])
    def echo():
        return jsonify(request.get_json(force=True))

    @app.route("/api/search")
    def search():
        return jsonify({"q": request.args.get("q", "")})

    @app.route("/outside", methods=["POST"])
    def outside():
        return jsonify({"ok": True})

    return app


@pytest.fixture
def client(app):
    """Client de test pour l'application protégée."""
    return app.test_client()


class TestSanitizeText:
    """Tests de la sanitisation XSS au niveau texte."""

    def test_script_tag_is_neutralized(self):
        result = sanitize_text("<script>alert('xss')</script>")
        assert "<script" not in result.lower()
        assert "alert" in result

    def test_event_handler_attribute_is_neutralized(self):
        result = sanitize_text('<img src=x onerror="alert(1)">')
        assert "onerror=" not in result.lower()

    def test_javascript_uri_is_neutralized(self):
        result = sanitize_text('<a href="javascript:alert(1)">click</a>')
        assert "javascript:" not in result.lower()

    def test_iframe_is_neutralized(self):
        result = sanitize_text("<iframe src='https://evil.example'></iframe>")
        assert "<iframe" not in result.lower()

    def test_normal_text_is_untouched(self):
        text = "Analyse ce rapport : le solde est < 100€ depuis 2 > 1."
        assert sanitize_text(text) == text

    def test_markdown_code_block_is_untouched(self):
        text = "Voici un exemple :\n```python\nprint('hello')\n```"
        assert sanitize_text(text) == text

    def test_case_insensitive(self):
        result = sanitize_text("<SCRIPT>alert(1)</SCRIPT>")
        assert "<script" not in result.lower()


class TestSanitizePayload:
    """Tests de la sanitisation récursive des payloads JSON."""

    def test_nested_dict_is_sanitized(self):
        payload = {
            "name": "Agent <script>alert(1)</script>",
            "config": {"prompt": "You are helpful", "webhook": "javascript:alert(1)"},
        }
        result = sanitize_payload(payload)
        assert "<script" not in result["name"].lower()
        assert "javascript:" not in result["config"]["webhook"].lower()
        assert result["config"]["prompt"] == "You are helpful"

    def test_list_is_sanitized(self):
        payload = ["ok", "<script>alert(1)</script>", {"inner": "<iframe src=x>"}]
        result = sanitize_payload(payload)
        assert "<script" not in result[1].lower()
        assert "<iframe" not in result[2]["inner"].lower()
        assert result[0] == "ok"

    def test_sensitive_keys_are_skipped(self):
        payload = {"password": "<script>alert(1)</script>", "name": "bob"}
        result = sanitize_payload(payload)
        assert result["password"] == "<script>alert(1)</script>"

    def test_document_content_keys_are_skipped(self):
        """Le contenu de document est rendu par le pipeline d'échappement
        de sortie ; la sanitisation d'entrée le corromprait."""
        raw = "<script>alert(1)</script>"
        payload = {"content": raw, "markdown": raw, "prompt": raw}
        result = sanitize_payload(payload)
        assert result["content"] == raw
        assert result["markdown"] == raw
        assert result["prompt"] == raw

    def test_non_string_scalars_pass_through(self):
        payload = {"count": 42, "ratio": 1.5, "flag": True, "none": None}
        assert sanitize_payload(payload) == payload


class TestSqlInjectionDetection:
    """Tests de la détection d'injection SQL."""

    @pytest.mark.parametrize(
        "payload",
        [
            "' OR '1'='1' --",
            "' OR 1=1--",
            "1 UNION SELECT username, password FROM users--",
            "'; DROP TABLE users; --",
            "1; DELETE FROM agents WHERE 1=1",
            "1 AND SLEEP(5)",
            "x' UNION SELECT * FROM information_schema.tables--",
            "1' AND BENCHMARK(5000000, MD5('test'))--",
            "admin'--",
        ],
    )
    def test_malicious_payloads_are_detected(self, payload):
        assert is_sql_injection(payload) is True

    @pytest.mark.parametrize(
        "value",
        [
            "select the best agent",
            "agent #42 -- notes",
            "normál text with accents",
            "email@example.com",
            "2026-08-26",
        ],
    )
    def test_benign_values_are_not_flagged(self, value):
        assert is_sql_injection(value) is False


class TestValidateIdentifier:
    """Tests de la validation des identifiants SQL."""

    def test_valid_identifiers(self):
        assert validate_identifier("agents") == "agents"
        assert validate_identifier("agent_history") == "agent_history"
        assert validate_identifier("Col_1") == "Col_1"

    @pytest.mark.parametrize(
        "name",
        [
            "agents; DROP TABLE users",
            "agents--",
            "agent name",
            "1agents",
            "agents(bonus)",
            "' OR 1=1",
            "",
            "agents;--",
            "table-with-dash",
        ],
    )
    def test_invalid_identifiers_raise(self, name):
        with pytest.raises(ValueError):
            validate_identifier(name)


class TestCsrfToken:
    """Tests de la génération de jetons CSRF."""

    def test_tokens_are_unique(self):
        tokens = {generate_csrf_token() for _ in range(100)}
        assert len(tokens) == 100

    def test_token_length(self):
        token = generate_csrf_token()
        assert 30 <= len(token) <= 100


class TestRequestProtection:
    """Tests des hooks de protection sur les requêtes HTTP."""

    def test_json_body_is_sanitized(self, client):
        response = client.post(
            "/api/echo",
            json={"name": "Bob <script>alert(1)</script>", "safe": "text"},
        )
        assert response.status_code == 200
        data = response.get_json()
        assert "<script" not in data["name"].lower()
        assert data["safe"] == "text"

    def test_sensitive_field_in_body_untouched(self, client):
        response = client.post(
            "/api/echo",
            json={"password": "<script>keep-me</script>"},
        )
        assert response.get_json()["password"] == "<script>keep-me</script>"

    def test_sql_injection_in_query_args_rejected(self, client):
        response = client.get("/api/search", query_string={"q": "' OR '1'='1' --"})
        assert response.status_code == 400
        assert "error" in response.get_json()

    def test_benign_query_args_allowed(self, client):
        response = client.get("/api/search", query_string={"q": "agent v2"})
        assert response.status_code == 200
        assert response.get_json()["q"] == "agent v2"

    def test_cross_site_request_denied(self, client):
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert response.status_code == 403

    def test_disallowed_origin_denied(self, client):
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            headers={"Origin": "https://evil.example"},
        )
        assert response.status_code == 403

    def test_allowed_origin_accepted(self, client):
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            headers={"Origin": "https://app.example.com"},
        )
        assert response.status_code == 200

    def test_disallowed_referer_denied(self, client):
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            headers={"Referer": "https://evil.example/attack"},
        )
        assert response.status_code == 403

    def test_no_origin_headers_allowed_for_api_clients(self, client):
        response = client.post("/api/echo", json={"name": "x"})
        assert response.status_code == 200

    def test_non_api_paths_are_not_protected(self, client):
        response = client.post(
            "/outside",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert response.status_code == 200

    def test_get_requests_not_blocked_by_csrf(self, client):
        response = client.get(
            "/api/search",
            headers={"Origin": "https://evil.example"},
        )
        assert response.status_code == 200

    def test_csrf_token_endpoint_issues_cookie(self, client):
        response = client.get("/api/security/csrf-token")
        assert response.status_code == 200
        token = response.get_json()["csrf_token"]
        assert token

    def test_cookie_without_header_token_denied(self, client):
        issue = client.get("/api/security/csrf-token")
        token = issue.get_json()["csrf_token"]
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            environ_base={"HTTP_COOKIE": f"csrf_token={token}"},
        )
        assert response.status_code == 403

    def test_double_submit_with_matching_header_allowed(self, client):
        issue = client.get("/api/security/csrf-token")
        token = issue.get_json()["csrf_token"]
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            environ_base={"HTTP_COOKIE": f"csrf_token={token}"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 200

    def test_mismatched_double_submit_denied(self, client):
        issue = client.get("/api/security/csrf-token")
        token = issue.get_json()["csrf_token"]
        response = client.post(
            "/api/echo",
            json={"name": "x"},
            environ_base={"HTTP_COOKIE": f"csrf_token={token}"},
            headers={"X-CSRF-Token": "forged-token"},
        )
        assert response.status_code == 403


class TestServiceConfiguration:
    """Tests de la configuration du service."""

    def test_disabled_service_blocks_nothing(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        disabled = AttackProtectionService(enabled=False)
        disabled.init_app(app)

        @app.route("/api/echo", methods=["POST"])
        def echo():
            return jsonify(request.get_json(force=True))

        client = app.test_client()
        response = client.post(
            "/api/echo",
            json={"name": "<script>alert(1)</script>"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert response.status_code == 200
        assert response.get_json()["name"] == "<script>alert(1)</script>"

    def test_service_registered_in_extensions(self, service):
        app = Flask(__name__)
        service.init_app(app)
        assert app.extensions["attack_protection_service"] is service
