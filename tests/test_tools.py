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


def test_transfer_sip_caller_executes_livekit_sip_api():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    transferred_requests = []

    class FakeSIPService:
        async def transfer_sip_participant(self, req):
            transferred_requests.append(req)
            return SimpleNamespace(status="ok")

    class FakeLiveKitAPI:
        def __init__(self):
            self.sip = FakeSIPService()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

    sip_caller = SimpleNamespace(
        identity="sip_+525550001234",
        attributes={"sip.phoneNumber": "+525550001234"},
    )
    fake_room = SimpleNamespace(
        remote_participants={"p1": sip_caller},
        local_participant=SimpleNamespace(publish_data=AsyncMock()),
    )

    tools = PostHogDualChannelTools(
        room_name="prism-sip-101",
        livekit_room=fake_room,
        language="es",
        sip_transfer_to="sip:latam-eng@livekit.cloud",
        livekit_api_factory=FakeLiveKitAPI,
    )

    msg = asyncio.run(tools._transfer_sip_caller_impl(department="latam_engineering"))
    assert "Transfiriendo su llamada" in msg
    assert len(transferred_requests) == 1
    req = transferred_requests[0]
    assert req.room_name == "prism-sip-101"
    assert req.participant_identity == "sip_+525550001234"
    assert req.transfer_to == "sip:latam-eng@livekit.cloud"
    assert req.play_dialtone is True


def test_transfer_sip_caller_handles_failed_transfer_status():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from livekit.protocol.sip import SIPTransferStatus

    class FailingSIPService:
        async def transfer_sip_participant(self, req):
            return SimpleNamespace(
                status=SIPTransferStatus.STS_TRANSFER_FAILED,
                reason="STR_REJECTED",
            )

    class FakeLiveKitAPI:
        def __init__(self):
            self.sip = FailingSIPService()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

    sip_caller = SimpleNamespace(
        identity="sip_+18005550199",
        attributes={"sip.phoneNumber": "+18005550199"},
    )
    fake_room = SimpleNamespace(
        remote_participants={"p1": sip_caller},
        local_participant=SimpleNamespace(publish_data=AsyncMock()),
    )

    tools = PostHogDualChannelTools(
        room_name="prism-sip-102",
        livekit_room=fake_room,
        language="en",
        livekit_api_factory=FakeLiveKitAPI,
    )

    msg = asyncio.run(tools._transfer_sip_caller_impl(department="support"))
    assert "Unable to complete the phone transfer" in msg


def test_extract_latency_telemetry_packets():
    from agent import extract_latency_telemetry

    class MockEOU:
        type = "eou_metrics"
        end_of_utterance_delay = 0.135

    class MockSTT:
        type = "stt_metrics"
        duration = 0.142

    class MockLLM:
        type = "llm_metrics"
        ttft = 0.195

    class MockTTS:
        type = "tts_metrics"
        ttfb = 0.168

    assert extract_latency_telemetry(MockEOU())["vad_eou_delay_ms"] == 135.0
    assert extract_latency_telemetry(MockSTT())["stt_ttfb_ms"] == 142.0
    assert extract_latency_telemetry(MockLLM())["llm_ttft_ms"] == 195.0
    assert extract_latency_telemetry(MockTTS())["tts_ttfb_ms"] == 168.0
