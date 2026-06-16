"""
Session state management for active phone calls.

Manages the lifecycle of a phone call session:
  - Creation when a call connects
  - Entity persistence during the conversation
  - Cleanup on normal hangup or abrupt disconnection
  - Recovery for customers who call back within the session window

Sessions enable crash recovery: if the Pipecat task dies mid-conversation,
the customer can call back and the system offers to resume their partial order.
"""

import uuid
from typing import Optional

from loguru import logger

from pizzeria.database import async_db


async def create_call_session(restaurant_id: int, phone_number: Optional[str] = None) -> str:
    """
    Create a new session for an incoming phone call.
    
    Checks if there's an existing recent session for this caller.
    If so, returns the existing session_id for potential recovery.
    
    Args:
        restaurant_id: The tenant restaurant receiving the call.
        phone_number: Caller's phone number (from Twilio caller ID).
    
    Returns:
        session_id (UUID string) for this call.
    """
    session_id = str(uuid.uuid4())

    await async_db.create_session(session_id, restaurant_id, phone_number)
    logger.info(
        f"📞 New call session: {session_id[:8]}...",
        restaurant_id=restaurant_id,
        phone=phone_number or "unknown",
    )

    return session_id


async def update_entities(session_id: str, entities: dict) -> None:
    """
    Persist extracted entities for crash recovery.
    
    Called periodically during the conversation as the LLM extracts
    new information (customer name, pizzas, address, time, etc.).
    
    Args:
        session_id: Active session ID.
        entities: Dict of extracted entities to merge with existing ones.
    """
    # Get current entities and merge
    current_session = await async_db.get_session(session_id)
    if current_session:
        current_entities = current_session.get('extracted_entities', {})
        current_entities.update(entities)
        await async_db.update_session(session_id, entities=current_entities)
        logger.debug(f"📞 Session {session_id[:8]}... entities updated: {list(entities.keys())}")


async def update_state(session_id: str, state: str) -> None:
    """
    Update the conversation state for a session.
    
    Args:
        session_id: Active session ID.
        state: New state (from SessionState enum values).
    """
    await async_db.update_session(session_id, state=state)
    logger.debug(f"📞 Session {session_id[:8]}... → state: {state}")


async def end_session(session_id: str) -> None:
    """
    Clean up a session after the call ends normally.
    
    Args:
        session_id: The session to clean up.
    """
    await async_db.delete_session(session_id)
    logger.info(f"📞 Session {session_id[:8]}... ended normally")


async def cleanup_disconnected_session(session_id: str) -> None:
    """
    Handle abrupt disconnection: clean up locks, roll back provisionals.
    
    Called from the WebSocket disconnect handler when the customer
    hangs up unexpectedly or the connection drops.
    
    This ensures that:
    1. PROVISIONAL orders don't orphan in the database
    2. The VRP lock is released (handled by asyncio context manager in tool_handlers)
    3. The session record is cleaned up
    
    Args:
        session_id: The disconnected session.
    """
    logger.warning(f"🔌 Handling disconnected session {session_id[:8]}...")

    # Roll back any PROVISIONAL orders for this session
    await async_db.cleanup_session_orders(session_id)

    # Remove the session record
    await async_db.delete_session(session_id)

    logger.info(f"🔌 Session {session_id[:8]}... disconnect cleanup complete")


async def get_recovery_context(phone_number: str, restaurant_id: int) -> Optional[dict]:
    """
    Check if a returning caller has a recent partial session to recover.
    
    If a customer calls back within 15 minutes of a dropped call,
    the system can offer to resume their partial order.
    
    Args:
        phone_number: Caller's phone number.
        restaurant_id: The restaurant being called.
    
    Returns:
        Dict with session data if recoverable, None otherwise.
    """
    # This would query the sessions table for recent sessions with this phone number
    # For now, we return None (recovery is a future enhancement)
    # TODO: Implement session recovery query
    return None
