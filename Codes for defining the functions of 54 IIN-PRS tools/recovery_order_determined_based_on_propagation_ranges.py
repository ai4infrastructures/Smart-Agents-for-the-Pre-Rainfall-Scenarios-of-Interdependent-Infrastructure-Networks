import json
import networkx as nx

from service_restoration import MOTTER_LAI_FAILURE_KEY

def recovery_order_determined_based_on_propagation_ranges(global_json_path):
    with open(global_json_path, 'r') as file:
        file_paths = json.load(file)
        network_file = file_paths.get('interdependent_critical_infrastructures_networks')
        failure_file = file_paths[MOTTER_LAI_FAILURE_KEY]
    if not network_file:
        print("No network file found in Global_Data.json.")
        return

    with open(network_file, 'r') as file:
        network_data = json.load(file)

    nodes = network_data.get('nodes', [])
    edges = network_data.get('edges', [])

    if not nodes or not edges:
        print("Error: Network data is incomplete.")
        return

    G = nx.DiGraph()
    for node in nodes:
        G.add_node(node['Code'], **node)
    for edge in edges:
        G.add_edge(edge['Start'], edge['End'], **edge)

    with open(failure_file, 'r') as file:
        failure_data = json.load(file)
        failed_nodes = failure_data.get('all_failed_nodes', [])

    # Calculate propagation range for each node (the number of reachable nodes)
    propagation_ranges = {}
    for node in failed_nodes:
        if node in G:
            reachable_nodes = list(nx.single_source_shortest_path_length(G, node))
            propagation_ranges[node] = len(reachable_nodes) - 1

    sorted_failed_nodes_by_propagation_range = sorted(propagation_ranges, key=propagation_ranges.get, reverse=True)

    recovery_order = sorted_failed_nodes_by_propagation_range

    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get('all_failed_edges', []),
        'failure_input': failure_file,
    }

    output_json_path = 'recovery_order_determined_based_on_propagation_ranges.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    with open(global_json_path, 'r') as file:
        global_data = json.load(file)

    global_data['recovery_order_determined_based_on_propagation_ranges'] = output_json_path

    with open(global_json_path, 'w') as file:
        json.dump(global_data, file, indent=4)

    print(f"Global_Data.json updated with recovery strategy result path.")

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_propagation_ranges(global_json_path)
