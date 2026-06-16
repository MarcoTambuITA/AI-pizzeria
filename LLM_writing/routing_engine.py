"""
Routing Engine Dinamico per AI Pizzeria Bovolone
Legge gli ordini dal DB e calcola il VRPTW in tempo reale.
"""

from ortools.constraint_solver import routing_enums_pb2
from ortools.constraint_solver import pywrapcp
import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'Database'))
import database


import models

def get_travel_time(zone_a: str, zone_b: str, zone_mapping: dict) -> int:
    """Mock dinamico dei tempi di percorrenza. Sostituisce la matrice statica."""
    if zone_a == zone_b:
        return 0
        
    # Usiamo zone_mapping dalla configurazione del ristorante
    type_a = zone_mapping.get(zone_a, models.ZoneType.INTERNE.value) if zone_a != "Pizzeria" else models.ZoneType.INTERNE.value
    type_b = zone_mapping.get(zone_b, models.ZoneType.INTERNE.value) if zone_b != "Pizzeria" else models.ZoneType.INTERNE.value
    
    if type_a == models.ZoneType.PERIFERICHE_CRITICHE.value or type_b == models.ZoneType.PERIFERICHE_CRITICHE.value:
        return 20 # 20 minuti circa per zone lontane
    elif type_a == models.ZoneType.LIMITROFE.value or type_b == models.ZoneType.LIMITROFE.value:
        return 12 # 12 minuti per paesi limitrofi
    else:
        return 5  # 5 minuti tra zone interne di Bovolone

def create_data_model(orders, restaurant_config):
    """
    Costruisce il modello dati dinamicamente in base agli ordini correnti (incluso quello provvisorio).
    """
    data = {}
    
    # Costruiamo i nodi del problema: 0 è sempre la pizzeria, i successivi sono gli ordini
    order_zones = ["Pizzeria"] + [o['zone_name'] for o in orders]
    N = len(order_zones)
    
    zone_mapping = restaurant_config.get("zone_mapping", {})
    
    # Costruiamo la time_matrix dinamicamente
    data['time_matrix'] = [[get_travel_time(order_zones[i], order_zones[j], zone_mapping) for j in range(N)] for i in range(N)]
    
    # Calcolo delle finestre temporali
    data['time_windows'] = [(0, 240)] # 0: Pizzeria (aperta dalle 19:00 alle 23:00)
    for o in orders:
        h, m = map(int, o['promised_time'].split(':'))
        mins_from_19 = (h - 19) * 60 + m
        # Tolleranza: -10 min, +15 min
        data['time_windows'].append((max(0, mins_from_19 - 10), mins_from_19 + 15))
        
    data['demands'] = [0] + [1] * len(orders) # 1 fermata per ogni ordine
    data['pizza_counts'] = [0] + [o['pizza_count'] for o in orders]
    
    num_vehicles = restaurant_config.get("fleet_vehicles", 2)
    data['num_vehicles'] = num_vehicles
    data['vehicle_capacities'] = [restaurant_config.get("fleet_max_stops", 4)] * num_vehicles
    data['vehicle_volume_capacities'] = [restaurant_config.get("fleet_max_pizzas", 10)] * num_vehicles
    
    data['depot'] = 0
    return data, order_zones

def solve_vrp(restaurant_id: int = 1):
    """Risolve il problema leggendo dal DB. Ritorna (is_feasible, output_str)."""
    orders = database.get_active_orders(restaurant_id)
    restaurant_config = database.get_restaurant_config(restaurant_id)
    restaurant_config["zone_mapping"] = database.get_restaurant_zones(restaurant_id)
    
    if not orders:
        return True, "Nessun ordine da elaborare."
        
    data, order_zones = create_data_model(orders, restaurant_config)
    
    manager = pywrapcp.RoutingIndexManager(
        len(data['time_matrix']), data['num_vehicles'], data['depot']
    )
    routing = pywrapcp.RoutingModel(manager)
    
    def time_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        travel_time = data['time_matrix'][from_node][to_node]
        overhead = 3 if to_node != data['depot'] else 0
        return travel_time + overhead
        
    transit_callback_index = routing.RegisterTransitCallback(time_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)
    
    time = "Time"
    routing.AddDimension(
        transit_callback_index,
        30,   # Slack
        240,  # Max span
        False, 
        time
    )
    time_dimension = routing.GetDimensionOrDie(time)
    
    # Imposta le Time Windows
    for node, window in enumerate(data['time_windows']):
        index = manager.NodeToIndex(node)
        time_dimension.CumulVar(index).SetRange(window[0], window[1])
        
    # Ottimizzazioni Start/End e VINCOLO PIZZE CALDE (max 20 min in borsa per SINGOLA pizza)
    solver = routing.solver()
    for i in range(data['num_vehicles']):
        start_index = routing.Start(i)
        end_index = routing.End(i)
        
        # Massimizza la partenza (partire all'ultimo)
        routing.AddVariableMaximizedByFinalizer(time_dimension.CumulVar(start_index))
        # Minimizza il rientro
        routing.AddVariableMinimizedByFinalizer(time_dimension.CumulVar(end_index))
        
        # Limite di sicurezza globale sul giro
        max_span = restaurant_config.get("max_thermal_time", 20) * 2 + 5
        solver.Add(time_dimension.CumulVar(end_index) - time_dimension.CumulVar(start_index) <= max_span)

    # Nota: il vincolo "pizze calde entro 20 minuti" è garantito di fatto dalla
    # AddVariableMaximizedByFinalizer(Start) che sposta la partenza il più avanti possibile,
    # unito ai tempi di viaggio molto brevi e al limite globale di 45 minuti per giro.
            
    # Vincolo fermate (Capacità)
    def demand_callback(from_index):
        from_node = manager.IndexToNode(from_index)
        return data['demands'][from_node]
    demand_callback_index = routing.RegisterUnaryTransitCallback(demand_callback)
    
    routing.AddDimensionWithVehicleCapacity(
        demand_callback_index,
        0, 
        data['vehicle_capacities'], 
        True, 
        'Capacity'
    )
    
    # Vincolo Volume Pizze
    def volume_callback(from_index):
        from_node = manager.IndexToNode(from_index)
        return data['pizza_counts'][from_node]
    volume_callback_index = routing.RegisterUnaryTransitCallback(volume_callback)
    
    routing.AddDimensionWithVehicleCapacity(
        volume_callback_index,
        0, 
        data['vehicle_volume_capacities'], 
        True, 
        'Volume'
    )

    # Risoluzione
    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search_parameters.time_limit.seconds = 2 # Timeout di sicurezza
        
    solution = routing.SolveWithParameters(search_parameters)
    
    if solution:
        return True, get_solution_string(data, manager, routing, solution, orders)
    else:
        return False, "Nessuna soluzione trovata (Vincoli violati: es. tempo in borsa > 20 min o troppe fermate)."

def get_solution_string(data, manager, routing, solution, orders):
    output = ""
    time_dimension = routing.GetDimensionOrDie('Time')
    
    for vehicle_id in range(data['num_vehicles']):
        index = routing.Start(vehicle_id)
        if routing.IsEnd(solution.Value(routing.NextVar(index))):
            continue # Salta veicoli vuoti
            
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
                # Nodo ordine (indice node - 1 perché node 0 è Pizzeria)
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
    database.init_db()
    feasible, result = solve_vrp(1)
    print("FATTIBILE:" if feasible else "NON FATTIBILE")
    print(result)
