"""
Pipecat pipeline assembly for the Pizzeria AI voice agent.

Constructs the full real-time audio pipeline for a single phone session:

  Audio In → Silero VAD → Deepgram STT → Context Aggregator →
  Gemini 2.5 Flash (+ Function Calling) → Deepgram TTS → Audio Out

Key features:
  - Barge-in support via allow_interruptions=True
  - Italian language STT with configurable endpointing for elderly speakers
  - Tool registration with cancel_on_interruption=False for booking
  - Caller ID context injection for returning customers
  - Configurable VAD for telephone audio (filters background noise)

Supports two transport modes:
  - DailyTransport (WebRTC) for development/testing in browser
  - TwilioTransport (SIP) for production telephony
"""

import asyncio
from typing import Optional

from loguru import logger

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import EndFrame
from pipecat.services.deepgram import DeepgramSTTService, DeepgramTTSService
from pipecat.services.google import GoogleLLMService
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext

from pizzeria.config import get_config, get_system_prompt, build_caller_context, AppConfig
from pizzeria.database import sync_db, async_db
from pizzeria.pipeline.tool_handlers import (
    create_geocode_handler,
    create_booking_handler,
    GEOCODE_TOOL_SCHEMA,
    BOOKING_TOOL_SCHEMA,
)
from pizzeria.pipeline.session import (
    create_call_session,
    end_session,
    cleanup_disconnected_session,
)


async def create_pipeline_task(
    transport,
    restaurant_id: int,
    caller_phone: Optional[str] = None,
    config: Optional[AppConfig] = None,
) -> tuple[PipelineTask, str]:
    """
    Construct the full audio pipeline for one phone session.
    
    Args:
        transport: Pipecat transport (DailyTransport or TwilioTransport).
        restaurant_id: Tenant restaurant ID.
        caller_phone: Caller's phone number (from Twilio/Daily).
        config: Application config (uses global singleton if not provided).
    
    Returns:
        Tuple of (PipelineTask, session_id).
    """
    if config is None:
        config = get_config()

    # --- Session Setup ---
    session_id = await create_call_session(restaurant_id, caller_phone)

    # --- Load Restaurant Configuration ---
    restaurant_config = await async_db.get_restaurant_config(restaurant_id)
    zone_mapping = await async_db.get_restaurant_zones(restaurant_id)

    if not restaurant_config:
        logger.error(f"Restaurant {restaurant_id} not found in database!")
        raise ValueError(f"Restaurant {restaurant_id} not configured")

    # --- STT (Deepgram Nova-2, Italian) ---
    stt = DeepgramSTTService(
        api_key=config.deepgram_api_key,
        language=config.stt_language,
        model=config.stt_model,
        interim_results=True,
        endpointing=config.stt_endpointing_ms,
        utterance_end_ms=config.stt_utterance_end_ms,
    )
    logger.info(
        f"🎤 STT configured: Deepgram {config.stt_model}, "
        f"lang={config.stt_language}, endpointing={config.stt_endpointing_ms}ms"
    )

    # --- LLM (Gemini 2.5 Flash) ---
    llm = GoogleLLMService(
        api_key=config.gemini_api_key,
        model="gemini-2.5-flash",
    )
    logger.info("🧠 LLM configured: Gemini 2.5 Flash")

    # --- Register Tools ---
    geocode_handler = create_geocode_handler()
    booking_handler = create_booking_handler(restaurant_id)

    # Geocoding: can be interrupted (fast, no side effects)
    llm.register_function(
        "geocode_address",
        geocode_handler,
    )

    # Booking: MUST NOT be interrupted (PROVISIONAL order would orphan)
    llm.register_function(
        "check_and_book_slot",
        booking_handler,
        cancel_on_interruption=False,
    )
    logger.info("🔧 Tools registered: geocode_address, check_and_book_slot (no-cancel)")

    # --- TTS (Deepgram Aura, Italian) ---
    tts = DeepgramTTSService(
        api_key=config.deepgram_api_key,
        voice=config.tts_voice,
    )
    logger.info(f"🔊 TTS configured: Deepgram Aura ({config.tts_voice})")

    # --- Context Setup ---
    system_prompt = get_system_prompt(restaurant_config, zone_mapping)

    # Look up caller for Caller ID injection
    customer = None
    if caller_phone:
        customer = await async_db.get_customer(caller_phone)
        if customer:
            logger.info(f"👥 Returning customer identified: {customer.name} ({caller_phone})")
        else:
            logger.info(f"👤 New/unknown caller: {caller_phone}")

    caller_context = build_caller_context(customer)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": caller_context},
    ]

    tools = [GEOCODE_TOOL_SCHEMA, BOOKING_TOOL_SCHEMA]
    context = OpenAILLMContext(messages, tools)
    context_aggregator = llm.create_context_aggregator(context)

    # --- VAD Configuration ---
    # Tuned for telephone audio (8kHz μ-law from Twilio):
    # - min_volume filters out background line noise
    # - min_speech_duration prevents false triggers from coughs/clicks
    vad_analyzer = SileroVADAnalyzer(
        params={
            "threshold": config.vad_threshold,
            "min_volume": config.vad_min_volume,
            "min_speech_duration_ms": config.vad_min_speech_duration_ms,
        }
    )

    # --- Pipeline Assembly ---
    pipeline = Pipeline([
        transport.input(),               # Audio from phone/browser
        stt,                             # Deepgram STT (streaming)
        context_aggregator.user(),       # Collect user transcript
        llm,                             # Gemini reasoning + function calling
        tts,                             # Deepgram TTS
        transport.output(),              # Audio back to phone/browser
        context_aggregator.assistant(),  # Store assistant response
    ])

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            allow_interruptions=True,    # BARGE-IN ENABLED
            enable_metrics=True,
        ),
    )

    logger.info(
        f"🚀 Pipeline assembled for restaurant '{restaurant_config.get('name')}' "
        f"(session {session_id[:8]}...)"
    )

    return task, session_id


async def run_daily_agent(restaurant_id: int = 1):
    """
    Run the voice agent using Daily.co WebRTC transport.
    
    This is the development/testing mode. Opens a Daily room in the browser
    for voice interaction without needing Twilio telephony infrastructure.
    
    Args:
        restaurant_id: The restaurant to simulate.
    """
    import aiohttp
    from pipecat.transports.services.daily import DailyParams, DailyTransport
    from pipecat.transports.services.helpers.daily_rest import (
        DailyRESTHelper,
        DailyRoomParams,
    )

    config = get_config()

    if not config.daily_api_key:
        logger.error("DAILY_API_KEY required for WebRTC mode. Set it in .env")
        raise EnvironmentError("DAILY_API_KEY not configured")

    async with aiohttp.ClientSession() as session:
        daily_rest = DailyRESTHelper(
            daily_api_key=config.daily_api_key,
            daily_api_url="https://api.daily.co/v1",
            aiohttp_session=session,
        )

        room_config = await daily_rest.create_room(
            DailyRoomParams(properties={"enable_prejoin_ui": False})
        )
        room_url = room_config.url

        logger.info(f"🌐 Daily.co room created: {room_url}")
        print("\n" + "=" * 60)
        print(f"  🎤 Navigate to: {room_url}")
        print(f"  📞 to talk to the Pizzeria AI Voice Agent")
        print("=" * 60 + "\n")

        transport = DailyTransport(
            room_url,
            None,
            "Pizzeria AI",
            DailyParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                vad_analyzer=SileroVADAnalyzer(),
            ),
        )

        task, session_id = await create_pipeline_task(
            transport, restaurant_id, config=config
        )

        @transport.event_handler("on_first_participant_joined")
        async def on_first_participant_joined(transport, participant):
            logger.info(f"👤 Participant joined: {participant.get('id', 'unknown')}")
            # Trigger the initial greeting
            ctx_agg = task.pipeline.processors[2]  # context_aggregator.user()
            await task.queue_frames([ctx_agg.get_context_frame()])

        @transport.event_handler("on_participant_left")
        async def on_participant_left(transport, participant, reason):
            logger.info(f"👤 Participant left: {participant.get('id', 'unknown')} ({reason})")
            await end_session(session_id)
            await task.queue_frame(EndFrame())

        runner = PipelineRunner()
        await runner.run(task)


if __name__ == "__main__":
    import sys

    # Initialize database
    sync_db.init_db(seed_demo_data=True)

    # Validate config
    config = get_config()

    # Default: Daily.co WebRTC mode for development
    restaurant_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1

    logger.info(f"Starting Pizzeria AI Voice Agent (restaurant_id={restaurant_id})")
    asyncio.run(run_daily_agent(restaurant_id))
