import json
import networkx as nx

from service_restoration import MOTTER_LAI_FAILURE_KEY


def recovery_order_determined_based_on_node_degree(global_json_path):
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

    with open(failure_file, 'r') as file:
        failure_data = json.load(file)
        failed_nodes = failure_data.get('all_failed_nodes', [])

    G = nx.DiGraph()
    for node in nodes:
        G.add_node(node['Code'], **node)
    for edge in edges:
        G.add_edge(edge['Start'], edge['End'], **edge)

    failed_node_degrees = {node: G.degree(node) for node in failed_nodes if node in G.nodes}

    sorted_failed_nodes = sorted(failed_node_degrees, key=failed_node_degrees.get, reverse=True)

    recovery_order = sorted_failed_nodes

    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get('all_failed_edges', []),
        'failure_input': failure_file,
    }

    output_json_path = 'recovery_order_determined_based_on_node_degree.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    print(f"Recovery strategy saved to {output_json_path}")

    file_paths['recovery_order_determined_based_on_node_degree'] = output_json_path
    with open(global_json_path, 'w') as file:
        json.dump(file_paths, file, indent=4)

    print(f"Global_Data.json updated with result path.")
    return result

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_node_degree(global_json_path)
