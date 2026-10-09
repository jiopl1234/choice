"""Implementation defaults and explicit per-provider environment overrides."""

import pytest
from choice.ai import AIConfig, ProviderConfig


def test_shared_limits_and_provider_overrides_preserve_legacy_positional_config() -> None:
    config = AIConfig.from_env(
        {
            "CHOICE_AI_MAX_QUEUE_SIZE": "7",
            "CHOICE_AI_QUOTA_WINDOW_SECONDS": "10",
            "CHOICE_AI_MAX_REQUESTS_PER_WINDOW": "20",
            "CHOICE_AI_MAX_TOKENS_PER_WINDOW": "10000",
            "CHOICE_AI_MAX_CONTEXT_BYTES": "1000",
            "CHOICE_AI_MAX_OUTPUT_TOKENS": "9000",
            "CHOICE_AI_DEFAULT_OUTPUT_TOKENS": "2000",
            "CHOICE_JEV_MAX_QUEUE_SIZE": "1",
            "CHOICE_JEV_MAX_REQUESTS_PER_WINDOW": "3",
            "CHOICE_LLM_MAX_OUTPUT_TOKENS": "8192",
            "CHOICE_LLM_MAX_CONCURRENCY": "2",
            "CHOICE_LLM_TIMEOUT_SECONDS": "15",
            "CHOICE_LLM_OUTPUT_TOKEN_PARAMETER": "max_completion_tokens",
        }
    )
    assert config.jev.max_queue_size == 1 and config.llm.max_queue_size == 7
    assert config.jev.max_requests_per_window == 3 and config.llm.max_requests_per_window == 20
    assert config.jev.max_output_tokens == 9000 and config.llm.max_output_tokens == 8192
    assert config.llm.max_concurrency == 2 and config.llm.timeout_seconds == 15
    assert config.llm.output_token_parameter == "max_completion_tokens"
    assert config.jev.output_token_parameter == "max_tokens"
    for provider in (config.jev, config.llm):
        assert provider.quota_window_seconds == 10
        assert provider.max_tokens_per_window == 10000
        assert provider.max_context_bytes == 1000
        assert provider.default_output_tokens == 2000
    legacy = ProviderConfig("secret", "https://model.invalid", "model", 20, 2, 1)
    assert legacy.timeout_seconds == 20 and legacy.max_concurrency == 2 and legacy.max_attempts == 1


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MAX_QUEUE_SIZE", "-1"),
        ("QUOTA_WINDOW_SECONDS", "inf"),
        ("MAX_REQUESTS_PER_WINDOW", "0"),
        ("MAX_TOKENS_PER_WINDOW", "0"),
        ("MAX_CONTEXT_BYTES", "0"),
        ("MAX_OUTPUT_TOKENS", "0"),
        ("DEFAULT_OUTPUT_TOKENS", "not-a-number"),
        ("OUTPUT_TOKEN_PARAMETER", "arbitrary-payload-key"),
    ],
)
def test_invalid_provider_limits_fail_configuration_without_echoing_raw_value(
    name: str,
    value: str,
) -> None:
    with pytest.raises(ValueError) as error:
        AIConfig.from_env({f"CHOICE_LLM_{name}": value})
    if value == "not-a-number":
        assert value not in str(error.value)
