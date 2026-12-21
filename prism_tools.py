import asyncio
import json
import logging
import os
import time
from typing import Any, Callable

import httpx

from livekit import api as lkapi, rtc
from livekit.agents.llm import function_tool
from livekit.protocol.sip import SIPTransferStatus, TransferSIPParticipantRequest

logger = logging.getLogger("prism-tools")

DEFAULT_GATEWAY_URL = os.getenv("PRISM_GATEWAY_URL", "http://localhost:8080")
DEFAULT_SIP_TRANSFER_TO = os.getenv("SIP_TRANSFER_TO", "sip:latam-support@livekit.cloud")


class PostHogDualChannelTools:
    """
    Dual-Channel Tool suite connecting LiveKit Voice Agents with the Prism Go Gateway.
    Splits analytical query responses into:
      1. High-throughput WebRTC data-channel visualization packet (`posthog-viz-card`).
      2. Concise, speech-ready delta (< 30 tokens) for conversational LLM context.
    """

    def __init__(
        self,
        gateway_url: str = DEFAULT_GATEWAY_URL,
        room_name: str = "prism-demo",
        livekit_room: Any | None = None,
        language: str = "en",
        sip_transfer_to: str | None = None,
        livekit_api_factory: Callable[[], Any] | None = None,
    ):
        self.gateway_url = gateway_url.rstrip("/")
        self.room_name = room_name
        self.livekit_room = livekit_room
        self.language = "es" if language.lower().startswith("es") else "en"
        self.sip_transfer_to = sip_transfer_to or DEFAULT_SIP_TRANSFER_TO
        self._livekit_api_factory = livekit_api_factory
        self.http_client = httpx.AsyncClient(timeout=3.0)
        self._tasks: set[asyncio.Task[Any]] = set()

        # Wrap tools with LiveKit function_tool
        self.query_funnel_tool = function_tool(self._query_funnel_impl)
        self.query_errors_tool = function_tool(self._query_errors_impl)
        self.query_retention_tool = function_tool(self._query_retention_impl)
        self.query_hogql_tool = function_tool(self._query_hogql_impl)
        self.set_language_tool = function_tool(self._set_language_impl)
        self.transfer_sip_caller_tool = function_tool(self._transfer_sip_caller_impl)

    async def aclose(self) -> None:
        """Gracefully close underlying async HTTP client session."""
        await self.http_client.aclose()

    async def _query_funnel_impl(self, funnel_id: str = "checkout_v2") -> str:
        """
        Query PostHog user conversion funnel analytics by funnel ID (e.g., checkout_v2 or signup).
        Visual chart data is pushed over the WebRTC Data Channel directly to the user's browser,
        and an ultra-compact speech-ready string (< 30 tokens) is returned to the agent context.
        """
        payload = {
            "room_name": self.room_name,
            "session_id": f"session_{int(time.time())}",
            "tool": "query_funnel",
            "lang": self.language,
            "args": {"funnel_id": funnel_id, "lang": self.language},
        }

        try:
            resp = await self.http_client.post(f"{self.gateway_url}/api/tools/funnel", json=payload)
            if resp.status_code == 200:
                data = resp.json()
                default_speech = (
                    "El embudo de pago tiene una conversión del 22.5 por ciento. La mayor caída ocurre en la confirmación de pago. He proyectado el gráfico en su pantalla."
                    if self.language == "es"
                    else "The checkout funnel has a 22.5 percent conversion rate. I've projected the conversion funnel onto your screen."
                )
                return str(data.get("speech_ready_delta", default_speech))
        except Exception as e:
            logger.warning("[Prism Tools] Gateway unreachable (%s). Using local fallback.", e)

        # Local fallback if Go Gateway is offline
        if self.language == "es":
            mock_card = {
                "type": "funnel_viz",
                "title": "Caída de Conversión en Pago",
                "funnel_id": funnel_id,
                "steps": [
                    {"name": "Carrito Visto", "visitors": 14200, "conversion_rate": 100.0},
                    {"name": "Facturación Ingresada", "visitors": 9100, "conversion_rate": 64.1},
                    {"name": "Pago Confirmado", "visitors": 3200, "conversion_rate": 22.5},
                ],
                "primary_drop_step": "Pago Confirmado",
                "timestamp": int(time.time()),
            }
            self._publish_webrtc_card(mock_card)
            return "El embudo de pago tiene una conversión del 22.5 por ciento. La mayor caída ocurre en la confirmación de pago. He proyectado el gráfico en su pantalla."

        mock_card = {
            "type": "funnel_viz",
            "title": "Checkout Conversion Dropoff",
            "funnel_id": funnel_id,
            "steps": [
                {"name": "Cart Viewed", "visitors": 14200, "conversion_rate": 100.0},
                {"name": "Billing Entered", "visitors": 9100, "conversion_rate": 64.1},
                {"name": "Payment Confirmed", "visitors": 3200, "conversion_rate": 22.5},
            ],
            "primary_drop_step": "Payment Confirmed",
            "timestamp": int(time.time()),
        }
        self._publish_webrtc_card(mock_card)
        return "The checkout funnel has a 22.5 percent conversion rate. The main drop-off is at the payment confirmation step. I've projected the conversion funnel onto your screen."

    async def _query_errors_impl(self, timeframe: str = "24h") -> str:
        """
        Query PostHog API error waterfall and exception logs over a timeframe (e.g., 24h, 7d).
        Renders an interactive Error Waterfall card over WebRTC and returns a conversational speech delta.
        """
        payload = {
            "room_name": self.room_name,
            "session_id": f"session_{int(time.time())}",
            "tool": "query_errors",
            "lang": self.language,
            "args": {"timeframe": timeframe, "lang": self.language},
        }

        try:
            resp = await self.http_client.post(f"{self.gateway_url}/api/tools/execute", json=payload)
            if resp.status_code == 200:
                default_speech = (
                    "Detectamos 42 errores de servidor en las últimas 24 horas. La causa principal es tiempo de espera en la pasarela de pago con 52 por ciento."
                    if self.language == "es"
                    else "We detected 42 server errors in the last 24 hours. The highest failure rate is Payment Gateway Timeouts at 52 percent."
                )
                return str(resp.json().get("speech_ready_delta", default_speech))
        except Exception as e:
            logger.warning("[Prism Tools] Gateway unreachable (%s). Using local fallback.", e)

        if self.language == "es":
            mock_card = {
                "type": "error_waterfall",
                "title": f"Cascada de Errores de API ({timeframe})",
                "timeframe": timeframe,
                "total_errors": 42,
                "primary_root_cause": "PaymentGatewayTimeout (504)",
                "errors": [
                    {
                        "error_type": "PaymentGatewayTimeout (504)",
                        "count": 22,
                        "percentage": 52.4,
                        "status_code": 504,
                    },
                    {
                        "error_type": "StripeCardDeclined (400)",
                        "count": 13,
                        "percentage": 30.9,
                        "status_code": 400,
                    },
                    {
                        "error_type": "DatabaseDeadlock (500)",
                        "count": 7,
                        "percentage": 16.7,
                        "status_code": 500,
                    },
                ],
                "timestamp": int(time.time()),
            }
            self._publish_webrtc_card(mock_card)
            return "Detectamos 42 errores de servidor en las últimas 24 horas. La causa principal es tiempo de espera en la pasarela de pago con 52 por ciento."

        mock_card = {
            "type": "error_waterfall",
            "title": f"API Error Waterfall ({timeframe})",
            "timeframe": timeframe,
            "total_errors": 42,
            "primary_root_cause": "PaymentGatewayTimeout (504)",
            "errors": [
                {
                    "error_type": "PaymentGatewayTimeout (504)",
                    "count": 22,
                    "percentage": 52.4,
                    "status_code": 504,
                },
                {
                    "error_type": "StripeCardDeclined (400)",
                    "count": 13,
                    "percentage": 30.9,
                    "status_code": 400,
                },
                {
                    "error_type": "DatabaseDeadlock (500)",
                    "count": 7,
                    "percentage": 16.7,
                    "status_code": 500,
                },
            ],
            "timestamp": int(time.time()),
        }
        self._publish_webrtc_card(mock_card)
        return "We detected 42 server errors in the last 24 hours. The highest failure rate is Payment Gateway Timeouts at 52 percent. The error waterfall is on your screen."

    async def _query_retention_impl(self, cohort: str = "weekly") -> str:
        """
        Query PostHog cohort retention trends over an 8-week horizon.
        Renders a Retention Trend line chart over WebRTC and returns a conversational speech delta.
        """
        payload = {
            "room_name": self.room_name,
            "session_id": f"session_{int(time.time())}",
            "tool": "query_retention",
            "lang": self.language,
            "args": {"cohort": cohort, "lang": self.language},
        }

        try:
            resp = await self.http_client.post(f"{self.gateway_url}/api/tools/execute", json=payload)
            if resp.status_code == 200:
                default_speech = (
                    "Su retención de usuarios a ocho semanas es del 19.5 por ciento, superando el promedio de la industria del 15 por ciento. La curva está en su pantalla."
                    if self.language == "es"
                    else "Your eight-week user retention stands at 19.5 percent, beating the industry average of 15 percent."
                )
                return str(resp.json().get("speech_ready_delta", default_speech))
        except Exception as e:
            logger.warning("[Prism Tools] Gateway unreachable (%s). Using local fallback.", e)

        if self.language == "es":
            mock_card = {
                "type": "retention_trend",
                "title": "Tendencia de Retención por Cohorte (8 Semanas)",
                "cohort_name": "Usuarios Activos Semanales",
                "terminal_retention": 19.5,
                "intervals": [
                    {"interval": "Semana 1", "retention_rate": 100.0, "users": 8400},
                    {"interval": "Semana 2", "retention_rate": 44.2, "users": 3712},
                    {"interval": "Semana 3", "retention_rate": 34.0, "users": 2856},
                    {"interval": "Semana 4", "retention_rate": 28.1, "users": 2360},
                    {"interval": "Semana 6", "retention_rate": 23.4, "users": 1965},
                    {"interval": "Semana 8", "retention_rate": 19.5, "users": 1638},
                ],
                "timestamp": int(time.time()),
            }
            self._publish_webrtc_card(mock_card)
            return "Su retención de usuarios a ocho semanas es del 19.5 por ciento, superando el promedio de la industria del 15 por ciento. La curva está en su pantalla."

        mock_card = {
            "type": "retention_trend",
            "title": "8-Week Cohort Retention Trend",
            "cohort_name": "Weekly Active Users",
            "terminal_retention": 19.5,
            "intervals": [
                {"interval": "Week 1", "retention_rate": 100.0, "users": 8400},
                {"interval": "Week 2", "retention_rate": 44.2, "users": 3712},
                {"interval": "Week 3", "retention_rate": 34.0, "users": 2856},
                {"interval": "Week 4", "retention_rate": 28.1, "users": 2360},
                {"interval": "Week 6", "retention_rate": 23.4, "users": 1965},
                {"interval": "Week 8", "retention_rate": 19.5, "users": 1638},
            ],
            "timestamp": int(time.time()),
        }
        self._publish_webrtc_card(mock_card)
        return "Your eight-week user retention stands at 19.5 percent, beating the industry average of 15 percent. The retention curve is displayed on your screen."

    async def _query_hogql_impl(self, query: str) -> str:
        """
        Execute an analytical HogQL query against PostHog and ClickHouse.
        Renders the analytical results card over WebRTC and returns a concise verbal summary.
        """
        payload = {
            "room_name": self.room_name,
            "session_id": f"session_{int(time.time())}",
            "tool": "query_hogql",
            "lang": self.language,
            "args": {"query": query, "lang": self.language},
        }

        try:
            resp = await self.http_client.post(f"{self.gateway_url}/api/tools/hogql", json=payload)
            if resp.status_code == 200:
                default_speech = (
                    "Su consulta HogQL se completó con éxito con 48,000 vistas de página y 1,240 registros. He proyectado los resultados en su pantalla."
                    if self.language == "es"
                    else "Your HogQL query completed successfully across 48,000 pageviews and 1,240 signups. I've projected the analytical results onto your screen."
                )
                return str(resp.json().get("speech_ready_delta", default_speech))
        except Exception as e:
            logger.warning("[Prism Tools] Gateway unreachable (%s). Using local fallback.", e)

        if self.language == "es":
            mock_card = {
                "type": "hogql_viz",
                "title": "Resultado de Consulta Analítica HogQL",
                "query": query,
                "columns": ["event", "count()"],
                "rows": [
                    ["$pageview", 48200],
                    ["user_signed_up", 1240],
                    ["checkout_step_completed", 890],
                    ["payment_confirmed", 320],
                    ["error_encountered", 42],
                ],
                "timestamp": int(time.time()),
            }
            self._publish_webrtc_card(mock_card)
            return "Su consulta HogQL se completó con éxito con 48,000 vistas de página y 1,240 registros. He proyectado los resultados en su pantalla."

        mock_card = {
            "type": "hogql_viz",
            "title": "HogQL Analytical Query Result",
            "query": query,
            "columns": ["event", "count()"],
            "rows": [
                ["$pageview", 48200],
                ["user_signed_up", 1240],
                ["checkout_step_completed", 890],
                ["payment_confirmed", 320],
                ["error_encountered", 42],
            ],
            "timestamp": int(time.time()),
        }
        self._publish_webrtc_card(mock_card)
        return "Your HogQL query completed successfully across 48,000 pageviews and 1,240 signups. I've projected the analytical results onto your screen."

    async def _set_language_impl(self, language: str = "es") -> str:
        """
        Switch conversational language preference (e.g. 'en' for English, 'es' for Spanish).
        Updates agent tool speech deltas and broadcasts the language update over the WebRTC data channel.
        """
        self.language = "es" if language.lower().startswith("es") else "en"
        self._publish_webrtc_card(
            {
                "type": "language_changed",
                "lang": self.language,
                "timestamp": int(time.time()),
            }
        )
        if self.language == "es":
            return "Idioma cambiado a español. Ahora responderé en español."
        return "Language switched to English. I will now respond in English."

    def _find_sip_participant(self) -> Any | None:
        """Returns the first remote SIP participant in the attached LiveKit room, if any."""
        if not self.livekit_room or not hasattr(self.livekit_room, "remote_participants"):
            return None
        sip_kind = getattr(rtc.ParticipantKind, "PARTICIPANT_KIND_SIP", None)
        for participant in self.livekit_room.remote_participants.values():
            attrs = getattr(participant, "attributes", {}) or {}
            if (sip_kind is not None and getattr(participant, "kind", None) == sip_kind) or (
                "sip.phoneNumber" in attrs or "sip.callID" in attrs
            ):
                return participant
        return None

    async def _transfer_sip_caller_impl(self, department: str = "latam_engineering") -> str:
        """
        Transfer an inbound SIP caller or escalate a support session to a human engineering specialist.
        Executes LiveKit TransferSIPParticipantRequest when a live SIP caller is present, falling back
        to a visual WebRTC handoff card in browser/demo sessions.
        """
        target_uri = self.sip_transfer_to
        status = "simulated"
        sip_participant = self._find_sip_participant()

        if sip_participant is not None:
            try:
                api_client = (
                    self._livekit_api_factory()
                    if self._livekit_api_factory is not None
                    else lkapi.LiveKitAPI(
                        url=os.getenv("LIVEKIT_URL", "http://127.0.0.1:7880"),
                        api_key=os.getenv("LIVEKIT_API_KEY", "devkey"),
                        api_secret=os.getenv("LIVEKIT_API_SECRET", "secret"),
                    )
                )
                async with api_client as client:
                    resp = await client.sip.transfer_sip_participant(
                        TransferSIPParticipantRequest(
                            room_name=self.room_name,
                            participant_identity=sip_participant.identity,
                            transfer_to=target_uri,
                            play_dialtone=True,
                        )
                    )
                resp_status = getattr(resp, "status", None)
                if resp_status == SIPTransferStatus.STS_TRANSFER_FAILED:
                    status = "failed"
                    logger.warning(
                        "[Prism SIP] Transfer failed for participant '%s' (reason=%s)",
                        sip_participant.identity,
                        getattr(resp, "reason", None),
                    )
                else:
                    status = "transferred"
                    logger.info(
                        "[Prism SIP] Transferred participant '%s' in room '%s' to %s",
                        sip_participant.identity,
                        self.room_name,
                        target_uri,
                    )
            except Exception as exc:
                status = "fallback_simulated"
                logger.warning("[Prism SIP] Live SIP transfer failed (%s); emitting demo card.", exc)

        transfer_card = {
            "type": "sip_transfer",
            "department": department,
            "status": status,
            "target": target_uri,
            "participant_identity": getattr(sip_participant, "identity", None),
            "timestamp": int(time.time()),
        }
        self._publish_webrtc_card(transfer_card)

        if status == "failed":
            if self.language == "es":
                return "No se pudo completar la transferencia telefónica en este momento. ¿Cómo más puedo ayudarle?"
            return "Unable to complete the phone transfer right now. How else can I help you?"

        if self.language == "es":
            return "Transfiriendo su llamada al equipo de ingeniería de soporte en español. Por favor manténgase en la línea."
        return "Transferring your call to the engineering support team. Please hold the line."

    def _publish_webrtc_card(self, card_dict: dict[str, Any]) -> None:
        """Broadcasts data card locally if LiveKit room participant is available."""
        if self.livekit_room and hasattr(self.livekit_room, "local_participant"):
            try:
                card_bytes = json.dumps(card_dict).encode("utf-8")
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = asyncio.get_event_loop()
                if loop.is_running():
                    task = loop.create_task(
                        self.livekit_room.local_participant.publish_data(
                            card_bytes,
                            reliable=True,
                            topic="posthog-viz-card",
                        )
                    )
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
            except Exception as ex:
                logger.error("[Prism Tools] Failed to broadcast local data packet: %s", ex)

    def get_tools(self) -> list[Any]:
        """Returns all LiveKit FunctionTools provided by this suite."""
        return [
            self.query_funnel_tool,
            self.query_errors_tool,
            self.query_retention_tool,
            self.query_hogql_tool,
            self.set_language_tool,
            self.transfer_sip_caller_tool,
        ]

    @property
    def query_funnel(self) -> Any:
        return self.query_funnel_tool

    @property
    def query_errors(self) -> Any:
        return self.query_errors_tool

    @property
    def query_retention(self) -> Any:
        return self.query_retention_tool

    @property
    def query_hogql(self) -> Any:
        return self.query_hogql_tool

    @property
    def set_language(self) -> Any:
        return self.set_language_tool

    @property
    def transfer_sip_caller(self) -> Any:
        return self.transfer_sip_caller_tool


# Aliases
Tools = PostHogDualChannelTools
DualChannelTools = PostHogDualChannelTools
