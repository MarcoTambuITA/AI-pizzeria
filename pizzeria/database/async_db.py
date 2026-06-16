"""
Asynchronous SQLite database layer.

Provides non-blocking database access for the Pipecat audio pipeline
using aiosqlite. Wraps the synchronous operations from sync_db.py via
asyncio.to_thread() to avoid blocking the event loop.

This layer is used exclusively by the real-time pipeline components.
CLI scripts continue to use sync_db.py directly.

Design decisions:
  - Uses asyncio.to_thread() rather than raw aiosqlite for simplicity,
    since the sync_db functions already handle connection lifecycle.
  - The VRP solver (check_and_book_slot) is especially important to
    offload because OR-Tools' C++ solver releases the GIL, enabling
    genuine parallelism via to_thread().
"""

import asyncio
from typing import Optional

from loguru import logger

from pizzeria.database import sync_db
from pizzeria.database.models import Customer


# ==============================================================================
# ASYNC ORDER OPERATIONS
# ==============================================================================

async def add_provisional_order(restaurant_id: int, customer_name: str, zone_name: str,
                                pizza_count: int, promised_time: str, total_price: float) -> int:
    """Non-blocking: add a PROVISIONAL order and return its ID."""
    return await asyncio.to_thread(
        sync_db.add_provisional_order,
        restaurant_id, customer_name, zone_name, pizza_count, promised_time, total_price
    )


async def commit_provisional_order(order_id: int) -> None:
    """Non-blocking: confirm a PROVISIONAL order."""
    await asyncio.to_thread(sync_db.commit_provisional_order, order_id)


async def rollback_provisional_order(order_id: int) -> None:
    """Non-blocking: delete a PROVISIONAL order."""
    await asyncio.to_thread(sync_db.rollback_provisional_order, order_id)


async def get_active_orders(restaurant_id: int) -> list[dict]:
    """Non-blocking: get all active orders for a restaurant."""
    return await asyncio.to_thread(sync_db.get_active_orders, restaurant_id)


# ==============================================================================
# ASYNC CUSTOMER OPERATIONS
# ==============================================================================

async def get_customer(phone_number: str) -> Optional[Customer]:
    """Non-blocking: look up a customer by phone number."""
    return await asyncio.to_thread(sync_db.get_customer, phone_number)


async def save_or_update_customer(customer: Customer) -> None:
    """Non-blocking: insert or update a customer record."""
    await asyncio.to_thread(sync_db.save_or_update_customer, customer)


async def add_order_to_history(phone_number: str, order_id: str) -> None:
    """Non-blocking: link an order to a customer's history."""
    await asyncio.to_thread(sync_db.add_order_to_history, phone_number, order_id)


# ==============================================================================
# ASYNC RESTAURANT CONFIGURATION
# ==============================================================================

async def get_restaurant_config(restaurant_id: int = 1) -> dict:
    """Non-blocking: get restaurant configuration."""
    return await asyncio.to_thread(sync_db.get_restaurant_config, restaurant_id)


async def get_restaurant_zones(restaurant_id: int) -> dict:
    """Non-blocking: get zone mapping for a restaurant."""
    return await asyncio.to_thread(sync_db.get_restaurant_zones, restaurant_id)


# ==============================================================================
# ASYNC SESSION OPERATIONS
# ==============================================================================

async def create_session(session_id: str, restaurant_id: int,
                         phone_number: Optional[str] = None) -> None:
    """Non-blocking: create a new session record."""
    await asyncio.to_thread(sync_db.create_session, session_id, restaurant_id, phone_number)


async def update_session(session_id: str, entities: Optional[dict] = None,
                         state: Optional[str] = None) -> None:
    """Non-blocking: update session state/entities."""
    await asyncio.to_thread(sync_db.update_session, session_id, entities, state)


async def get_session(session_id: str) -> Optional[dict]:
    """Non-blocking: retrieve a session by ID."""
    return await asyncio.to_thread(sync_db.get_session, session_id)


async def delete_session(session_id: str) -> None:
    """Non-blocking: remove a session record."""
    await asyncio.to_thread(sync_db.delete_session, session_id)


async def cleanup_session_orders(session_id: str) -> None:
    """
    Non-blocking: roll back PROVISIONAL orders for a disconnected session.
    
    Called from the WebSocket disconnect handler to ensure that abrupt
    hangups don't leave orphaned speculative orders in the database.
    """
    await asyncio.to_thread(sync_db.cleanup_session_orders, session_id)
    logger.warning(f"🔌 Session {session_id[:8]}... disconnected — cleanup complete")
