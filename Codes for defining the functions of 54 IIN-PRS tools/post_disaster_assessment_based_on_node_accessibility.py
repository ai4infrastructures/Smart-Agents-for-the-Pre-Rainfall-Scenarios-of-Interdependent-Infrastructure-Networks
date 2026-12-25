import json
import networkx as nx

from service_restoration import initial_failures_for_assessment

def post_disaster_assessment_based_on_node_accessibility(global_json_path: str):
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

    largest_wcc_before = max(nx.weakly_connected_components(G), key=len)
    subgraph_before = G.subgraph(largest_wcc_before)
    accessibility_before = sum(len(nx.descendants(subgraph_before, node)) for node in subgraph_before) / (total_nodes * (total_nodes - 1))

    with open(cascade_file, 'r') as f:
        cascade_data = json.load(f)
    initial_nodes = initial_failures_for_assessment(file_paths, cascade_data)
    all_failed_nodes = set(cascade_data.get("all_failed_nodes", cascade_data.get("failed_nodes", [])))

    remaining_nodes = [node for node in G.nodes if node not in all_failed_nodes]

    G_after_failure = G.copy()
    G_after_failure.remove_nodes_from(all_failed_nodes)

    if G_after_failure.number_of_nodes() > 0:
        largest_wcc_after = max(nx.weakly_connected_components(G_after_failure), key=len)
        subgraph_after = G_after_failure.subgraph(largest_wcc_after)
        accessibility_after = sum(len(nx.descendants(subgraph_after, node)) for node in subgraph_after) / (total_nodes * (total_nodes - 1))
    else:
        accessibility_after = 0

    network_resilience = accessibility_after / accessibility_before if accessibility_before > 0 else 0

    result = {
        'initial_attack_nodes': initial_nodes,
        'all_failed_nodes': list(all_failed_nodes),
        'number_of_failed_nodes': len(all_failed_nodes),
        'remaining_nodes': remaining_nodes,
        'number_of_remaining_nodes': len(remaining_nodes),
        'accessibility_before': accessibility_before,
        'accessibility_after': accessibility_after,
        'network_resilience': network_resilience,
    }

    output_json_path = 'post_disaster_assessment_based_on_node_accessibility.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    print(f"Network resilience assessment results saved to {output_json_path}")

    file_paths['post_disaster_assessment_based_on_node_accessibility'] = output_json_path
    with open(global_json_path, 'w') as file:
        json.dump(file_paths, file, indent=4)

    print(f"Global_Data.json updated with network resilience result path.")

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    post_disaster_assessment_based_on_node_accessibility(global_json_path)
