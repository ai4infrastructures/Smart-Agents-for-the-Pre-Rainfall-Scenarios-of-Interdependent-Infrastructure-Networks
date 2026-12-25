import json
import networkx as nx
from collections import defaultdict
from pulp import LpMaximize, LpProblem, LpStatusOptimal, LpVariable, lpSum, value
from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration


def recovery_plan_determined_under_resource_constraints(global_json_path):
    global_json_path = global_json_path.strip()
    with open(global_json_path, 'r') as f:
        global_data = json.load(f)

    try:
        with open(global_data["resource_constrained_interdependent_critical_infrastructures_networks"], 'r') as f:
            network_data = json.load(f)

        with open(global_data["population_data"], 'r') as f:
            population_data = json.load(f)

        with open(global_data[MOTTER_LAI_FAILURE_KEY], 'r') as f:
            failure_data = json.load(f)
        failed_nodes = failure_data["all_failed_nodes"]

    except Exception as e:
        return {"status": "error", "message": f"Data loading failed: {str(e)}"}

    restoration = ServiceRestoration(network_data, failed_nodes, population_data, failure_data.get("all_failed_edges", ()))

    G = nx.DiGraph()
    node_service_areas = defaultdict(list)

    for node in network_data["nodes"]:
        if not isinstance(node, dict) or "Code" not in node:
            continue

        G.add_node(node["Code"], **node)
        areas = [a.strip() for a in str(node.get("Service Area", "")).split(',') if a.strip()]

        node_service_areas[node["Code"]] = areas

    for edge in network_data["edges"]:
        if edge["Start"] in G.nodes and edge["End"] in G.nodes:
            G.add_edge(edge["Start"], edge["End"], **edge)

    RESOURCE_LIMITS = {'type_1': 50, 'type_2': 40, 'type_3': 30}

    initial_served_areas = restoration.service_areas(restoration.initial_operational, majority=True)
    initial_failed_areas = set(restoration.providers_by_area) - initial_served_areas
    initial_affected_population = restoration.population_of(initial_failed_areas)

    nodes_data = []
    for node_code in failed_nodes:
        node_info = next((n for n in network_data["nodes"] if n.get("Code") == node_code), None)
        if not node_info:
            continue

        demands = {
            'type_1': node_info.get("resource_demand_type_1", 1),
            'type_2': node_info.get("resource_demand_type_2", 1),
            'type_3': node_info.get("resource_demand_type_3", 1)
        }

        # Rank nodes by service area count per unit of resource demand.
        degree = G.degree(node_code)
        service_count = len(node_service_areas.get(node_code, [])) or 1

        node_value = (service_count) / (sum(demands.values()) or 1)

        nodes_data.append({
            'code': node_code,
            'value': node_value,
            'demands': demands,
            'info': node_info,
            'service_areas': node_service_areas.get(node_code, [])
        })

    if len(nodes_data) != len(failed_nodes) or len(set(failed_nodes)) != len(failed_nodes):
        return {"status": "error", "message": "Invalid or duplicate facilities in the cascade failure set."}

    prob = LpProblem("Network_Recovery", LpMaximize)
    node_vars = {i: LpVariable(f"node_{i}", cat="Binary") for i in range(len(nodes_data))}

    prob += lpSum(nodes_data[i]['value'] * node_vars[i] for i in range(len(nodes_data)))
    for res_type in RESOURCE_LIMITS:
        prob += lpSum(nodes_data[i]['demands'][res_type] * node_vars[i]
                      for i in range(len(nodes_data))) <= RESOURCE_LIMITS[res_type]

    try:
        status = prob.solve() if nodes_data else LpStatusOptimal
    except Exception as e:
        return {"status": "error", "message": f"LP solver failed: {str(e)}"}
    if status != LpStatusOptimal:
        return {"status": "error", "message": f"The resource allocation solver did not find an optimal solution ({status})."}

    new_nodes = []
    resource_usage = {k: 0 for k in RESOURCE_LIMITS}
    restored_nodes = [nodes_data[i]['code'] for i in range(len(nodes_data)) if value(node_vars[i]) == 1]

    operational = restoration.operational_nodes(restored_nodes)
    served_areas = restoration.service_areas(operational, majority=True)
    restored_areas = initial_failed_areas & served_areas
    restored_population = restoration.population_of(restored_areas)
    still_failed_areas = initial_failed_areas - served_areas
    still_affected_population = restoration.population_of(still_failed_areas)

    for i in range(len(nodes_data)):
        if value(node_vars[i]) == 1:
            original_node = nodes_data[i]['info']
            backup_node = original_node.copy()
            backup_node["Code"] = f"Backup_{original_node['Code']}"
            backup_node["Facility"] = f"Backup_{original_node.get('Facility', 'Facility')}"

            backup_node.update({
                "resource_demand_type_1": nodes_data[i]['demands']['type_1'],
                "resource_demand_type_2": nodes_data[i]['demands']['type_2'],
                "resource_demand_type_3": nodes_data[i]['demands']['type_3']
            })

            new_nodes.append(backup_node)
            for res in resource_usage:
                resource_usage[res] += nodes_data[i]['demands'][res]

    output_data = {
        "initial_state": {
            "failed_nodes": failed_nodes,
            "failed_areas": list(initial_failed_areas),
            "affected_population": initial_affected_population,
        },
        "recovery_results": {
            "restored_nodes": restored_nodes,
            "service_restored_nodes": sorted(operational - restoration.initial_operational),
            "new_backup_nodes": new_nodes,
            "restored_areas": list(restored_areas),
            "restored_population": restored_population,
            "remaining_failed_areas": list(still_failed_areas),
            "remaining_affected_population": still_affected_population,
            "resource_usage": resource_usage,
            "resource_utilization": {k: f"{v / RESOURCE_LIMITS[k]:.1%}" for k, v in resource_usage.items()},
            "total_restored_value": sum(
                nodes_data[i]['value'] for i in range(len(nodes_data)) if value(node_vars[i]) == 1),
            "lp_status": status
        },
        "parameters": {
            "resource_limits": RESOURCE_LIMITS,
            "area_failure_threshold": ">50% of assigned serving nodes unavailable"
        }
    }

    output_path = 'recovery_plan_determined_under_resource_constraints.json'
    try:
        with open(output_path, 'w') as f:
            json.dump(output_data, f, indent=4)

        global_data["recovery_plan_determined_under_resource_constraints"] = output_path
        with open(global_json_path, 'w') as f:
            json.dump(global_data, f, indent=4)
    except Exception as e:
        return {"status": "error", "message": f"Failed to save results: {str(e)}"}

    return {
        "status": "success",
        "summary": {
            "initial_failed_areas": len(initial_failed_areas),
            "initial_affected_population": initial_affected_population,
            "restored_areas": len(restored_areas),
            "restored_population": restored_population,
            "remaining_failed_areas": len(still_failed_areas),
            "remaining_affected_population": still_affected_population,
            "resource_utilization": output_data["recovery_results"]["resource_utilization"],
        },
        "output_file": output_path
    }


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_plan_determined_under_resource_constraints(global_json_path)
