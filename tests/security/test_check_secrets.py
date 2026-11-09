from check_secrets import scan_text

# Built at runtime so this file does not trigger the scanner itself.
ANTHROPIC_LIKE = "sk-" + "ant-" + "a" * 30
GENERIC_LIKE = "sk-" + "b" * 30


def test_anthropic_like_key_is_found() -> None:
    assert scan_text(f"KEY={ANTHROPIC_LIKE}\n") == [1]


def test_generic_key_is_found_with_line_number() -> None:
    assert scan_text(f"ok\nKEY={GENERIC_LIKE}\n") == [2]


def test_placeholder_values_are_ignored() -> None:
    text = "LITELLM_MASTER_KEY=sk-change-me\nANTHROPIC_API_KEY=replace-me\n"
    assert scan_text(text) == []


def test_plain_text_is_ignored() -> None:
    assert scan_text("nothing to see here\n") == []
