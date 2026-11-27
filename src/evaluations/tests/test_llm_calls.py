from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.test import SimpleTestCase

from llm.services import LLMConfigData, LLMService


def make_config() -> LLMConfigData:
    return LLMConfigData(
        id=uuid4(),
        name="Config",
        model_name="reasoning-model",
        api_key="test-key",
        base_prompt="tutor",
        temperature=0.7,
        max_completion_tokens=1000,
        is_default=True,
        is_active=True,
    )


class GenerateWithToolsTemperatureTests(SimpleTestCase):
    def _mock_client(self):
        client = MagicMock()
        response = MagicMock()
        choice = MagicMock()
        choice.message.content = "ok"
        choice.message.tool_calls = []
        choice.finish_reason = "stop"
        response.choices = [choice]
        response.usage.total_tokens = 5
        client.chat.completions.create.return_value = response
        return client

    @patch("llm.services.OpenAI")
    def test_temperature_is_omitted_by_default(self, mock_openai):
        client = self._mock_client()
        mock_openai.return_value = client

        LLMService.generate_with_tools(
            llm_config=make_config(),
            messages=[{"role": "user", "content": "hi"}],
            available_functions=[],
        )

        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs)

    @patch("llm.services.OpenAI")
    def test_temperature_is_available_for_other_callers(self, mock_openai):
        client = self._mock_client()
        mock_openai.return_value = client

        LLMService.generate_with_tools(
            llm_config=make_config(),
            messages=[{"role": "user", "content": "hi"}],
            available_functions=[],
            include_temperature=True,
        )

        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["temperature"], 0.7)
