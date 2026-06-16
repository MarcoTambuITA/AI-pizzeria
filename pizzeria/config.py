"""
Centralized configuration for the Pizzeria AI system.

Loads environment variables, validates required API keys at startup,
and provides restaurant-specific configuration from the database.
"""

import os
from typing import Optional

from dotenv import load_dotenv
from loguru import logger
from pydantic import BaseModel, Field


# Load .env file from project root
load_dotenv()


class AppConfig(BaseModel):
    """Application-wide configuration loaded from environment variables."""

    # --- LLM ---
    gemini_api_key: str = Field(default="", description="Google Gemini API key")

    # --- Speech Services (Deepgram) ---
    deepgram_api_key: str = Field(default="", description="Deepgram API key for STT and TTS")

    # --- Telephony (Twilio) — Optional for Phase 3 dev ---
    twilio_account_sid: str = Field(default="", description="Twilio Account SID")
    twilio_auth_token: str = Field(default="", description="Twilio Auth Token")
    twilio_phone_number: str = Field(default="", description="Twilio phone number")

    # --- WebRTC Testing (Daily.co) ---
    daily_api_key: str = Field(default="", description="Daily.co API key for WebRTC testing")

    # --- Server ---
    server_host: str = Field(default="0.0.0.0", description="Server bind host")
    server_port: int = Field(default=8765, description="Server bind port")

    # --- Database ---
    database_path: Optional[str] = Field(default=None, description="Override SQLite database path")

    # --- STT Configuration ---
    stt_language: str = Field(default="it", description="Primary STT language")
    stt_model: str = Field(default="nova-2", description="Deepgram STT model")
    stt_endpointing_ms: int = Field(default=300, description="Silence duration (ms) to consider end of utterance")
    stt_utterance_end_ms: int = Field(default=1000, description="Gap (ms) for definitive end of utterance")

    # --- TTS Configuration ---
    tts_voice: str = Field(default="aura-luna-it", description="Deepgram TTS voice ID")

    # --- VAD Configuration ---
    vad_threshold: float = Field(default=0.5, description="Silero VAD speech probability threshold")
    vad_min_volume: float = Field(default=0.6, description="Minimum audio volume to trigger VAD (filters telephone noise)")
    vad_min_speech_duration_ms: int = Field(default=150, description="Minimum speech duration to avoid false triggers from coughs/clicks")


def load_config() -> AppConfig:
    """Load configuration from environment variables with validation."""
    config = AppConfig(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        deepgram_api_key=os.getenv("DEEPGRAM_API_KEY", ""),
        twilio_account_sid=os.getenv("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=os.getenv("TWILIO_AUTH_TOKEN", ""),
        twilio_phone_number=os.getenv("TWILIO_PHONE_NUMBER", ""),
        daily_api_key=os.getenv("DAILY_API_KEY", ""),
        server_host=os.getenv("SERVER_HOST", "0.0.0.0"),
        server_port=int(os.getenv("SERVER_PORT", "8765")),
        database_path=os.getenv("DATABASE_PATH") or None,
        stt_language=os.getenv("STT_LANGUAGE", "it"),
        stt_model=os.getenv("STT_MODEL", "nova-2"),
        stt_endpointing_ms=int(os.getenv("STT_ENDPOINTING_MS", "300")),
        stt_utterance_end_ms=int(os.getenv("STT_UTTERANCE_END_MS", "1000")),
        tts_voice=os.getenv("TTS_VOICE", "aura-luna-it"),
        vad_threshold=float(os.getenv("VAD_THRESHOLD", "0.5")),
        vad_min_volume=float(os.getenv("VAD_MIN_VOLUME", "0.6")),
        vad_min_speech_duration_ms=int(os.getenv("VAD_MIN_SPEECH_DURATION_MS", "150")),
    )
    return config


def validate_config(config: AppConfig, require_audio: bool = True) -> None:
    """
    Validate that required API keys are present. Fail-fast at startup.
    
    Args:
        config: The loaded configuration.
        require_audio: If True, require Deepgram key. Set False for text-only mode.
    """
    missing = []

    if not config.gemini_api_key:
        missing.append("GEMINI_API_KEY")

    if require_audio and not config.deepgram_api_key:
        missing.append("DEEPGRAM_API_KEY")

    if missing:
        for key in missing:
            logger.error(f"Missing required environment variable: {key}")
        raise EnvironmentError(
            f"Missing required environment variables: {', '.join(missing)}. "
            f"See .env.example for the full list."
        )

    logger.info("Configuration validated successfully")
    if config.gemini_api_key:
        logger.info("  ✓ GEMINI_API_KEY configured")
    if config.deepgram_api_key:
        logger.info("  ✓ DEEPGRAM_API_KEY configured")
    if config.daily_api_key:
        logger.info("  ✓ DAILY_API_KEY configured (WebRTC testing enabled)")
    if config.twilio_account_sid:
        logger.info("  ✓ TWILIO configured (telephony enabled)")


def get_database_path(config: AppConfig) -> str:
    """Resolve the SQLite database file path."""
    if config.database_path:
        return config.database_path
    # Default: pizzeria/database/pizzeria.db
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "database", "pizzeria.db")


def get_system_prompt(restaurant_config: dict, zone_mapping: dict) -> str:
    """
    Compile the system prompt template with restaurant-specific values.
    
    Replaces {restaurant_name} and {allowed_zones} placeholders in the
    raw prompt stored in the database.
    
    Args:
        restaurant_config: Dict from get_restaurant_config().
        zone_mapping: Dict from get_restaurant_zones().
    
    Returns:
        Compiled system prompt string.
    """
    raw_prompt = restaurant_config.get("system_prompt", "")
    allowed_zones_str = ", ".join(zone_mapping.keys())

    compiled = raw_prompt.format(
        restaurant_name=restaurant_config.get("name", "Pizzeria"),
        allowed_zones=allowed_zones_str,
    )

    logger.debug(
        "System prompt compiled",
        restaurant=restaurant_config.get("name"),
        zone_count=len(zone_mapping),
    )

    return compiled


def build_caller_context(customer) -> str:
    """
    Build the caller ID context string to inject into the LLM conversation.
    
    If the customer is known (returning caller), provides their historical
    data to the LLM so it can proactively greet them and skip redundant questions.
    
    Args:
        customer: A Customer model instance, or None if unknown caller.
    
    Returns:
        Context string to prepend to the conversation.
    """
    if customer is None:
        return (
            "Nuovo cliente sconosciuto. Ho appena risposto al telefono dicendo: "
            "'Pizzeria [Nome], buonasera!'. Ora attendi che il cliente parli."
        )

    parts = [f"CALLER_ID MATCH: {customer.name or 'Cliente registrato'}."]

    if customer.address:
        parts.append(f"Storico indirizzo: {customer.address}.")
    if customer.zone_name:
        parts.append(f"Zona abituale: {customer.zone_name}.")
    if customer.notes:
        parts.append(f"Note consegna: {customer.notes}.")
    if customer.is_habitual:
        parts.append("Cliente abituale.")

    parts.append(
        "Ho appena risposto al telefono dicendo: 'Pizzeria [Nome], buonasera!'. "
        "Ora attendi che il cliente parli."
    )

    return " ".join(parts)


# Global config singleton — loaded once at import time
_config: Optional[AppConfig] = None


def get_config() -> AppConfig:
    """Get the global configuration, loading it on first access."""
    global _config
    if _config is None:
        _config = load_config()
    return _config
