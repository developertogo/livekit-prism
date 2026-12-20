import json
import os
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from livekit.api import AccessToken, VideoGrants
from dotenv import load_dotenv

load_dotenv()

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "ws://127.0.0.1:7880")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if origin.strip()
]

app = FastAPI(
    title="Prism WebRTC Harness",
    description="WebRTC Token Server & UI Harness for LiveKit Prism Multimodal Gateway",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


def _redact_sip_secrets(data: dict) -> dict:
    """Recursively redacts secret/password fields before exposing SIP config over HTTP."""
    redacted = {}
    for key, val in data.items():
        if isinstance(val, dict):
            redacted[key] = _redact_sip_secrets(val)
        elif any(tok in key.lower() for tok in ("password", "secret", "token")):
            redacted[key] = "***REDACTED***"
        else:
            redacted[key] = val
    return redacted


@app.get("/health")
async def health():
    return {"status": "ok", "service": "prism-web"}


@app.get("/api/token")
async def get_token(
    room: str = Query("prism-demo", description="Room name to join"),
    identity: str = Query("user-browser", description="Participant identity"),
    name: str = Query("Browser User", description="Display name"),
    lang: str = Query("en", description="Preferred language (en or es)"),
):
    """Mints a LiveKit WebRTC AccessToken with permissions for room join, language attributes, and data-channel communication."""
    try:
        grants = VideoGrants(
            room_join=True,
            room=room,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
        )
        token = (
            AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
            .with_identity(identity)
            .with_name(name)
            .with_grants(grants)
            .with_attributes({"lang": lang})
            .to_jwt()
        )
        return {
            "token": token,
            "url": LIVEKIT_URL,
            "room": room,
            "identity": identity,
            "lang": lang,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to mint token: {str(e)}")


@app.get("/api/sip/config")
async def get_sip_config():
    """Returns redacted LiveKit SIP trunk and dispatch rule configuration manifests."""
    base_dir = os.path.dirname(__file__)
    trunk_path = os.path.join(base_dir, "sip", "inbound-trunk.json")
    dispatch_path = os.path.join(base_dir, "sip", "dispatch-rule.json")

    trunk_data = {}
    if os.path.exists(trunk_path):
        with open(trunk_path, "r", encoding="utf-8") as f:
            trunk_data = _redact_sip_secrets(json.load(f))

    dispatch_data = {}
    if os.path.exists(dispatch_path):
        with open(dispatch_path, "r", encoding="utf-8") as f:
            dispatch_data = _redact_sip_secrets(json.load(f))

    return {
        "status": "ok",
        "inbound_trunk": trunk_data,
        "dispatch_rule": dispatch_data,
    }


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    template_path = os.path.join(os.path.dirname(__file__), "templates", "index.html")
    if not os.path.exists(template_path):
        raise HTTPException(status_code=404, detail="Template index.html not found")
    with open(template_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())
