"""
Application entry point for the Pizzeria AI Voice Agent server.

Starts the FastAPI/uvicorn server that handles:
  - Twilio incoming call webhooks
  - Twilio Media Stream WebSocket connections
  - Health check endpoint

Usage:
  # Start the server
  python -m pizzeria.server.app

  # Or with uvicorn directly
  uvicorn pizzeria.server.app:app --host 0.0.0.0 --port 8765

  # For development with auto-reload
  uvicorn pizzeria.server.app:app --host 0.0.0.0 --port 8765 --reload

For local development with Twilio, use ngrok:
  ngrok http 8765
  Then configure the ngrok URL as the Twilio webhook.
"""

import sys

import uvicorn
from loguru import logger

from pizzeria.config import get_config, validate_config
from pizzeria.database.sync_db import init_db
from pizzeria.server.twilio_ws import app


def main():
    """Initialize and start the server."""
    # Configure logging
    logger.remove()
    logger.add(
        sys.stderr,
        level="DEBUG",
        format=(
            "<green>{time:HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> | "
            "<level>{message}</level>"
        ),
    )

    logger.info("🍕 Pizzeria AI Voice Agent — Starting up...")

    # Load and validate configuration
    config = get_config()
    validate_config(config, require_audio=True)

    # Initialize database schema (non-destructive)
    init_db(seed_demo_data=True)

    # Start the server
    logger.info(f"🚀 Server starting on {config.server_host}:{config.server_port}")
    uvicorn.run(
        app,
        host=config.server_host,
        port=config.server_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
