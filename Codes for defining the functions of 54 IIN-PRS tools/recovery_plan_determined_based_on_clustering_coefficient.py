import json
import networkx as nx
from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration, daily_repair_inputs

def recovery_plan_determined_based_on_clustering_coefficient(global_json_path):
    global_json_path = global_json_path.strip().replace('\n', '')

    with open(global_json_path, 'r') as f:
        global_data = json.load(f)

    network_path = global_data["resource_constrained_interdependent_critical_infrastructures_networks"]
    cascading_failure_path = global_data[MOTTER_LAI_FAILURE_KEY]
    resource_constraints_path = global_data["resource_constraints_per_day"]

    with open(network_path, 'r') as f:
        network_data = json.load(f)
    with open(cascading_failure_path, 'r') as f:
        cascading_failure_data = json.load(f)
    with open(resource_constraints_path, 'r') as f:
        resource_constraints = json.load(f)["resource_constraints"]

    G = nx.DiGraph()
    G.add_nodes_from(node["Code"] for node in network_data["nodes"])
    for edge in network_data['edges']:
        G.add_edge(edge['Start'], edge['End'])

    failed_nodes = cascading_failure_data['all_failed_nodes']
    daily_resources, repair_needs = daily_repair_inputs(
        resource_constraints["repair_teams"], network_data["nodes"], failed_nodes,
    )
    # Prioritize repairs by the intact-network local clustering coefficient.
    clustering = nx.clustering(G.to_undirected())
    failed_nodes = sorted(failed_nodes, key=lambda node: (-clustering[node], node))
    restoration = ServiceRestoration(network_data, failed_nodes, failed_edges=cascading_failure_data.get("all_failed_edges", ()))
    repaired_nodes = set()
    previously_restored_areas = set()
    resource_types = daily_resources.keys()

    G.remove_nodes_from(failed_nodes)

    node_progress = {}
    recovery_data = []
    day = 1

    while failed_nodes or node_progress:
        available_resources = daily_resources.copy()
        resources_used_today = []
        recovered_nodes_today = []

        for node in failed_nodes[:]:
            remaining_resources = node_progress.get(node) or repair_needs[node].copy()
            allocation = {}
            allocated_any = False

            for rtype in resource_types:
                allocated = min(remaining_resources[rtype], available_resources[rtype])
                if allocated > 0:
                    allocated_any = True
                available_resources[rtype] -= allocated
                allocation[rtype] = allocated
                remaining_resources[rtype] -= allocated

            if allocated_any:
                resources_used_today.append({"node": node, "resources_used": allocation})

            if all(v == 0 for v in remaining_resources.values()):
                recovered_nodes_today.append(node)
                failed_nodes.remove(node)
                node_progress.pop(node, None)

            else:
                node_progress[node] = remaining_resources

        if resources_used_today or recovered_nodes_today:
            G.add_nodes_from(recovered_nodes_today)
            for edge in network_data['edges']:
                if edge['Start'] in G and edge['End'] in G:
                    G.add_edge(edge['Start'], edge['End'])

            repaired_nodes.update(recovered_nodes_today)
            restored_areas = restoration.restored_areas(repaired_nodes)
            restored_areas_today = restored_areas - previously_restored_areas
            previously_restored_areas = restored_areas

            clustering_coefficient = nx.average_clustering(G.to_undirected())

            recovery_data.append({
                "day": day,
                "recovered_nodes": recovered_nodes_today,
                "restored_areas": list(restored_areas_today),
                "clustering_coefficient": clustering_coefficient,
                "resource_allocation": resources_used_today
            })

        day += 1

    output_json_path = 'recovery_plan_determined_based_on_clustering_coefficient.json'
    with open(output_json_path, 'w') as f:
        json.dump(recovery_data, f, indent=4)

    global_data["recovery_plan_determined_based_on_clustering_coefficient"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_plan_determined_based_on_clustering_coefficient(global_json_path)
