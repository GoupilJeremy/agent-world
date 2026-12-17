"""HTTP-level tests for the AI connectors (Mistral, OpenAI, Anthropic, compatible)."""

from unittest.mock import MagicMock, patch

import pytest

from backend.services.connectors.anthropic_connector import AnthropicConnector
from backend.services.connectors.base import AuthenticationError
from backend.services.connectors.mistral import MistralConnector
from backend.services.connectors.openai_compatible import OpenAICompatibleConnector
from backend.services.connectors.openai_connector import OpenAIConnector


def fake_response(status_code=200, payload=None):
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = payload or {}
    response.headers = {}
    response.raise_for_status.return_value = None
    return response


OPENAI_LIKE_PAYLOAD = {
    "model": "test-model",
    "choices": [
        {"message": {"role": "assistant", "content": "Hello!"}, "finish_reason": "stop"}
    ],
    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
}


class TestMistralConnector:
    def test_requires_api_key(self):
        connector = MistralConnector(api_key=None)
        import os

        saved = os.environ.pop("MISTRAL_API_KEY", None)
        try:
            with pytest.raises(AuthenticationError):
                connector.chat([{"role": "user", "content": "hi"}])
        finally:
            if saved:
                os.environ["MISTRAL_API_KEY"] = saved

    def test_chat_via_httpx(self):
        connector = MistralConnector(api_key="test-key")
        connector._client = None
        with patch(
            "httpx.post", return_value=fake_response(payload=OPENAI_LIKE_PAYLOAD)
        ):
            response = connector.chat(
                [{"role": "user", "content": "hi"}], model="mistral-tiny"
            )
        assert response.text == "Hello!"
        assert response.tokens_input == 5

    def test_generate_wraps_prompt(self):
        connector = MistralConnector(api_key="test-key")
        connector._client = None
        with patch(
            "httpx.post", return_value=fake_response(payload=OPENAI_LIKE_PAYLOAD)
        ):
            response = connector.generate("Say hi", model="mistral-tiny")
        assert response.text == "Hello!"

    def test_list_models(self):
        assert "mistral-tiny" in MistralConnector(api_key="k").list_models()

    def test_health_check_requires_key(self):
        connector = MistralConnector(api_key=None)
        assert connector.health_check() is False

    def test_health_check_with_key(self):
        connector = MistralConnector(api_key="k")
        with patch("httpx.get", return_value=fake_response()):
            assert connector.health_check() is True

    def test_rate_limit_is_raised(self):
        from backend.services.connectors.base import RateLimitError

        connector = MistralConnector(api_key="test-key")
        connector._client = None
        with patch("httpx.post", return_value=fake_response(status_code=429)):
            with pytest.raises(RateLimitError):
                connector.chat([{"role": "user", "content": "hi"}])

    def test_auth_error_is_raised(self):
        connector = MistralConnector(api_key="test-key")
        connector._client = None
        with patch("httpx.post", return_value=fake_response(status_code=401)):
            with pytest.raises(AuthenticationError):
                connector.chat([{"role": "user", "content": "hi"}])


class TestOpenAIConnector:
    def test_chat_via_httpx(self):
        connector = OpenAIConnector(api_key="test-key")
        connector._get_client = lambda: None
        with patch(
            "httpx.post", return_value=fake_response(payload=OPENAI_LIKE_PAYLOAD)
        ):
            response = connector.chat([{"role": "user", "content": "hi"}])
        assert response.text == "Hello!"

    def test_list_models(self):
        models = OpenAIConnector(api_key="k").list_models()
        assert len(models) > 0


class TestAnthropicConnector:
    def test_list_models(self):
        models = AnthropicConnector(api_key="k").list_models()
        assert len(models) > 0

    def test_health_check(self):
        assert AnthropicConnector(api_key="k").health_check() is True
        assert AnthropicConnector(api_key=None).health_check() is False


class TestOpenAICompatibleConnector:
    def test_chat_via_httpx(self):
        connector = OpenAICompatibleConnector(
            provider_name="groq",
            api_key="test-key",
            base_url="https://api.test.com/v1",
        )
        connector._get_client = lambda: None
        with patch(
            "httpx.post", return_value=fake_response(payload=OPENAI_LIKE_PAYLOAD)
        ):
            response = connector.chat([{"role": "user", "content": "hi"}])
        assert response.text == "Hello!"

    def test_unauthorized_raises(self):
        connector = OpenAICompatibleConnector(
            provider_name="groq", api_key="k", base_url="https://api.test.com/v1"
        )
        connector._get_client = lambda: None
        with patch("httpx.post", return_value=fake_response(status_code=401)):
            with pytest.raises(AuthenticationError):
                connector.chat([{"role": "user", "content": "hi"}])
