import json
from math import fsum
import networkx as nx

from service_restoration import initial_failures_for_assessment

def calculate_global_efficiency(graph):
    """Average reciprocal hop distance across all ordered pairs of distinct nodes."""
    node_count = graph.number_of_nodes()
    if node_count < 2:
        return 0.0

    # Unreachable pairs contribute zero and still count in the denominator.
    total_efficiency = fsum(1 / distance
                            for source, lengths in nx.all_pairs_shortest_path_length(graph)
                            for target, distance in lengths.items() if source != target)
    return total_efficiency / (node_count * (node_count - 1))


def post_disaster_assessment_based_on_global_network_efficiency(global_json_path: str):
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

    efficiency_before = calculate_global_efficiency(G)

    with open(cascade_file, 'r') as f:
        cascade_data = json.load(f)
    initial_nodes = initial_failures_for_assessment(file_paths, cascade_data)
    all_failed_nodes = set(cascade_data.get("all_failed_nodes", cascade_data.get("failed_nodes", [])))

    remaining_nodes = [node for node in G.nodes if node not in all_failed_nodes]

    G_after_failure = G.copy()
    G_after_failure.remove_nodes_from(all_failed_nodes)

    efficiency_after = calculate_global_efficiency(G_after_failure)

    result = {
        'initial_attack_nodes': initial_nodes,
        'all_failed_nodes': list(all_failed_nodes),
        'number_of_failed_nodes': len(all_failed_nodes),
        'remaining_nodes': remaining_nodes,
        'number_of_remaining_nodes': len(remaining_nodes),
        'efficiency_before': efficiency_before,
        'efficiency_after': efficiency_after,
        'network_resilience_efficiency': efficiency_after / efficiency_before if efficiency_before > 0 else 0,
    }

    output_json_path = 'post_disaster_assessment_based_on_global_network_efficiency.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    print(f"Network resilience assessment results saved to {output_json_path}")

    file_paths['post_disaster_assessment_based_on_global_network_efficiency'] = output_json_path
    with open(global_json_path, 'w') as file:
        json.dump(file_paths, file, indent=4)

    print(f"Global_Data.json updated with network resilience result path.")


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    post_disaster_assessment_based_on_global_network_efficiency(global_json_path)
