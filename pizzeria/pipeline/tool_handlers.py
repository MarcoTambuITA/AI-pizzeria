"""
Pipecat-compatible async tool handlers.

Wraps the synchronous geocoding and booking tools into async handlers
that follow Pipecat's FunctionCallParams convention. Implements:

- Per-restaurant VRP lock to prevent race conditions
- asyncio.to_thread() offloading for CPU-bound OR-Tools solver
- cancel_on_interruption=False for the booking tool to prevent
  orphaned PROVISIONAL orders on barge-in
- Lock release in finally blocks for disconnect safety

Design Decision: Geocoding runs inline (< 1ms dict lookup, no blocking).
Booking is offloaded to a thread because OR-Tools blocks for up to 2s.
"""

import asyncio
import json
from typing import Callable, Any

from loguru import logger

from pizzeria.tools.geocoding import geocode_address
from pizzeria.tools.booking import check_and_book_slot


# ==============================================================================
# VRP SERIALIZATION LOCK
# ==============================================================================
# One lock per restaurant_id to serialize VRP evaluations.
# Prevents the race condition where two concurrent calls both insert
# PROVISIONAL orders and both see a feasible solution, exceeding capacity.

_vrp_locks: dict[int, asyncio.Lock] = {}


def get_vrp_lock(restaurant_id: int) -> asyncio.Lock:
    """Get or create the VRP serialization lock for a restaurant."""
    if restaurant_id not in _vrp_locks:
        _vrp_locks[restaurant_id] = asyncio.Lock()
    return _vrp_locks[restaurant_id]


# ==============================================================================
# TOOL HANDLER FACTORY
# ==============================================================================

def create_geocode_handler() -> Callable:
    """
    Create the async geocode_address handler for Pipecat.
    
    Geocoding is a simple dict lookup (< 1ms), so it runs inline
    without thread offloading.
    
    Returns:
        Async function compatible with Pipecat's FunctionCallParams.
    """
    async def handle_geocode_address(function_name, tool_call_id, args, llm, context, result_callback):
        address = args.get("address_string", "")
        logger.info(f"📍 [TOOL] geocode_address('{address}')")

        result = geocode_address(address)
        logger.info(f"📍 [TOOL] geocode result: {result}")

        await result_callback(json.loads(result))

    return handle_geocode_address


def create_booking_handler(restaurant_id: int) -> Callable:
    """
    Create the async check_and_book_slot handler for Pipecat.
    
    The restaurant_id is captured via closure for tenant isolation.
    The handler acquires the per-restaurant VRP lock before running
    the booking to prevent race conditions.
    
    The OR-Tools solver is offloaded to asyncio.to_thread() because:
    1. It blocks for up to 2 seconds
    2. OR-Tools is C++ and releases the GIL, so to_thread() provides
       genuine parallelism without blocking the audio pipeline
    
    IMPORTANT: This handler must be registered with cancel_on_interruption=False
    in Pipecat. If the user barges in while VRP is running, cancelling
    mid-solve would leave PROVISIONAL orders orphaned in the database.
    
    Args:
        restaurant_id: Tenant restaurant ID (captured in closure).
    
    Returns:
        Async function compatible with Pipecat's FunctionCallParams.
    """
    vrp_lock = get_vrp_lock(restaurant_id)

    async def handle_check_and_book_slot(function_name, tool_call_id, args, llm, context, result_callback):
        customer_name = args.get("customer_name", "Sconosciuto")
        zone_name = args.get("zone_name", "Bovolone Centro")
        pizza_count = int(args.get("pizza_count", 1))
        promised_time = args.get("promised_time", "20:00")
        pizza_cost = float(args.get("pizza_cost", 8.0))

        logger.info(
            f"⚙️ [TOOL] check_and_book_slot: "
            f"{pizza_count} pizzas for {customer_name} at {zone_name} ({promised_time})"
        )

        # Acquire VRP lock to serialize booking evaluations for this restaurant
        async with vrp_lock:
            logger.debug(f"🔒 VRP lock acquired for restaurant {restaurant_id}")
            try:
                # Offload blocking OR-Tools solver to thread pool
                result_str = await asyncio.to_thread(
                    check_and_book_slot,
                    restaurant_id,
                    customer_name,
                    zone_name,
                    pizza_count,
                    promised_time,
                    pizza_cost,
                )
            except Exception as e:
                logger.error(f"⚙️ [TOOL] Booking error: {e}")
                result_str = json.dumps({
                    "status": "REJECTED_LOGISTICS",
                    "reason": (
                        "Errore interno. Istruzione per LLM: Scusati con il "
                        "cliente e chiedi di riprovare tra un momento."
                    )
                })
            finally:
                logger.debug(f"🔓 VRP lock released for restaurant {restaurant_id}")

        result = json.loads(result_str)
        logger.info(f"⚙️ [TOOL] Booking result: {result.get('status')}")

        await result_callback(result)

    return handle_check_and_book_slot


# ==============================================================================
# TOOL SCHEMAS (for Pipecat LLM registration)
# ==============================================================================

GEOCODE_TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "geocode_address",
        "description": (
            "Cerca la via nel database locale per trovare a quale macro-zona "
            "o frazione appartiene. Usa questo tool appena il cliente ti dà la via!"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "address_string": {
                    "type": "string",
                    "description": "Il nome della via (es. 'Sorgente', 'Via Roma')",
                },
            },
            "required": ["address_string"],
        },
    },
}

BOOKING_TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "check_and_book_slot",
        "description": (
            "Inserisce l'ordine nel routing per verificare se è logisticamente "
            "fattibile. Ritorna un JSON con status APPROVED o REJECTED. "
            "Chiamalo SOLO quando hai tutte le info: nome, zona, numero pizze, "
            "orario e costo."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "customer_name": {
                    "type": "string",
                    "description": "Nome del cliente",
                },
                "zone_name": {
                    "type": "string",
                    "description": (
                        "Zona della consegna (es. 'Bovolone Centro', 'San Pierino', "
                        "'Villafontana', 'Salizzole', 'Asparetto')"
                    ),
                },
                "pizza_count": {
                    "type": "integer",
                    "description": "Numero totale di pizze",
                },
                "promised_time": {
                    "type": "string",
                    "description": "Orario concordato nel formato HH:MM",
                },
                "pizza_cost": {
                    "type": "number",
                    "description": "Costo calcolato delle pizze",
                },
            },
            "required": ["customer_name", "zone_name", "pizza_count", "promised_time", "pizza_cost"],
        },
    },
}
