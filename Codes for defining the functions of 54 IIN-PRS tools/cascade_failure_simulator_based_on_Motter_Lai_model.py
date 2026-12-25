import json
from hashlib import sha256
from pathlib import Path

import networkx as nx

def cascade_failure_simulator_based_on_Motter_Lai_model(global_json_path, alpha=0.3):
    """Simulate a Motter-Lai cascade with node capacities equal to (1 + alpha) times the initial load."""

    with open(global_json_path, 'r') as f:
        paths = json.load(f)

    topo_path   = paths['interdependent_critical_infrastructures_networks']
    failed_path = paths['failure_node_after_HECRAS_simulations']

    with open(topo_path, 'r') as f:
        topo = json.load(f)
    with open(failed_path, 'r') as f:
        failed_json = json.load(f)
    initial_failed = set(failed_json['all_failed_nodes'])

    G = nx.Graph()
    for n in topo['nodes']:
        G.add_node(n['Code'], **n)
    for e in topo['edges']:
        G.add_edge(e['Start'], e['End'], **e)

    base_load = nx.betweenness_centrality(G, normalized=False)
    capacity  = {n: (1 + alpha) * base_load[n] for n in G}

    H             = G.copy()
    load_now = base_load.copy()
    current_fail = set(initial_failed)
    total_failed = set(initial_failed)
    fail_history = []

    while current_fail:
        for v in sorted(current_fail):
            fail_history.append({
                "failed_node": v,
                "initial_load": base_load.get(v, 0),
                "current_load": load_now.get(v, 0),
                "capacity": capacity[v]
            })

        H.remove_nodes_from(current_fail)
        if H.number_of_nodes() == 0:
            break

        load_now    = nx.betweenness_centrality(H, normalized=False)
        next_fail   = {n for n in H if load_now.get(n, 0) > capacity[n]}
        next_fail  -= total_failed

        current_fail = next_fail
        total_failed |= next_fail
    failed_node_list = sorted(total_failed)
    failed_node_count = len(failed_node_list)

    out_path = 'cascade_failure_simulator_based_on_Motter_Lai_model.json'
    result = {
        "failed_node_count": failed_node_count,
        "initial_failed_nodes": sorted(initial_failed),
        "all_failed_nodes": failed_node_list,
        "source_input_sha256": {
            key: sha256(Path(paths[key]).read_bytes()).hexdigest()
            for key in ("interdependent_critical_infrastructures_networks", "failure_node_after_HECRAS_simulations")
        },
        "fail_history": fail_history
    }

    with open(out_path, 'w') as f:
        json.dump(result, f, indent=4)

    paths['cascade_failure_simulator_based_on_Motter_Lai_model'] = out_path
    with open(global_json_path, 'w') as f:
        json.dump(paths, f, indent=4)

    print("result saved to Global_Data.json")
    return {
        "message": f"Cascade finished: {len(total_failed)}/{G.number_of_nodes()} nodes failed; result saved to '{out_path}'.",
        "failed_node_count": failed_node_count,
        "all_failed_nodes": failed_node_list
    }

if __name__ == "__main__":
    main_json_path = 'Global_Data.json'
    cascade_failure_simulator_based_on_Motter_Lai_model(main_json_path)
