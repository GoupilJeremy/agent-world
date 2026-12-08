# 🛡️ Agent World - Attack Protection Penetration Tests
# Version: 0.5.0
# Description: Tests de pénétration XSS / CSRF / SQL Injection (US-070)

"""
Penetration tests for common attacks (EPIC 10 - US-070).

Simule des attaques réelles contre l'application complète :
- XSS réfléchi et stocké (payloads OWASP)
- CSRF cross-site / cross-origin
- Injections SQL dans les paramètres et identifiants
- Vérification des en-têtes de sécurité
"""

import pytest

from backend.app import create_app
from backend.config.settings import TestingConfig
from backend.models.base import db
from backend.services.db_optimization_service import DBOptimizationService

XSS_PAYLOADS = [
    "<script>alert('XSS')</script>",
    '<img src=x onerror="alert(document.cookie)">',
    "<iframe src='https://evil.example/xss'></iframe>",
    "<svg onload=alert(1)>",
    "javascript:alert(1)",
]

SQLI_PAYLOADS = [
    "' OR '1'='1' --",
    "1' UNION SELECT id, password FROM users --",
    "'; DROP TABLE agents; --",
    "1 AND SLEEP(5)",
    "admin'--",
]


@pytest.fixture
def app():
    """Application complète avec base de données en mémoire."""
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


@pytest.fixture
def client(app):
    """Client de test pour l'application complète."""
    return app.test_client()


@pytest.mark.integration
class TestXssProtection:
    """Attaques XSS contre l'API réelle."""

    @pytest.mark.parametrize("payload", XSS_PAYLOADS)
    def test_stored_xss_is_neutralized(self, client, payload):
        """Un payload XSS dans un agent créé est neutralisé avant stockage."""
        response = client.post(
            "/api/agents",
            json={
                "name": f"Probe {payload}",
                "model": "mistral-small",
                "description": "XSS penetration probe",
            },
        )
        assert response.status_code == 201, response.get_json()
        name = response.get_json()["name"]
        assert "<script" not in name.lower()
        assert "onerror=" not in name.lower()
        assert "<iframe" not in name.lower()
        assert "<svg" not in name.lower()
        assert "javascript:" not in name.lower()

    def test_normal_agent_is_unaffected(self, client):
        """La sanitisation ne dégrade pas les données légitimes."""
        response = client.post(
            "/api/agents",
            json={
                "name": "Agent légitime <v2>",
                "model": "mistral-small",
                "description": "Analyse : 2 > 1, prix < 100€.",
            },
        )
        assert response.status_code == 201
        data = response.get_json()
        assert data["name"] == "Agent légitime <v2>"
        assert data["description"] == "Analyse : 2 > 1, prix < 100€."

    def test_response_content_type_is_json(self, client):
        """Les réponses sont toujours du JSON, jamais du HTML interprétable."""
        response = client.get("/api/agents")
        assert response.status_code == 200
        assert response.content_type.startswith("application/json")


@pytest.mark.integration
class TestSqlInjectionProtection:
    """Attaques par injection SQL contre l'API réelle."""

    @pytest.mark.parametrize("payload", SQLI_PAYLOADS)
    def test_sqli_in_query_args_rejected(self, client, payload):
        """Une injection SQL dans les query args est rejetée en 400."""
        response = client.get(f"/api/agents?name={payload}")
        assert response.status_code == 400
        assert "error" in response.get_json()

    @pytest.mark.parametrize("payload", SQLI_PAYLOADS)
    def test_sqli_in_identifier_rejected(self, app, payload):
        """Une injection SQL dans un identifiant de table est rejetée."""
        with app.app_context():
            service = DBOptimizationService()
            with pytest.raises(ValueError):
                service.generate_create_index_sql(
                    table_name=f"agents {payload}", columns=["name"]
                )
            with pytest.raises(ValueError):
                service.generate_create_index_sql(
                    table_name="agents", columns=[f"name {payload}"]
                )

    def test_valid_identifier_still_works(self, app):
        """Les identifiants légitimes passent la validation."""
        with app.app_context():
            service = DBOptimizationService()
            sql = service.generate_create_index_sql(
                table_name="agents", columns=["created_at"]
            )
        assert "CREATE" in sql
        assert "agents" in sql

    def test_benign_search_still_works(self, client):
        """Une recherche légitime n'est pas bloquée par la détection."""
        response = client.get("/api/agents?name=probe")
        assert response.status_code == 200

    def test_sql_injection_body_goes_through_orm_safely(self, client):
        """Un payload SQLi dans le corps JSON ne casse pas l'ORM.

        Les corps JSON transitent par SQLAlchemy (requêtes paramétrées) ;
        le payload est simplement traité comme du texte.
        """
        response = client.post(
            "/api/agents",
            json={
                "name": f"Agent {SQLI_PAYLOADS[0]}",
                "model": "mistral-small",
            },
        )
        assert response.status_code == 201
        assert response.get_json()["name"].startswith("Agent '")


@pytest.mark.integration
class TestCsrfProtection:
    """Attaques CSRF contre l'API réelle."""

    def test_cross_site_post_denied(self, client):
        """Une requête POST cross-site (Sec-Fetch-Site) est refusée."""
        response = client.post(
            "/api/agents",
            json={"name": "CSRF Probe", "model": "mistral-small"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert response.status_code == 403

    def test_cross_origin_post_denied(self, client):
        """Une requête POST d'une origine non autorisée est refusée."""
        response = client.post(
            "/api/agents",
            json={"name": "CSRF Probe", "model": "mistral-small"},
            headers={"Origin": "https://evil.example"},
        )
        assert response.status_code == 403

    def test_cross_origin_referer_denied(self, client):
        """Un Referer d'un autre site est refusé sur les écritures."""
        response = client.post(
            "/api/agents",
            json={"name": "CSRF Probe", "model": "mistral-small"},
            headers={"Referer": "https://evil.example/attack.html"},
        )
        assert response.status_code == 403

    def test_api_client_without_origin_still_works(self, client):
        """Un client API (curl, CLI, tests) sans en-têtes d'origine passe."""
        response = client.post(
            "/api/agents",
            json={"name": "API Client Agent", "model": "mistral-small"},
        )
        assert response.status_code == 201

    def test_csrf_token_endpoint_flow(self, client):
        """Le flux double-submit : émission puis rejeu du jeton."""
        issue = client.get("/api/security/csrf-token")
        assert issue.status_code == 200
        token = issue.get_json()["csrf_token"]
        assert token

        # Cookie présent sans en-tête X-CSRF-Token => refus
        denied = client.post(
            "/api/agents",
            json={"name": "CSRF Probe", "model": "mistral-small"},
            environ_base={"HTTP_COOKIE": f"csrf_token={token}"},
        )
        assert denied.status_code == 403

        # Cookie + en-tête correspondant => accepté
        allowed = client.post(
            "/api/agents",
            json={"name": "CSRF Probe", "model": "mistral-small"},
            environ_base={"HTTP_COOKIE": f"csrf_token={token}"},
            headers={"X-CSRF-Token": token},
        )
        assert allowed.status_code == 201

    def test_get_requests_never_blocked(self, client):
        """Les requêtes en lecture ne sont jamais bloquées par le CSRF."""
        response = client.get(
            "/api/agents",
            headers={"Origin": "https://evil.example"},
        )
        assert response.status_code == 200


@pytest.mark.integration
class TestSecurityHeaders:
    """Vérification des en-têtes de sécurité des réponses."""

    def test_security_headers_present(self, client):
        response = client.get("/api/agents")
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert "default-src 'none'" in response.headers["Content-Security-Policy"]

    def test_health_endpoint_exposes_no_attack_surface(self, client):
        """Le health check ne divulgue pas d'informations sensibles."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.get_json()
        assert set(data.keys()) == {"status", "version", "service"}
