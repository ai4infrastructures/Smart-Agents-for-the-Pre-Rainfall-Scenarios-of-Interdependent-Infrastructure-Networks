import json
import random
import networkx as nx
import math
import matplotlib.pyplot as plt

from service_restoration import MOTTER_LAI_FAILURE_KEY


def fitness(individual, edges):
    """
    Calculate the fitness of an individual, which is the sum of GSCC sizes after each node recovery step.
    :param individual: An individual representing the order of node recovery
    :param edges: List of edges in the network
    :return: Fitness value (sum of GSCC sizes)
    """
    G = nx.DiGraph()
    total = 0
    node_to_out = {}
    for e in edges:
        node_to_out.setdefault(e["Start"], []).append(e["End"])

    N = len(individual)
    for idx, node in enumerate(individual, start=1):
        G.add_node(node)
        for tgt in node_to_out.get(node, []):
            if tgt in G:
                G.add_edge(node, tgt)
        for src, tgts in node_to_out.items():
            if node in tgts and src in G:
                G.add_edge(src, node)

        try:
            gscc_size = len(max(nx.strongly_connected_components(G), key=len))
        except ValueError:
            gscc_size = 0

        weight = (N - idx + 1) / N
        total += gscc_size * weight

    return total


def generate_neighbor(solution):
    """
    Generate a neighbor solution by swapping two random nodes in the recovery order.
    :param solution: Current solution (node recovery order)
    :return: Neighbor solution
    """
    neighbor = solution.copy()
    if len(neighbor) < 2:
        return neighbor
    idx1, idx2 = random.sample(range(len(neighbor)), 2)
    neighbor[idx1], neighbor[idx2] = neighbor[idx2], neighbor[idx1]
    return neighbor


def acceptance_probability(current_fitness, neighbor_fitness, temperature):
    """
    Calculate the acceptance probability for the neighbor solution.
    :param current_fitness: Fitness of the current solution
    :param neighbor_fitness: Fitness of the neighbor solution
    :param temperature: Current temperature
    :return: Acceptance probability
    """
    if neighbor_fitness > current_fitness:
        return 1.0
    else:
        return math.exp((neighbor_fitness - current_fitness) / temperature)


def recovery_order_determined_based_on_GSCC_by_SA(global_json_path, initial_temperature=1000, cooling_rate=0.995,
                                   stopping_temperature=1e-3, max_iterations=100000):
    """
    Optimize the recovery order of failed nodes using simulated annealing with a GSCC-based objective.
    :param global_json_path: Path to the global data JSON file
    :param initial_temperature: Starting temperature for SA
    :param cooling_rate: Rate at which the temperature decreases
    :param stopping_temperature: Temperature at which the algorithm stops
    :param max_iterations: Maximum number of iterations
    :return: Confirmation that the result path has been registered
    """
    global_json_path = global_json_path.strip().replace('\n', '')

    with open(global_json_path, 'r') as f:
        global_data = json.load(f)

    network_path = global_data["interdependent_critical_infrastructures_networks"]
    failure_file = global_data[MOTTER_LAI_FAILURE_KEY]

    with open(network_path, 'r') as f:
        network_data = json.load(f)

    with open(failure_file, 'r') as f:
        failure_data = json.load(f)

    failed_nodes = failure_data["all_failed_nodes"]

    nodes = [node["Code"] for node in network_data["nodes"]]
    failed_nodes = [node for node in nodes if node in failed_nodes]

    edges = network_data.get("edges", [])

    current_solution = failed_nodes[:]
    random.shuffle(current_solution)
    current_fitness = fitness(current_solution, edges)

    best_solution = current_solution.copy()
    best_fitness = current_fitness

    temperature = initial_temperature
    iteration = 0

    temperature_history = [temperature]
    fitness_history = [current_fitness]

    while temperature > stopping_temperature and iteration < max_iterations:
        neighbor_solution = generate_neighbor(current_solution)
        neighbor_fitness = fitness(neighbor_solution, edges)

        ap = acceptance_probability(current_fitness, neighbor_fitness, temperature)
        if ap > random.random():
            current_solution = neighbor_solution
            current_fitness = neighbor_fitness

            if current_fitness > best_fitness:
                best_solution = current_solution.copy()
                best_fitness = current_fitness

        temperature *= cooling_rate
        iteration += 1

        temperature_history.append(temperature)
        fitness_history.append(best_fitness)

    plt.figure()
    plt.plot(temperature_history, label="Temperature")
    plt.xlabel("Iteration")
    plt.ylabel("Temperature")
    plt.title("Simulated Annealing: Temperature Decay Curve")
    plt.legend()
    plt.tight_layout()

    plt.show(block=False)
    plt.pause(2)
    plt.close()

    recovery_order = best_solution

    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get('all_failed_edges', []),
        'failure_input': failure_file,
    }

    output_json_path = 'recovery_order_determined_based_on_GSCC_by_SA.json'
    with open(output_json_path, 'w') as f:
        json.dump(result, f, indent=4)

    global_data["recovery_order_determined_based_on_GSCC_by_SA"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_GSCC_by_SA(global_json_path)
