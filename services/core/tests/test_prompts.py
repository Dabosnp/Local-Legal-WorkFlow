"""Plan 007 step 2: local prompt wording (D14) and the fixed cloud system prompt."""

import re

from llw_core.chat.prompt import SYSTEM_PROMPT
from llw_core.cloud.prompt import CLOUD_SYSTEM_PROMPT

LOCAL_SENTENCE = (
    "In questa modalità le richieste sono elaborate solo sul computer dello studio "
    "e non vengono inviate a servizi esterni."
)


def test_local_prompt_uses_the_d14_sentence_not_the_absolute_one() -> None:
    assert "nessun dato viene inviato a servizi esterni" not in SYSTEM_PROMPT
    assert LOCAL_SENTENCE in SYSTEM_PROMPT


def test_cloud_prompt_explains_placeholders_and_asks_to_keep_them() -> None:
    text = CLOUD_SYSTEM_PROMPT
    assert "[TIPO_N]" in text or "[PERSONA_1]" in text
    assert "invariat" in text
    assert re.search(r"italiano", text)


def test_cloud_prompt_is_a_plain_constant() -> None:
    assert isinstance(CLOUD_SYSTEM_PROMPT, str)
    for forbidden in ("{", "}", "%"):
        assert forbidden not in CLOUD_SYSTEM_PROMPT
    for word in ("anthropic", "claude", "openai", "litellm", "ollama", "qwen"):
        assert word not in CLOUD_SYSTEM_PROMPT.lower()
