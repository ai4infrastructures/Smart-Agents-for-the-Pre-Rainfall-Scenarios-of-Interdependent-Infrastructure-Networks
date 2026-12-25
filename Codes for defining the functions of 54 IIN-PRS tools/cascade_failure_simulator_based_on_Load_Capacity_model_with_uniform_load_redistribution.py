import json
import networkx as nx


def cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution(global_json_path):
    global_json_path = global_json_path.strip().replace('"', '')
    output_json_path = 'cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution.json'

    with open(global_json_path, 'r') as f:
        file_paths = json.load(f)

    with open(file_paths['interdependent_critical_infrastructures_networks'], 'r') as f:
        network_topology = json.load(f)

    with open(file_paths['load_distribution'], 'r') as f:
        load_distribution = json.load(f)


    with open(file_paths['failure_node_after_HECRAS_simulations'], 'r') as f:
        flooded_data = json.load(f)
    initial_failed_nodes = set(flooded_data['all_failed_nodes'])

    graph = nx.DiGraph()

    for node in network_topology['nodes']:
        graph.add_node(node['Code'], **node)

    for edge in network_topology['edges']:
        graph.add_edge(edge['Start'], edge['End'], **edge)

    node_data = {entry['Code']: {'load': entry['Initial Load'], 'capacity': entry['Capacity']}
                 for entry in load_distribution['nodes']}

    cascading_failures = []
    processed_failed_nodes = set(initial_failed_nodes)

    failed_nodes = initial_failed_nodes

    while failed_nodes:
        new_failed_nodes = set()
        for failed_node in failed_nodes:
            if not graph.has_node(failed_node):
                continue

            cascading_failures.append({
                'failed_node': failed_node,
                'load': node_data[failed_node]['load'],
                'capacity': node_data[failed_node]['capacity']
            })

            load_to_redistribute = node_data[failed_node]['load']
            node_data[failed_node]['load'] = 0

            neighbors = [target for _, target in graph.out_edges(failed_node)]
            if neighbors:
                load_per_neighbor = load_to_redistribute / len(neighbors)
                for neighbor in neighbors:
                    if neighbor in processed_failed_nodes:
                        continue

                    node_data[neighbor]['load'] += load_per_neighbor

                    if (node_data[neighbor]['load'] > node_data[neighbor]['capacity'] and
                            neighbor not in processed_failed_nodes and
                            neighbor not in new_failed_nodes):
                        new_failed_nodes.add(neighbor)

        processed_failed_nodes.update(new_failed_nodes)
        failed_nodes = new_failed_nodes

    with open(output_json_path, 'w') as f:
        json.dump(cascading_failures, f, indent=4)

    file_paths['cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution'] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(file_paths, f, indent=4)

    return "The cascading failure behavior has been simulated and saved to the specified JSON files."


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution(global_json_path)
