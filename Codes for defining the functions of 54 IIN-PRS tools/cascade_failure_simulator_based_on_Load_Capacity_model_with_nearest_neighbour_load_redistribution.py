import json
import networkx as nx
import math

def cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution(main_json_path):
    main_json_path = main_json_path.strip().replace('"', '')
    output_json_path = 'cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution.json'

    with open(main_json_path, 'r') as f:
        file_paths = json.load(f)

    with open(file_paths['interdependent_critical_infrastructures_networks'], 'r') as f:
        network_topology = json.load(f)

    with open(file_paths['load_distribution'], 'r') as f:
        load_distribution = json.load(f)

    with open(file_paths['failure_node_after_HECRAS_simulations'], 'r') as f:
        flooded_data = json.load(f)

    G = nx.DiGraph()

    node_positions = {}
    for node in network_topology['nodes']:
        G.add_node(node['Code'], **node)
        node_positions[node['Code']] = node['Coordinates']

    for edge in network_topology['edges']:
        G.add_edge(edge['Start'], edge['End'], **edge)

    node_data = {entry['Code']: {'load': entry['Initial Load'], 'capacity': entry['Capacity']} for entry in
                 load_distribution['nodes']}

    failed_nodes = set(flooded_data['all_failed_nodes'])

    cascading_failures = []
    processed_failed_nodes = set(failed_nodes)

    while failed_nodes:
        new_failed_nodes = set()
        for node in sorted(failed_nodes):
            if not G.has_node(node):
                continue

            cascading_failures.append({
                'failed_node': node,
                'load': node_data[node]['load'],
                'capacity': node_data[node]['capacity']
            })

            neighbors = [edge[1] for edge in G.out_edges(node)]
            if neighbors:
                nearest_neighbor = min(
                    neighbors,
                    key=lambda neighbor: (node_positions[node][0] - node_positions[neighbor][0]) ** 2 +
                                           (node_positions[node][1] - node_positions[neighbor][1]) ** 2
                )

                node_data[nearest_neighbor]['load'] += node_data[node]['load']

                if node_data[nearest_neighbor]['load'] > node_data[nearest_neighbor]['capacity'] and nearest_neighbor not in processed_failed_nodes:
                    new_failed_nodes.add(nearest_neighbor)

        processed_failed_nodes.update(new_failed_nodes)
        failed_nodes = new_failed_nodes

    with open(output_json_path, 'w') as f:
        json.dump(cascading_failures, f, indent=4)

    file_paths['cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution'] = output_json_path
    with open(main_json_path, 'w') as f:
        json.dump(file_paths, f, indent=4)

    return "The cascading failure behavior has been simulated and saved to the specified JSON files."

if __name__ == "__main__":
    main_json_path = 'Global_Data.json'
    cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution(main_json_path)
