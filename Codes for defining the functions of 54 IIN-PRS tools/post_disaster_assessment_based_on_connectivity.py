import json
import networkx as nx

from service_restoration import initial_failures_for_assessment

def post_disaster_assessment_based_on_connectivity(global_json_path: str):
    with open(global_json_path, 'r') as file:
        file_paths = json.load(file)
        network_file = file_paths.get('interdependent_critical_infrastructures_networks')
        cascade_file = file_paths.get('cascade_failure_simulator_based_on_Motter_Lai_model')

    if not network_file:
        print("No network file found in Global_Data.json.")
        return

    with open(network_file, 'r') as file:
        network_data = json.load(file)

    if not isinstance(network_data, dict):
        print("Error: The network data is not in the correct format.")
        return

    nodes = network_data.get('nodes', [])
    edges = network_data.get('edges', [])

    if not nodes or not edges:
        return "Error: Network data is incomplete."

    G = nx.DiGraph()
    for node in nodes:
        G.add_node(node['Code'], **node)
    for edge in edges:
        G.add_edge(edge['Start'], edge['End'], **edge)

    total_nodes = G.number_of_nodes()
    if total_nodes == 0:
        return "Error: The network is empty."

    connectivity_before = nx.node_connectivity(G.to_undirected())

    with open(cascade_file, 'r') as f:
        cascade_data = json.load(f)
    initial_nodes = initial_failures_for_assessment(file_paths, cascade_data)
    initially_failed_nodes = set(initial_nodes)
    all_failed_nodes = set(cascade_data.get("all_failed_nodes", cascade_data.get("failed_nodes", [])))

    remaining_nodes = [node for node in G.nodes if node not in all_failed_nodes]

    G_after_failure = G.copy()
    G_after_failure.remove_nodes_from(all_failed_nodes)

    if G_after_failure.number_of_nodes() >= 2:
        connectivity_after  = nx.node_connectivity(G_after_failure.to_undirected())
    else:
        connectivity_after = 0

    network_resilience = connectivity_before / connectivity_after if connectivity_after > 0 else 0

    result = {
        'initial_attack_nodes': initial_nodes,
        'all_failed_nodes': list(all_failed_nodes),
        'number_of_failed_nodes': len(all_failed_nodes),
        'remaining_nodes': remaining_nodes,
        'number_of_remaining_nodes': len(remaining_nodes),
        'connectivity_before': connectivity_before,
        'connectivity_after': connectivity_after,
        'network_resilience': network_resilience,
    }

    output_json_path = 'post_disaster_assessment_based_on_connectivity.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    print(f"Network resilience assessment results saved to {output_json_path}")

    file_paths['post_disaster_assessment_based_on_connectivity'] = output_json_path
    with open(global_json_path, 'w') as file:
        json.dump(file_paths, file, indent=4)

    print(f"Global_Data.json updated with network resilience result path.")

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    post_disaster_assessment_based_on_connectivity(global_json_path)
