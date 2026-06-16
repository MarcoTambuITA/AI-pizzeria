"""
Booking tool: verifies order feasibility and manages the booking lifecycle.

This is the core "bridge" between the LLM conversation and the logistical
backend. When the LLM has collected all order details, it calls this tool
to attempt a booking:

1. Validates business rules (e.g., minimum order for peripheral zones)
2. Inserts a PROVISIONAL order into the database
3. Runs the VRP solver to check fleet feasibility
4. Commits or rolls back the order based on the result

Extracted from LLM_writing/interpreter.py — logic preserved, imports fixed.
"""

import json

from loguru import logger

from pizzeria.database import sync_db
from pizzeria.database.models import ZoneType
from pizzeria.tools.routing import solve_vrp


def check_and_book_slot(restaurant_id: int, customer_name: str, zone_name: str,
                        pizza_count: int, promised_time: str, pizza_cost: float) -> str:
    """
    Attempt to book a delivery slot. Returns a JSON string with the result.
    
    This function is BLOCKING (OR-Tools solver) and must be called via
    asyncio.to_thread() from the async pipeline.
    
    Flow:
      1. Check minimum order rules for peripheral zones
      2. Insert PROVISIONAL order in DB
      3. Run VRP solver with all active orders
      4. If feasible → CONFIRMED, else → ROLLBACK
    
    Args:
        restaurant_id: Tenant restaurant ID.
        customer_name: Customer name for the order.
        zone_name: Delivery zone (resolved from geocoding).
        pizza_count: Total number of pizzas.
        promised_time: Requested delivery time (HH:MM).
        pizza_cost: Calculated cost of the pizzas.
    
    Returns:
        JSON string with status and details.
    """
    logger.info(
        f"⚙️ Booking attempt: {pizza_count} pizzas for {customer_name} "
        f"({zone_name}) at {promised_time}"
    )

    # === Step 1: Business rule validation ===
    zone_mapping = sync_db.get_restaurant_zones(restaurant_id)
    zone_type = zone_mapping.get(zone_name, ZoneType.INTERNE.value)

    if zone_type == ZoneType.PERIFERICHE_CRITICHE.value and pizza_count < 6:
        logger.warning(
            f"⚙️ REJECTED: Peripheral zone {zone_name} requires min 6 pizzas, "
            f"got {pizza_count}"
        )
        return json.dumps({
            "status": "REJECTED_MINIMUM_ORDER",
            "reason": (
                f"Zona periferica ({zone_name}) richiede minimo 6 pizze per "
                f"consegna automatica. Ordinate: {pizza_count}. "
                f"Istruzione per LLM: Chiedi scusa e dì che per distanze del "
                f"genere devi chiedere il permesso al pizzaiolo, chiedendo di "
                f"attendere in linea."
            )
        })

    # === Step 2: Insert PROVISIONAL order ===
    total_price = pizza_cost + 1.00  # €1.00 fixed delivery fee
    order_id = sync_db.add_provisional_order(
        restaurant_id, customer_name, zone_name, pizza_count, promised_time, total_price
    )

    # === Step 3: Run VRP solver with all orders (including the new provisional one) ===
    try:
        is_feasible, details = solve_vrp(restaurant_id)
    except Exception as e:
        # If the solver crashes, roll back the provisional order
        logger.error(f"⚙️ VRP solver error: {e}")
        sync_db.rollback_provisional_order(order_id)
        return json.dumps({
            "status": "REJECTED_LOGISTICS",
            "reason": (
                "Errore interno nel calcolo dei giri. "
                "Istruzione per LLM: Scusati con il cliente e di' che stai "
                "verificando la disponibilità, chiedi di attendere un momento."
            )
        })

    # === Step 4: Commit or rollback ===
    if is_feasible:
        sync_db.commit_provisional_order(order_id)
        logger.success(
            f"⚙️ APPROVED: Order {order_id} for {customer_name} at {promised_time}"
        )
        return json.dumps({
            "status": "APPROVED",
            "order_id": order_id,
            "promised_time": promised_time,
            "total_price": total_price,
        })
    else:
        sync_db.rollback_provisional_order(order_id)
        logger.warning(
            f"⚙️ REJECTED: No feasible route for {customer_name} at {promised_time}"
        )
        return json.dumps({
            "status": "REJECTED_LOGISTICS",
            "reason": (
                "A quell'orario non c'è spazio logistico (troppe pizze o tempo "
                "in auto sforato). "
                "Istruzione per LLM: Non rifiutare l'ordine categoricamente. "
                "Proponi un orario alternativo (massimo 30 min prima/dopo) oppure "
                "dì che devi chiedere alla centralinista/pizzaiolo."
            )
        })
