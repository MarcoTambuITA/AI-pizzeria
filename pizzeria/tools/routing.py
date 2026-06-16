"""
VRP Routing Engine: dynamic delivery route optimization.

Reads active orders from the database and solves the Vehicle Routing
Problem with Time Windows (VRPTW) using Google OR-Tools. Evaluates
whether a new order can be feasibly added to the current delivery schedule
without violating thermal bag time limits, vehicle capacity, or time windows.

Migrated from LLM_writing/routing_engine.py — logic preserved, imports fixed.
"""

from ortools.constraint_solver import routing_enums_pb2
from ortools.constraint_solver import pywrapcp

from loguru import logger

from pizzeria.database import sync_db
from pizzeria.database.models import ZoneType


def get_travel_time(zone_a: str, zone_b: str, zone_mapping: dict) -> int:
    """
    Estimate travel time between two zones in minutes.
    
    Currently uses static estimates based on zone type. Phase 4 will
    replace this with Google Distance Matrix API for live, traffic-aware
    travel times.
    
    Args:
        zone_a: Origin zone name.
        zone_b: Destination zone name.
        zone_mapping: Dict mapping zone names to zone types.
    
    Returns:
        Estimated travel time in minutes.
    """
    if zone_a == zone_b:
        return 0

    type_a = zone_mapping.get(zone_a, ZoneType.INTERNE.value) if zone_a != "Pizzeria" else ZoneType.INTERNE.value
    type_b = zone_mapping.get(zone_b, ZoneType.INTERNE.value) if zone_b != "Pizzeria" else ZoneType.INTERNE.value

    if type_a == ZoneType.PERIFERICHE_CRITICHE.value or type_b == ZoneType.PERIFERICHE_CRITICHE.value:
        return 20  # 20 min for distant zones
    elif type_a == ZoneType.LIMITROFE.value or type_b == ZoneType.LIMITROFE.value:
        return 12  # 12 min for adjacent towns
    else:
        return 5   # 5 min between internal Bovolone zones


def create_data_model(orders: list[dict], restaurant_config: dict) -> tuple[dict, list[str]]:
    """
    Build the OR-Tools data model dynamically from current orders.
    
    Node 0 is always the pizzeria (depot). Subsequent nodes are orders.
    
    Args:
        orders: List of active order dicts from the database.
        restaurant_config: Restaurant configuration including zone mapping.
    
    Returns:
        Tuple of (data dict for OR-Tools, list of zone names per node).
    """
    data = {}

    # Build nodes: 0 = Pizzeria, 1..N = orders
    order_zones = ["Pizzeria"] + [o['zone_name'] for o in orders]
    N = len(order_zones)

    zone_mapping = restaurant_config.get("zone_mapping", {})

    # Dynamic time matrix
    data['time_matrix'] = [
        [get_travel_time(order_zones[i], order_zones[j], zone_mapping) for j in range(N)]
        for i in range(N)
    ]

    # Time windows: Pizzeria open 19:00-23:00 (0-240 min from 19:00)
    data['time_windows'] = [(0, 240)]
    for o in orders:
        h, m = map(int, o['promised_time'].split(':'))
        mins_from_19 = (h - 19) * 60 + m
        # Tolerance: -10 min early, +15 min late
        data['time_windows'].append((max(0, mins_from_19 - 10), mins_from_19 + 15))

    # Demands: 1 stop per order
    data['demands'] = [0] + [1] * len(orders)
    # Pizza counts per order
    data['pizza_counts'] = [0] + [o['pizza_count'] for o in orders]

    num_vehicles = restaurant_config.get("fleet_vehicles", 2)
    data['num_vehicles'] = num_vehicles
    data['vehicle_capacities'] = [restaurant_config.get("fleet_max_stops", 4)] * num_vehicles
    data['vehicle_volume_capacities'] = [restaurant_config.get("fleet_max_pizzas", 30)] * num_vehicles

    data['depot'] = 0
    return data, order_zones


def solve_vrp(restaurant_id: int = 1) -> tuple[bool, str]:
    """
    Solve the VRPTW for a restaurant by reading current orders from the DB.
    
    This function is CPU-bound (OR-Tools C++ solver) and should be called
    via asyncio.to_thread() from the async pipeline to avoid blocking.
    
    Args:
        restaurant_id: The restaurant to solve routing for.
    
    Returns:
        Tuple of (is_feasible: bool, details: str).
    """
    orders = sync_db.get_active_orders(restaurant_id)
    restaurant_config = sync_db.get_restaurant_config(restaurant_id)
    restaurant_config["zone_mapping"] = sync_db.get_restaurant_zones(restaurant_id)

    if not orders:
        return True, "Nessun ordine da elaborare."

    logger.info(f"🚗 VRP solve started: {len(orders)} orders for restaurant {restaurant_id}")

    data, order_zones = create_data_model(orders, restaurant_config)

    manager = pywrapcp.RoutingIndexManager(
        len(data['time_matrix']), data['num_vehicles'], data['depot']
    )
    routing = pywrapcp.RoutingModel(manager)

    # Time callback: travel time + 3 min overhead per delivery stop
    def time_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        travel_time = data['time_matrix'][from_node][to_node]
        overhead = 3 if to_node != data['depot'] else 0
        return travel_time + overhead

    transit_callback_index = routing.RegisterTransitCallback(time_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

    # Time dimension with slack
    time = "Time"
    routing.AddDimension(
        transit_callback_index,
        30,   # Slack (allow waiting)
        240,  # Max span (4 hours)
        False,
        time
    )
    time_dimension = routing.GetDimensionOrDie(time)

    # Set time windows for each node
    for node, window in enumerate(data['time_windows']):
        index = manager.NodeToIndex(node)
        time_dimension.CumulVar(index).SetRange(window[0], window[1])

    # Vehicle start/end optimization + thermal time constraint
    solver = routing.solver()
    max_thermal_time = restaurant_config.get("max_thermal_time", 20)

    for i in range(data['num_vehicles']):
        start_index = routing.Start(i)
        end_index = routing.End(i)

        # Maximize departure time (leave as late as possible)
        routing.AddVariableMaximizedByFinalizer(time_dimension.CumulVar(start_index))
        # Minimize return time
        routing.AddVariableMinimizedByFinalizer(time_dimension.CumulVar(end_index))

        # Global route span limit: thermal safety margin
        # max_thermal_time * 2 + 5 gives enough room for a round trip
        max_span = max_thermal_time * 2 + 5
        solver.Add(
            time_dimension.CumulVar(end_index) - time_dimension.CumulVar(start_index) <= max_span
        )

    # Stop capacity constraint
    def demand_callback(from_index):
        from_node = manager.IndexToNode(from_index)
        return data['demands'][from_node]

    demand_callback_index = routing.RegisterUnaryTransitCallback(demand_callback)
    routing.AddDimensionWithVehicleCapacity(
        demand_callback_index, 0, data['vehicle_capacities'], True, 'Capacity'
    )

    # Pizza volume capacity constraint
    def volume_callback(from_index):
        from_node = manager.IndexToNode(from_index)
        return data['pizza_counts'][from_node]

    volume_callback_index = routing.RegisterUnaryTransitCallback(volume_callback)
    routing.AddDimensionWithVehicleCapacity(
        volume_callback_index, 0, data['vehicle_volume_capacities'], True, 'Volume'
    )

    # Solve with timeout
    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search_parameters.time_limit.seconds = 2  # Safety timeout

    solution = routing.SolveWithParameters(search_parameters)

    if solution:
        result_str = _format_solution(data, manager, routing, solution, orders)
        logger.success(f"🚗 VRP solution FOUND for {len(orders)} orders")
        return True, result_str
    else:
        logger.warning(f"🚗 VRP INFEASIBLE for {len(orders)} orders")
        return False, "Nessuna soluzione trovata (Vincoli violati: es. tempo in borsa > 20 min o troppe fermate)."


def _format_solution(data: dict, manager, routing, solution, orders: list[dict]) -> str:
    """Format the VRP solution into a human-readable string."""
    output = ""
    time_dimension = routing.GetDimensionOrDie('Time')

    for vehicle_id in range(data['num_vehicles']):
        index = routing.Start(vehicle_id)
        if routing.IsEnd(solution.Value(routing.NextVar(index))):
            continue  # Skip empty vehicles

        output += f"🚗 Rotta del Driver {vehicle_id + 1}:\n"
        while not routing.IsEnd(index):
            time_var = time_dimension.CumulVar(index)
            node = manager.IndexToNode(index)

            min_time = solution.Min(time_var)
            h_min = 19 + min_time // 60
            m_min = min_time % 60
            time_str = f"{h_min:02d}:{m_min:02d}"

            if node == 0:
                output += f"  📍 Pizzeria (Partenza) [{time_str}]\n"
            else:
                order = orders[node - 1]
                output += f"  📍 {order['zone_name']} (Consegna a {order['customer_name']}) [{time_str}]\n"

            index = solution.Value(routing.NextVar(index))

        time_var = time_dimension.CumulVar(index)
        min_time = solution.Min(time_var)
        h_min = 19 + min_time // 60
        m_min = min_time % 60
        output += f"  🏠 Pizzeria (Rientro) [{h_min:02d}:{m_min:02d}]\n\n"

    return output


if __name__ == '__main__':
    sync_db.init_db(seed_demo_data=True)
    feasible, result = solve_vrp(1)
    print("FATTIBILE:" if feasible else "NON FATTIBILE:")
    print(result)
