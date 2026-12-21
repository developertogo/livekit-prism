import asyncio
import json
import logging
import os
import sys
import time
from typing import Any

from dotenv import load_dotenv

# Ensure local plugin directory is discoverable
plugins_path = os.path.join(os.path.dirname(__file__), "plugins", "livekit-plugins-posthog")
if plugins_path not in sys.path:
    sys.path.insert(0, plugins_path)

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentSession,
    AutoSubscribe,
    JobContext,
    WorkerOptions,
    cli,
)
from livekit.agents.metrics import EOUMetrics, LLMMetrics, STTMetrics, TTSMetrics
from livekit.plugins import openai, posthog, silero
from prism_tools import PostHogDualChannelTools

load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("prism-agent")

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "ws://127.0.0.1:7880")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")

TELEMETRY_TOPIC = "prism-telemetry"


def extract_latency_telemetry(event: Any) -> dict[str, Any] | None:
    """Extracts a millisecond voice latency telemetry packet from a LiveKit MetricsCollectedEvent."""
    m = (
        event.metrics
        if getattr(event, "type", None) == "metrics_collected" and hasattr(event, "metrics")
        else event
    )

    packet: dict[str, Any] = {
        "type": "latency_telemetry",
        "timestamp": int(time.time()),
    }

    metrics_type = str(getattr(m, "type", m.__class__.__name__)).lower()
    if isinstance(m, EOUMetrics) or "eou" in metrics_type:
        delay = getattr(m, "end_of_utterance_delay", None)
        if delay is None:
            return None
        packet["metric"] = "eou"
        packet["vad_eou_delay_ms"] = round(float(delay) * 1000.0, 1)
        return packet

    if isinstance(m, STTMetrics) or "stt" in metrics_type:
        dur = getattr(m, "duration", None)
        if dur is None:
            return None
        packet["metric"] = "stt"
        packet["stt_ttfb_ms"] = round(float(dur) * 1000.0, 1)
        return packet

    if isinstance(m, LLMMetrics) or "llm" in metrics_type:
        ttft = getattr(m, "ttft", None)
        if ttft is None:
            ttft = getattr(m, "time_to_first_token", None)
        if ttft is None:
            return None
        packet["metric"] = "llm"
        packet["llm_ttft_ms"] = round(float(ttft) * 1000.0, 1)
        return packet

    if isinstance(m, TTSMetrics) or "tts" in metrics_type:
        ttfb = getattr(m, "ttfb", None)
        if ttfb is None:
            return None
        packet["metric"] = "tts"
        packet["tts_ttfb_ms"] = round(float(ttfb) * 1000.0, 1)
        return packet

    return None


def publish_latency_telemetry(
    room: Any,
    event: Any,
    pending_tasks: set[asyncio.Task[Any]],
) -> None:
    """Streams live voice latency metrics to browser clients over the prism-telemetry topic."""
    if not room or not hasattr(room, "local_participant") or not room.local_participant:
        return
    packet = extract_latency_telemetry(event)
    if packet is None:
        return

    try:
        payload = json.dumps(packet).encode("utf-8")
        loop = asyncio.get_running_loop()
        task = loop.create_task(
            room.local_participant.publish_data(
                payload,
                reliable=True,
                topic=TELEMETRY_TOPIC,
            )
        )
        pending_tasks.add(task)
        task.add_done_callback(pending_tasks.discard)
    except Exception as exc:
        logger.debug("[Prism Telemetry] Failed to publish latency telemetry: %s", exc)


async def entrypoint(ctx: JobContext):
    logger.info("Connecting agent to room: %s", ctx.room.name)
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    # 1. Wait for initial participant if room is empty, then detect language & SIP attributes
    if not ctx.room.remote_participants and hasattr(ctx, "wait_for_participant"):
        await ctx.wait_for_participant()

    initial_lang = "en"
    for participant in ctx.room.remote_participants.values():
        attrs = getattr(participant, "attributes", {}) or {}
        if "lang" in attrs:
            initial_lang = attrs["lang"]
        if "sip.phoneNumber" in attrs:
            logger.info(
                "Detected SIP inbound caller: %s (caller ID: %s)",
                participant.identity,
                attrs.get("sip.phoneNumber"),
            )

    # 2. Initialize Dual-Channel Analytical Tools with detected language
    tools = PostHogDualChannelTools(
        gateway_url=os.getenv("PRISM_GATEWAY_URL", "http://localhost:8080"),
        room_name=ctx.room.name,
        livekit_room=ctx.room,
        language=initial_lang,
    )
    ctx.add_shutdown_callback(tools.aclose)

    def _on_participant_connected(participant: Any) -> None:
        attrs = getattr(participant, "attributes", {}) or {}
        if "lang" in attrs:
            tools.language = "es" if str(attrs["lang"]).lower().startswith("es") else "en"
        if "sip.phoneNumber" in attrs:
            logger.info(
                "Detected late-joining SIP caller: %s (caller ID: %s)",
                participant.identity,
                attrs.get("sip.phoneNumber"),
            )

    if hasattr(ctx.room, "on"):
        ctx.room.on("participant_connected", _on_participant_connected)

    # 3. Register LiveKit Client RPC for real-time bilingual switching
    if hasattr(ctx.room, "local_participant") and ctx.room.local_participant:

        @ctx.room.local_participant.register_rpc_method("prism.set_language")
        async def handle_set_language(data: rtc.RpcInvocationData) -> str:
            try:
                payload = json.loads(data.payload)
                lang = payload.get("lang", "en")
            except Exception:
                lang = data.payload or "en"
            tools.language = "es" if lang.lower().startswith("es") else "en"
            logger.info(
                "[RPC] Language switched to '%s' by caller '%s'",
                tools.language,
                data.caller_identity,
            )
            return json.dumps({"status": "ok", "lang": tools.language})

    # 4. Initialize AgentSession & attach upstream PostHog Observability + live UI telemetry
    session = AgentSession()
    posthog.observe(
        session,
        api_key=os.getenv("POSTHOG_API_KEY"),
        host=os.getenv("POSTHOG_HOST", "https://us.i.posthog.com"),
        session_id=ctx.room.name,
        job_ctx=ctx,
        distinct_id_strategy=posthog.DISTINCT_ID_STRATEGY_PARTICIPANT_IDENTITY,
        redact_pii=True,
        auto_identify=True,
        identify_allowlist=["lang", "sip.phoneNumber"],
        hash_sensitive_keys=True,
    )

    telemetry_tasks: set[asyncio.Task[Any]] = set()
    session.on(
        "metrics_collected",
        lambda ev: publish_latency_telemetry(ctx.room, ev, telemetry_tasks),
    )

    # 5. Configure Bilingual Voice Agent with tools, VAD, STT, LLM, TTS
    system_instructions = (
        "You are an analytical assistant connected to PostHog and ClickHouse. "
        "You are fully bilingual in English and Spanish. "
        "Always respond in the user's spoken language (English or Spanish). "
        "When asked about conversion funnels, errors, retention, or metrics, call the appropriate tool. "
        "If the user asks to switch language, invoke the set_language tool. "
        "If a telephone or SIP user requests escalation to an engineer, invoke the transfer_sip_caller tool. "
        "Keep verbal replies concise and under 30 words, with natural language numbers."
    )

    agent = Agent(
        instructions=system_instructions,
        tools=tools.get_tools(),
        vad=silero.VAD.load(),
        stt=openai.STT(),
        llm=openai.LLM(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini")),
        tts=openai.TTS(),
    )

    # 6. Start assistant loop in the room
    await session.start(agent, room=ctx.room)

    # 7. Bilingual initial greeting
    greeting = (
        "¡Hola! Estoy conectado a tus analíticas de PostHog y ClickHouse. ¿En qué puedo ayudarte?"
        if tools.language == "es"
        else "Hello! I am connected to your PostHog analytics and ClickHouse data. How can I help you?"
    )
    await session.say(greeting, allow_interruptions=True)


if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            ws_url=LIVEKIT_URL,
            api_key=LIVEKIT_API_KEY,
            api_secret=LIVEKIT_API_SECRET,
        )
    )
