# 🛡️ Agent World - Attack Protection Service
# Version: 0.5.0
# Description: Protection contre les attaques courantes (XSS, CSRF, SQL Injection)

"""
Attack Protection Service (EPIC 10 - US-070)

Protège l'application contre les attaques courantes :

- **XSS (Cross-Site Scripting)** : neutralisation des payloads HTML/JS
  dangereux dans les données entrantes avant stockage.
- **CSRF (Cross-Site Request Forgery)** : validation stricte de l'origine
  des requêtes modifiant l'état (Origin, Referer, Sec-Fetch-Site) et
  support du double-submit cookie pour les futures sessions par cookie.
- **SQL Injection** : détection des patterns d'injection dans les
  paramètres de requête et validation stricte des identifiants SQL
  interpolés dans les requêtes brutes.
"""

import html
import re
import secrets
from hmac import compare_digest
from typing import Any, Optional, Pattern

from flask import Flask, Response, request

# Clés dont les valeurs ne doivent pas être analysées/sanitisées
# (mots de passe, jetons, secrets - traités par hachage, jamais en SQL brut).
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "current_password",
        "new_password",
        "confirm_password",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "secret",
        "client_secret",
        "recovery_codes",
    }
)

# Champs transportant du contenu de document : ils sont rendus par le
# pipeline de preview qui échappe le HTML à la sortie (file_service).
# Les sanitiser en entrée corromprait les données légitimes
# (double échappement : "&lt;" deviendrait "&amp;lt;").
CONTENT_KEYS = frozenset(
    {
        "content",
        "body",
        "markdown",
        "html",
        "code",
        "source",
        "data",
        "text",
        "message",
        "prompt",
        "template",
        "template_content",
    }
)

# Patterns XSS dangereux : balises exécutables, URIs javascript/vbscript,
# attributs d'événements on*, expressions CSS dynamiques.
# Chaque règle associe un pattern à une stratégie de neutralisation.


def _escape_tag(match: "re.Match") -> str:
    """Échappe une balise HTML dangereuse en entités."""
    return html.escape(match.group(0))


def _neutralize_equals(match: "re.Match") -> str:
    """Neutralise un attribut d'événement on* (onerror= -> onerror&#61;)."""
    return match.group(0).replace("=", "&#61;")


def _neutralize_colon(match: "re.Match") -> str:
    """Neutralise une URI de schéma ou un appel dangereux (: -> &#58;)."""
    return match.group(0).replace(":", "&#58;").replace("(", "&#40;")


XSS_RULES: tuple = (
    (
        re.compile(
            r"<\s*/?\s*(?:script|iframe|object|embed|svg|base|link|meta)\b",
            re.IGNORECASE,
        ),
        _escape_tag,
    ),
    (
        re.compile(
            r"\bon(?:abort|blur|change|click|dblclick|drag\w*|error|focus(?:in|out)?|"
            r"input|key\w+|load|mouse\w+|pointer\w+|scroll|submit|toggle|wheel)\s*=",
            re.IGNORECASE,
        ),
        _neutralize_equals,
    ),
    (
        re.compile(r"(?:java|vb|live)\s*script\s*:", re.IGNORECASE),
        _neutralize_colon,
    ),
    (re.compile(r"data\s*:\s*text\s*/\s*html", re.IGNORECASE), _neutralize_colon),
    (re.compile(r"expression\s*\(", re.IGNORECASE), _neutralize_colon),
)

# Patterns SQL Injection forts : unions/dumps commentés, tautologies
# classiques, empilement de requêtes, fonctions de time-based blind.
SQLI_PATTERNS: tuple = (
    re.compile(r"\bunion\b[\s\S]{0,40}?\bselect\b", re.IGNORECASE),
    re.compile(r"\b(?:or|and)\b\s+['\"]?\d+['\"]?\s*=\s*['\"]?\d+", re.IGNORECASE),
    re.compile(
        r"['\"]\s*;\s*(?:drop|delete|insert|update|truncate|alter|create)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r";\s*(?:drop|delete|insert|update|truncate|alter|create)\b"
        r"\s+(?:table|from|into|database|index)\b",
        re.IGNORECASE,
    ),
    re.compile(r"--\s*$"),
    re.compile(r"/\*[\s\S]*\*/\s*$"),
    re.compile(r"\b(?:sleep|benchmark|pg_sleep|waitfor\s+delay)\s*\(", re.IGNORECASE),
    re.compile(r"\binformation_schema\b", re.IGNORECASE),
    re.compile(r"\bload_file\s*\(", re.IGNORECASE),
    re.compile(r"\bxp_cmdshell\b", re.IGNORECASE),
)

# Identifiant SQL valide : lettre ou underscore, puis alphanumérique.
IDENTIFIER_PATTERN: Pattern = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_TOKEN_BYTES = 32

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def sanitize_text(value: str) -> str:
    """Neutralise les payloads XSS dans une chaîne de caractères.

    Les fragments dangereux (balises script/iframe, attributs on*, URIs
    javascript:) sont neutralisés en entités HTML ; le texte ordinaire
    ("a < b", prose, code markdown) reste inchangé.

    Args:
        value: Chaîne entrante à sanitiser.

    Returns:
        Chaîne sanitisée, sûr pour stockage et rendu.
    """
    for pattern, neutralize in XSS_RULES:
        value = pattern.sub(neutralize, value)
    return value


def sanitize_payload(data: Any) -> Any:
    """Sanitise récursivement une structure JSON (dict, list, scalaires).

    Les clés sensibles (mot de passe, jetons) et les champs de contenu de
    document (rendus par le pipeline d'échappement de sortie) sont
    laissés intacts.

    Args:
        data: Donnée JSON décodée.

    Returns:
        Copie sanitisée de la donnée.
    """
    if isinstance(data, str):
        return sanitize_text(data)
    if isinstance(data, dict):
        return {
            key: (
                value
                if key.lower() in SENSITIVE_KEYS or key.lower() in CONTENT_KEYS
                else sanitize_payload(value)
            )
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [sanitize_payload(item) for item in data]
    return data


def is_sql_injection(value: str) -> bool:
    """Détecte les patterns d'injection SQL dans une valeur entrante.

    Args:
        value: Valeur de paramètre (query string, segment de chemin).

    Returns:
        True si un pattern d'injection SQL est détecté.
    """
    return any(pattern.search(value) for pattern in SQLI_PATTERNS)


def validate_identifier(name: str) -> str:
    """Valide un identifiant SQL (nom de table, colonne, index) avant
    interpolation dans une requête brute.

    Args:
        name: Identifiant à valider.

    Returns:
        L'identifiant validé.

    Raises:
        ValueError: Si l'identifiant contient des caractères interdits
            ou tente d'injecter du SQL.
    """
    if not name or not IDENTIFIER_PATTERN.match(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return name


def generate_csrf_token() -> str:
    """Génère un jeton CSRF cryptographiquement sûr.

    Returns:
        Jeton URL-safe de 256 bits.
    """
    return secrets.token_urlsafe(CSRF_TOKEN_BYTES)


class AttackProtectionService:
    """Service de protection contre XSS, CSRF et SQL Injection.

    Enregistré via :meth:`init_app`, il installe :

    - un hook ``before_request`` qui sanitise les corps JSON, rejette les
      paramètres contenant des patterns d'injection SQL et refuse les
      écritures cross-site issues de navigateurs ;
    - une route ``GET /api/security/csrf-token`` qui émet un jeton
      double-submit pour les clients utilisant des cookies.
    """

    def __init__(
        self,
        enabled: bool = True,
        sanitize_inputs: bool = True,
        detect_sql_injection: bool = True,
        csrf_protection: bool = True,
        allowed_origins: Optional[list] = None,
    ) -> None:
        """Initialise le service de protection.

        Args:
            enabled: Active l'ensemble des protections.
            sanitize_inputs: Sanitise les payloads JSON entrants (anti-XSS).
            detect_sql_injection: Rejette les paramètres suspects (anti-SQLi).
            csrf_protection: Valide l'origine des requêtes modifiantes.
            allowed_origins: Origines CORS autorisées (défaut : config Flask).
        """
        self.enabled = enabled
        self.sanitize_inputs = sanitize_inputs
        self.detect_sql_injection = detect_sql_injection
        self.csrf_protection = csrf_protection
        self.allowed_origins: list = allowed_origins or []
        self.app: Optional[Flask] = None

    # ------------------------------------------------------------------
    # Configuration / enregistrement
    # ------------------------------------------------------------------

    def init_app(self, app: Flask) -> None:
        """Enregistre les hooks de protection sur l'application Flask.

        Args:
            app: Application Flask à protéger.
        """
        self.app = app
        self.allowed_origins = self.allowed_origins or self._read_origins(app)
        app.extensions["attack_protection_service"] = self

        app.before_request(self.protect_request)
        app.after_request(self.add_security_headers)
        app.add_url_rule(
            "/api/security/csrf-token",
            endpoint="issue_csrf_token",
            view_func=self.issue_csrf_token,
            methods=["GET"],
        )

    @staticmethod
    def add_security_headers(response: Response) -> Response:
        """Ajoute les en-têtes de sécurité standards à chaque réponse."""
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'"
        )
        return response

    @staticmethod
    def _read_origins(app: Flask) -> list:
        """Lit les origines autorisées depuis la configuration Flask."""
        allowed = app.config.get("CORS_ORIGINS", [])
        if isinstance(allowed, str):
            allowed = [part.strip() for part in allowed.split(",") if part.strip()]
        return list(allowed)

    # ------------------------------------------------------------------
    # Hooks de protection
    # ------------------------------------------------------------------

    def protect_request(self) -> Optional[tuple]:
        """Point d'entrée ``before_request`` : applique les protections.

        Returns:
            Une réponse d'erreur (statut, corps) si la requête doit être
            bloquée, sinon None pour laisser la requête continuer.
        """
        if not self.enabled or request.method == "OPTIONS":
            return None

        error = None
        if request.path.startswith("/api/"):
            if self.detect_sql_injection:
                error = self._check_sql_injection()
            if error is None and self.csrf_protection:
                error = self._check_csrf()
            if error is None and self.sanitize_inputs:
                self._sanitize_request_data()
        return error

    def _check_sql_injection(self) -> Optional[tuple]:
        """Rejette les paramètres de requête contenant des injections SQL.

        Seuls les query args et segments de chemin sont analysés : les
        corps JSON transitent par l'ORM SQLAlchemy (requêtes
        paramétrées), et les clés sensibles sont exclues.

        Returns:
            Réponse 400 en cas de détection, sinon None.
        """
        candidates = list(request.args.items())
        view_args = request.view_args or {}
        candidates.extend((str(key), str(value)) for key, value in view_args.items())

        for key, value in candidates:
            if not isinstance(value, str) or key.lower() in SENSITIVE_KEYS:
                continue
            if is_sql_injection(value):
                return self._error("Invalid request parameter", 400)
        return None

    def _check_csrf(self) -> Optional[tuple]:
        """Valide l'origine des requêtes modifiant l'état (anti-CSRF).

        Règles appliquées aux méthodes non-sûres sur ``/api/`` :

        - ``Sec-Fetch-Site: cross-site`` (navigateur) => refus ;
        - ``Origin``/``Referer`` d'un hôte non autorisé => refus ;
        - présence d'un cookie de session ``csrf_token`` => le jeton
          doit être rejoué dans l'en-tête ``X-CSRF-Token`` (double submit).

        Les clients API purs (jeton ``Authorization``, aucune preuve
        d'origine navigateur) ne sont pas affectés : les jetons Bearer ne
        sont jamais envoyés automatiquement par les navigateurs.

        Returns:
            Réponse 403 en cas d'échec de validation, sinon None.
        """
        if request.method in SAFE_METHODS:
            return None

        sec_fetch_site = request.headers.get("Sec-Fetch-Site")
        if sec_fetch_site and sec_fetch_site not in {
            "same-origin",
            "same-site",
            "none",
        }:
            return self._error("Cross-site request denied", 403)

        origin = request.headers.get("Origin")
        if (
            origin
            and origin not in self.allowed_origins
            and not self._is_same_origin(origin)
        ):
            return self._error("Cross-origin write denied", 403)

        referer = request.headers.get("Referer")
        if referer and not self._is_same_origin(referer):
            return self._error("Cross-origin referer denied", 403)

        cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
        if cookie_token:
            header_token = request.headers.get(CSRF_HEADER_NAME, "")
            if not header_token or not compare_digest(cookie_token, header_token):
                return self._error("CSRF token mismatch", 403)

        return None

    def _sanitize_request_data(self) -> None:
        """Sanitise le corps JSON de la requête (anti-XSS).

        Le résultat remplace le cache interne de Werkzeug afin que tous
        les gestionnaires de routes lisent la version sanitisée.
        """
        if not request.is_json:
            return
        data = request.get_json(silent=True, cache=False)
        if data is None:
            return
        sanitized = sanitize_payload(data)
        request._cached_json = (sanitized, sanitized)

    # ------------------------------------------------------------------
    # Jeton CSRF (double submit)
    # ------------------------------------------------------------------

    def issue_csrf_token(self) -> Response:
        """Émet un jeton CSRF et le pose en cookie double-submit.

        Returns:
            Réponse JSON contenant le jeton, avec cookie httpOnly=False
            (lisible par le client pour être rejoué en en-tête).
        """
        if self.app is None:
            raise RuntimeError(
                "AttackProtectionService is not initialized; "
                "call init_app(app) first"
            )
        token = generate_csrf_token()
        response = self.app.make_response({"csrf_token": token})
        response.set_cookie(
            CSRF_COOKIE_NAME,
            token,
            httponly=False,
            samesite="Strict",
            secure=request.is_secure,
        )
        return response

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _is_same_origin(self, url: str) -> bool:
        """Vérifie qu'une URL (Origin/Referer) pointe vers l'hôte courant
        ou vers une origine explicitement autorisée."""
        host = request.host_url.rstrip("/")
        if url == host or url.startswith(host + "/"):
            return True
        return any(
            url == origin.rstrip("/") or url.startswith(origin.rstrip("/") + "/")
            for origin in self.allowed_origins
            if origin
        )

    @staticmethod
    def _error(message: str, status: int) -> tuple:
        """Construit une réponse d'erreur JSON."""
        return {"error": message}, status
