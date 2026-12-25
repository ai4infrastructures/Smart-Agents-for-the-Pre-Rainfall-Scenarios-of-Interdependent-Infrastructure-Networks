import json
import networkx as nx
import random

def cascade_failure_simulator_based_on_Monte_Carlo_model(global_json_path: str,num_simulations=10,propagation_probs=None):
    with open(global_json_path, 'r') as f:
        file_paths = json.load(f)
    network_file = file_paths.get('interdependent_critical_infrastructures_networks')
    flooded_file = file_paths.get('failure_node_after_HECRAS_simulations')
    if not network_file:
        print("No network file found in Global_Data.json.")
        return

    if not flooded_file:
        print("No flooded-nodes file found in Global_Data.json.")
        return

    with open(flooded_file, 'r') as f:
        flooded_data = json.load(f)

    initial_failed_list = flooded_data['all_failed_nodes']
    initial_failed_set = set(initial_failed_list)

    with open(network_file, 'r') as f:
        network_data = json.load(f)
    nodes = network_data.get('nodes', [])
    edges = network_data.get('edges', [])
    if not nodes or not edges:
        print("Network data is incomplete.")
        return

    total_nodes = len(nodes)

    G_original = nx.DiGraph()
    for node in nodes:
        G_original.add_node(node['Code'], **node)
    for edge in edges:
        G_original.add_edge(edge['Start'], edge['End'], **edge)

    if propagation_probs is None:
        propagation_probs = {
            "power": 0.4,
            "water": 0.2,
            "gas":   0.1
        }

    simulation_results = []
    for sim_id in range(1, num_simulations + 1):
        failed_set = set(initial_failed_set)
        failed_order = list(initial_failed_list)
        new_failures = list(initial_failed_list)
        while new_failures:
            current_failures = []
            for u in new_failures:
                for v in G_original.successors(u):
                    if v in failed_set or v in current_failures:
                        continue

                    infra = G_original.nodes[v].get("Infrastructure Type")
                    p = propagation_probs.get(infra, 0.3)

                    if random.random() < p:
                        current_failures.append(v)

            new_failures = current_failures
            for fn in new_failures:
                failed_order.append(fn)
                failed_set.add(fn)

        result = {
            "simulation": sim_id,
            "final_failed_nodes": failed_order,
            "number_of_failed_nodes": len(failed_order),
            "failure_rate": len(failed_order) / total_nodes
        }
        simulation_results.append(result)

    for result in simulation_results:
        print(
            f"Simulation {result['simulation']}: {result['number_of_failed_nodes']} failed nodes out of {total_nodes} "
            f"({result['failure_rate']:.2%})")

    output_json_path = "cascade_failure_simulator_based_on_Monte_Carlo_model.json"
    with open(output_json_path, 'w') as f:
        json.dump(simulation_results, f, indent=4)
    print(f"results saved to {output_json_path}")

    file_paths['cascade_failure_simulator_based_on_Monte_Carlo_model'] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(file_paths, f, indent=4)

    return simulation_results

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    cascade_failure_simulator_based_on_Monte_Carlo_model(global_json_path, num_simulations=10)
