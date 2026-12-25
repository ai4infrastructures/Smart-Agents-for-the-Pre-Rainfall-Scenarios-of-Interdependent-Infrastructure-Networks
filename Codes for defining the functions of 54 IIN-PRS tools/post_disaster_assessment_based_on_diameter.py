import json
from pathlib import Path

import networkx as nx

from service_restoration import MOTTER_LAI_FAILURE_KEY, initial_failures_for_assessment


UNIFORM_CASCADE = "cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution"
NEAREST_CASCADE = "cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution"
DIAMETER_KEY = "post_disaster_assessment_based_on_diameter"
OUTPUTS = {
    MOTTER_LAI_FAILURE_KEY: (DIAMETER_KEY, Path(f"{DIAMETER_KEY}.json")),
    UNIFORM_CASCADE: (f"{DIAMETER_KEY}_after_uniform_load_redistribution",
                      Path(f"uniform_{DIAMETER_KEY}.json")),
    NEAREST_CASCADE: (f"{DIAMETER_KEY}_after_nearest_neighbour_load_redistribution",
                      Path(f"nearest_neighbour_{DIAMETER_KEY}.json")),
}


def post_disaster_assessment_based_on_diameter(global_json_path: str, *, cascade_key=MOTTER_LAI_FAILURE_KEY):
    with open(global_json_path, 'r') as file:
        file_paths = json.load(file)
        network_file = file_paths.get('interdependent_critical_infrastructures_networks')
        cascade_file = file_paths[cascade_key]
    output_key, output_json_path = OUTPUTS[cascade_key]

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

    if not nodes:
        return "Error: Network data is incomplete."

    G = nx.DiGraph()
    for node in nodes:
        G.add_node(node['Code'], **node)
    for edge in edges:
        G.add_edge(edge['Start'], edge['End'], **edge)

    total_nodes = G.number_of_nodes()
    if total_nodes == 0:
        return "Error: The network is empty."

    # Calculate the network diameter in the largest weakly connected component before failure
    largest_wcc_before = max(nx.weakly_connected_components(G), key=len)
    subgraph_before = G.subgraph(largest_wcc_before).to_undirected()
    if nx.is_connected(subgraph_before):
        diameter_before = nx.diameter(subgraph_before)
    else:
        diameter_before = float('inf')

    with open(cascade_file, 'r') as f:
        cascade_data = json.load(f)
    if isinstance(cascade_data, list):
        # Load-capacity models store the failure history as a list of node records.
        all_failed_nodes = {row["failed_node"] for row in cascade_data}
        initial_nodes = initial_failures_for_assessment(file_paths, {})
    else:
        failed = cascade_data["all_failed_nodes"] if "all_failed_nodes" in cascade_data else cascade_data["failed_nodes"]
        all_failed_nodes = set(failed)
        initial_nodes = initial_failures_for_assessment(file_paths, cascade_data)
    if all_failed_nodes.difference(G):
        raise ValueError(f"The cascade result contains facilities outside the supplied network: {cascade_file}")

    remaining_nodes = [node for node in G.nodes if node not in all_failed_nodes]

    G_after_failure = G.copy()
    G_after_failure.remove_nodes_from(all_failed_nodes)

    if G_after_failure.number_of_nodes() > 0:
        largest_wcc_after = max(nx.weakly_connected_components(G_after_failure), key=len)
        subgraph_after = G_after_failure.subgraph(largest_wcc_after).to_undirected()
        if nx.is_connected(subgraph_after):
            diameter_after = nx.diameter(subgraph_after)
        else:
            diameter_after = float('inf')
    else:
        diameter_after = None

    network_resilience = diameter_before / diameter_after if diameter_after else 0

    result = {
        'initial_attack_nodes': initial_nodes,
        'all_failed_nodes': sorted(all_failed_nodes),
        'number_of_failed_nodes': len(all_failed_nodes),
        'remaining_nodes': remaining_nodes,
        'number_of_remaining_nodes': len(remaining_nodes),
        'diameter_before': diameter_before,
        'diameter_after': diameter_after,
        'network_resilience': network_resilience,
    }

    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    print(f"Network resilience assessment results saved to {output_json_path}")

    file_paths[output_key] = output_json_path.as_posix()
    with open(global_json_path, 'w') as file:
        json.dump(file_paths, file, indent=4)

    print(f"Global_Data.json updated with network resilience result path.")
    return f"Saved the network diameter assessment to {output_json_path.as_posix()}."

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    post_disaster_assessment_based_on_diameter(global_json_path)
