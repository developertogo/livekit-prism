import os
import sys
from unittest.mock import MagicMock

sys.path.insert(
    0,
    os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "plugins", "livekit-plugins-posthog")
    ),
)

from livekit.plugins.posthog.feature_flags import PostHogFeatureFlags
from livekit.plugins.posthog.models import PostHogQueryResult


def test_models_dataclasses():
    result = PostHogQueryResult(
        columns=["event", "total"],
        results=[["$pageview", 48200]],
        has_more=False,
        hogql="SELECT event, count() AS total FROM events GROUP BY event",
    )
    assert result.columns == ["event", "total"]
    assert result.results == [["$pageview", 48200]]
    assert result.has_more is False


def test_feature_flags_evaluation():
    mock_evaluated = MagicMock()
    mock_evaluated.is_enabled.return_value = True
    mock_evaluated.get_flag.return_value = "variant-b"
    mock_evaluated.get_flag_payload.return_value = "You are an analytical assistant."

    mock_client = MagicMock()
    mock_client.evaluate_flags.return_value = mock_evaluated

    flags = PostHogFeatureFlags(client=mock_client, default_distinct_id="session-user-1")

    # Boolean flag via PostHog v7 evaluate_flags
    assert flags.is_feature_enabled("beta_funnel_tool") is True
    mock_client.evaluate_flags.assert_any_call(
        "session-user-1",
        person_properties=None,
        flag_keys=["beta_funnel_tool"],
    )
    mock_evaluated.is_enabled.assert_called_with("beta_funnel_tool", default_value=False)

    # Multivariate flag
    assert flags.get_feature_flag("llm_model_choice") == "variant-b"
    mock_evaluated.get_flag.assert_called_with("llm_model_choice")

    # Prompt variant payload
    prompt = flags.get_prompt_variant(
        "system_prompt_experiment", fallback_prompt="Default prompt"
    )
    assert prompt == "You are an analytical assistant."
    mock_evaluated.get_flag_payload.assert_called_with("system_prompt_experiment")


def test_feature_flags_offline_fallback():
    # Null client / offline fallback
    flags = PostHogFeatureFlags(api_key="", client=None)

    assert flags.is_feature_enabled("any_flag", default=False) is False
    assert flags.is_feature_enabled("any_flag", default=True) is True
    assert (
        flags.get_prompt_variant("prompt_exp", fallback_prompt="Default fallback")
        == "Default fallback"
    )
