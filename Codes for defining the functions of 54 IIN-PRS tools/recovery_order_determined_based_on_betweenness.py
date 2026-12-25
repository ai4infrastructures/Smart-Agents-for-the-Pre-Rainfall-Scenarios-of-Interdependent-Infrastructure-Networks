import json
import networkx as nx

from service_restoration import MOTTER_LAI_FAILURE_KEY


def recovery_order_determined_based_on_betweenness(global_json_path):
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
        failed_nodes = failure_data.get("all_failed_nodes", [])

    G_full = nx.DiGraph()
    for node in nodes:
        G_full.add_node(node['Code'], **node)
    for edge in edges:
        G_full.add_edge(edge['Start'], edge['End'], **edge)

    G_active = G_full.copy()
    G_active.remove_nodes_from(failed_nodes)

    recovery_order = []
    remaining = set(failed_nodes)

    step = 0

    while remaining:
        step += 1
        best_node, best_score = None, -1.0

        for n in remaining:
            G_active.add_node(n, **G_full.nodes[n])
            for u, _, d in G_full.in_edges(n, data=True):
                if u in G_active:
                    G_active.add_edge(u, n, **d)
            for _, v, d in G_full.out_edges(n, data=True):
                if v in G_active:
                    G_active.add_edge(n, v, **d)

            bc_dict = nx.betweenness_centrality(G_active, normalized=True)
            score = bc_dict.get(n, 0.0)

            G_active.remove_node(n)

            if score > best_score:
                best_score, best_node = score, n

        recovery_order.append(best_node)
        remaining.remove(best_node)
        G_active.add_node(best_node, **G_full.nodes[best_node])
        for u, _, d in G_full.in_edges(best_node, data=True):
            if u in G_active: G_active.add_edge(u, best_node, **d)
        for _, v, d in G_full.out_edges(best_node, data=True):
            if v in G_active: G_active.add_edge(best_node, v, **d)

        print(f"Step {step}: Restore node {best_node} (dynamic BC={best_score:.4f})")

    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get('all_failed_edges', []),
        'failure_input': failure_file,
    }

    output_json_path = 'recovery_order_determined_based_on_betweenness.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    with open(global_json_path, 'r') as file:
        global_data = json.load(file)

    global_data['recovery_order_determined_based_on_betweenness'] = output_json_path

    with open(global_json_path, 'w') as file:
        json.dump(global_data, file, indent=4)

    print(f"Global_Data.json updated with result path.")
    return result

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_betweenness(global_json_path)
