import json
import networkx as nx
import random
from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration, daily_repair_inputs

def recovery_plan_determined_based_on_WCC_by_GA(global_json_path):
    global_json_path = global_json_path.strip().replace('\n', '')

    with open(global_json_path, 'r') as f:
        global_data = json.load(f)

    network_path = global_data["resource_constrained_interdependent_critical_infrastructures_networks"]
    resource_constraints_path = global_data["resource_constraints_per_day"]
    cascading_failure_path = global_data[MOTTER_LAI_FAILURE_KEY]
    population_data_path = global_data["population_data"]

    with open(network_path, 'r') as f:
        network_data = json.load(f)
    with open(resource_constraints_path, 'r') as f:
        resource_constraints = json.load(f)["resource_constraints"]
    with open(cascading_failure_path, 'r') as f:
        failure_data = json.load(f)
    with open(population_data_path, 'r') as f:
        population_data = json.load(f)
    failed_nodes = failure_data["all_failed_nodes"]
    restoration = ServiceRestoration(network_data, failed_nodes, population_data, failure_data.get("all_failed_edges", ()))

    daily_resources, repair_needs = daily_repair_inputs(
        resource_constraints["repair_teams"], network_data["nodes"], failed_nodes,
    )
    resource_types = daily_resources.keys()

    def build_network(active_nodes):
        G = nx.Graph()
        for node in network_data['nodes']:
            if node['Code'] in active_nodes:
                G.add_node(node['Code'])
        for edge in network_data['edges']:
            if edge['Start'] in active_nodes and edge['End'] in active_nodes:
                G.add_edge(edge['Start'], edge['End'])
        return G

    population_size = 50
    generations = 100
    mutation_rate = 0.1

    def fitness(order):
        node_progress = {}
        remaining_order = list(order)
        recovered_nodes = set()
        WCC_total = 0

        while remaining_order or node_progress:
            available_resources = daily_resources.copy()
            recovered_today = []

            for node in remaining_order[:]:
                remaining_resources = node_progress.get(node) or repair_needs[node].copy()
                for rtype in resource_types:
                    allocation = min(remaining_resources[rtype], available_resources[rtype])
                    available_resources[rtype] -= allocation
                    remaining_resources[rtype] -= allocation

                if all(v == 0 for v in remaining_resources.values()):
                    recovered_today.append(node)
                    node_progress.pop(node, None)
                    remaining_order.remove(node)
                else:
                    node_progress[node] = remaining_resources

            recovered_nodes.update(recovered_today)
            G = build_network(recovered_nodes)
            WCC = len(max(nx.connected_components(G), key=len)) if len(G.nodes) > 0 else 0
            WCC_total += WCC

        return -WCC_total

    def mutate(order):
        if len(order) > 1 and random.random() < mutation_rate:
            idx1, idx2 = random.sample(range(len(order)), 2)
            order[idx1], order[idx2] = order[idx2], order[idx1]
        return order

    def crossover(parent1, parent2):
        if len(parent1) < 2:
            return parent1.copy()
        idx = random.randint(0, len(parent1) - 1)
        child = parent1[:idx] + [n for n in parent2 if n not in parent1[:idx]]
        return child

    population = [random.sample(failed_nodes, len(failed_nodes)) for _ in range(population_size)]

    for _ in range(generations):
        population = sorted(population, key=lambda x: fitness(x))
        next_generation = population[:10]
        while len(next_generation) < population_size:
            parents = random.sample(population[:20], 2)
            child = crossover(parents[0], parents[1])
            child = mutate(child)
            next_generation.append(child)
        population = next_generation

    best_order = population[0]
    recovered_nodes = set()
    daily_recovery_order = []

    day = 1
    node_progress = {}

    while best_order or node_progress:
        available_resources = daily_resources.copy()
        nodes_recovered_today = []
        resource_allocation_today = []

        for node in best_order[:]:
            remaining_resources = node_progress.get(node) or repair_needs[node].copy()
            allocation = {}
            for rtype in resource_types:
                allocated = min(remaining_resources[rtype], available_resources[rtype])
                available_resources[rtype] -= allocated
                allocation[rtype] = allocated
                remaining_resources[rtype] -= allocated

            resource_allocation_today.append({"node": node, "resources_used": allocation})

            if all(v == 0 for v in remaining_resources.values()):
                nodes_recovered_today.append(node)
                best_order.remove(node)
                node_progress.pop(node, None)
            else:
                node_progress[node] = remaining_resources

        recovered_nodes.update(nodes_recovered_today)
        G = build_network(recovered_nodes)
        WCC = len(max(nx.connected_components(G), key=len)) if len(G.nodes) > 0 else 0

        if resource_allocation_today:
            restored_areas = restoration.restored_areas(recovered_nodes)
            daily_recovery_order.append({
                "day": day,
                "recovered_nodes": nodes_recovered_today,
                "restored_areas": sorted(restored_areas),
                "cumulative_population_restored": restoration.population_of(restored_areas),
                "WCC": WCC,
                "resource_allocation": resource_allocation_today
            })

        day += 1

    output_json_path = 'recovery_plan_determined_based_on_WCC_by_GA.json'
    with open(output_json_path, 'w') as f:
        json.dump(daily_recovery_order, f, indent=4)

    global_data["recovery_plan_determined_based_on_WCC_by_GA"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_plan_determined_based_on_WCC_by_GA(global_json_path)
