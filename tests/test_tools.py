import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(
    0,
    os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "plugins", "livekit-plugins-posthog")
    ),
)

from livekit.plugins.posthog.tools import PostHogQueryTools
from prism_tools import PostHogDualChannelTools


def test_tools_initialization():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:8080",
        room_name="prism-test-room",
    )
    assert tools.room_name == "prism-test-room"
    assert tools.language == "en"
    tool_list = tools.get_tools()
    assert len(tool_list) == 6
    assert tools.query_funnel is not None
    assert tools.query_errors is not None
    assert tools.query_retention is not None
    assert tools.query_hogql is not None
    assert tools.set_language is not None
    assert tools.transfer_sip_caller is not None


def test_upstream_query_tools_initialization():
    query_tools = PostHogQueryTools(
        personal_api_key="phx_test_key",
        project_id="12345",
        host="https://us.i.posthog.com",
    )
    assert query_tools.host == "https://us.posthog.com"
    assert len(query_tools.get_tools()) == 3
    assert query_tools.query_hogql is not None
    assert query_tools.query_event_counts is not None
    assert query_tools.query_errors is not None


def test_query_funnel_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",  # unreachable port
        room_name="prism-test-room",
    )

    speech_delta = asyncio.run(tools._query_funnel_impl(funnel_id="checkout_v2"))

    # Contract B invariants:
    # 1. Concise, conversational string
    # 2. Under 35 words (< 30 tokens)
    # 3. No raw markdown tables
    assert "checkout funnel" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_funnel_spanish_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
        language="es",
    )
    assert tools.language == "es"
    speech_delta = asyncio.run(tools._query_funnel_impl(funnel_id="checkout_v2"))
    assert "embudo de pago" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_errors_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
    )

    speech_delta = asyncio.run(tools._query_errors_impl(timeframe="24h"))
    assert "server errors" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_errors_spanish_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
        language="es",
    )

    speech_delta = asyncio.run(tools._query_errors_impl(timeframe="24h"))
    assert "errores de servidor" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_retention_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
    )

    speech_delta = asyncio.run(tools._query_retention_impl(cohort="weekly"))
    assert "retention" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_retention_spanish_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
        language="es",
    )

    speech_delta = asyncio.run(tools._query_retention_impl(cohort="weekly"))
    assert "retención de usuarios" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_hogql_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
    )

    speech_delta = asyncio.run(tools._query_hogql_impl(query="SELECT count() FROM events"))
    assert "HogQL" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_query_hogql_spanish_fallback():
    tools = PostHogDualChannelTools(
        gateway_url="http://localhost:9999",
        room_name="prism-test-room",
        language="es",
    )

    speech_delta = asyncio.run(tools._query_hogql_impl(query="SELECT count() FROM events"))
    assert "consulta HogQL" in speech_delta
    assert "|" not in speech_delta
    words = speech_delta.split()
    assert len(words) <= 35


def test_set_language_tool():
    tools = PostHogDualChannelTools(language="en")
    msg_es = asyncio.run(tools._set_language_impl("es"))
    assert tools.language == "es"
    assert "español" in msg_es

    msg_en = asyncio.run(tools._set_language_impl("en"))
    assert tools.language == "en"
    assert "English" in msg_en


def test_transfer_sip_caller_tool():
    tools = PostHogDualChannelTools(language="en")
    msg_en = asyncio.run(tools._transfer_sip_caller_impl(department="support"))
    assert "Transferring your call" in msg_en

    tools.language = "es"
    msg_es = asyncio.run(tools._transfer_sip_caller_impl(department="latam_engineering"))
    assert "Transfiriendo su llamada" in msg_es
