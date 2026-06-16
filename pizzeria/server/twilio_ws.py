"""
Twilio WebSocket server for the Pizzeria AI voice agent.

Handles incoming phone calls from Twilio Media Streams:
  1. /incoming-call — Returns TwiML to connect the call to our WebSocket
  2. /ws/media-stream — WebSocket endpoint for bidirectional audio streaming

Each phone call creates a new Pipecat pipeline instance with its own
STT, LLM, and TTS services. Sessions are tracked for cleanup on
disconnect.

Audio Format Notes (from user review):
  Twilio Media Streams use 8kHz, 8-bit, mono μ-law audio packaged in
  base64 JSON payloads. The TwilioFrameSerializer handles transcoding.
  Deepgram Aura is configured to output μ-law directly when possible
  to minimize server-side transcoding overhead.
"""

import asyncio
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import Response
from loguru import logger

from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.services.twilio import TwilioTransport, TwilioParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import EndFrame

from pizzeria.config import get_config
from pizzeria.pipeline.agent import create_pipeline_task
from pizzeria.pipeline.session import (
    end_session,
    cleanup_disconnected_session,
)
from pizzeria.pipeline.tool_handlers import get_vrp_lock


app = FastAPI(
    title="Pizzeria AI Voice Agent",
    description="Real-time voice agent for automated phone order handling",
    version="0.3.0",
)


# ==============================================================================
# HEALTH CHECK
# ==============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring."""
    return {"status": "ok", "version": "0.3.0"}


# ==============================================================================
# TWILIO WEBHOOK: INCOMING CALL
# ==============================================================================

@app.api_route("/incoming-call", methods=["GET", "POST"])
async def handle_incoming_call(request: Request):
    """
    Handle incoming Twilio phone calls.
    
    Returns TwiML that instructs Twilio to connect the call's audio
    stream to our WebSocket endpoint for real-time processing.
    """
    # Determine the WebSocket URL from the request
    host = request.url.hostname
    port = request.url.port
    scheme = "wss" if request.url.scheme == "https" else "ws"

    # Build the WebSocket URL
    if port and port not in (80, 443):
        ws_url = f"{scheme}://{host}:{port}/ws/media-stream"
    else:
        ws_url = f"{scheme}://{host}/ws/media-stream"

    logger.info(f"📞 Incoming call! Connecting to WebSocket: {ws_url}")

    # TwiML response: connect the call to our WebSocket
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{ws_url}" />
    </Connect>
</Response>"""

    return Response(content=twiml, media_type="application/xml")


# ==============================================================================
# TWILIO WEBSOCKET: MEDIA STREAM
# ==============================================================================

@app.websocket("/ws/media-stream")
async def media_stream(websocket: WebSocket):
    """
    Handle the Twilio Media Stream WebSocket connection.
    
    Each connection represents one active phone call. Creates a dedicated
    Pipecat pipeline and runs it for the duration of the call.
    
    Cleanup is guaranteed via try/finally:
      - Normal hangup: session ended cleanly
      - Abrupt disconnect: PROVISIONAL orders rolled back, locks released
    """
    await websocket.accept()

    config = get_config()
    session_id: Optional[str] = None

    try:
        # Extract caller info from Twilio's initial WebSocket messages
        # Twilio sends metadata before audio starts
        caller_phone = await _extract_caller_phone(websocket)
        restaurant_id = _resolve_restaurant_id(config)

        logger.info(
            f"📞 Media stream connected",
            caller=caller_phone or "unknown",
            restaurant_id=restaurant_id,
        )

        # Create Pipecat transport for this Twilio session
        transport = TwilioTransport(
            websocket=websocket,
            params=TwilioParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                vad_analyzer=SileroVADAnalyzer(
                    params={
                        "threshold": config.vad_threshold,
                        "min_volume": config.vad_min_volume,
                        "min_speech_duration_ms": config.vad_min_speech_duration_ms,
                    }
                ),
            ),
        )

        # Build and run the pipeline
        task, session_id = await create_pipeline_task(
            transport, restaurant_id, caller_phone, config
        )

        runner = PipelineRunner()
        await runner.run(task)

        # Normal completion
        if session_id:
            await end_session(session_id)
            logger.info(f"📞 Call ended normally (session {session_id[:8]}...)")

    except WebSocketDisconnect:
        logger.warning(f"🔌 WebSocket disconnected abruptly")
        if session_id:
            await cleanup_disconnected_session(session_id)

    except Exception as e:
        logger.error(f"❌ Pipeline error: {e}")
        if session_id:
            await cleanup_disconnected_session(session_id)

    finally:
        logger.info("📞 Media stream handler exited")


# ==============================================================================
# HELPER FUNCTIONS
# ==============================================================================

async def _extract_caller_phone(websocket: WebSocket) -> Optional[str]:
    """
    Extract the caller's phone number from Twilio's WebSocket metadata.
    
    Twilio sends a 'start' event with call metadata including the
    caller's phone number before audio streaming begins.
    
    Note: This is a simplified extraction. The actual Twilio message
    format may vary. In production, parse the 'start' event JSON.
    """
    # TODO: Parse Twilio's initial 'start' event to extract 'From' field
    # For now, return None (caller ID will come from Twilio metadata)
    return None


def _resolve_restaurant_id(config) -> int:
    """
    Determine which restaurant this call is for.
    
    In a multi-tenant setup, this would map the Twilio phone number
    (the number the customer dialed) to a specific restaurant_id
    in the database.
    
    For now, defaults to restaurant_id=1 (Pizzeria Azzurra).
    
    TODO: Query the database to map Twilio number → restaurant_id
    """
    return 1
