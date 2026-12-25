import json
import random
import networkx as nx
import matplotlib.pyplot as plt
import math

from service_restoration import MOTTER_LAI_FAILURE_KEY


def initialize_population(nodes, population_size):
    """
    Initialize the population with random permutations of nodes.
    :param nodes: List of all nodes
    :param population_size: Size of the population
    :return: List of initialized individuals
    """
    population = []
    for _ in range(population_size):
        individual = nodes[:]
        random.shuffle(individual)
        population.append(individual)
    return population


def build_edge_maps(edges):
    node_to_out_edges = {}
    node_to_in_edges  = {}
    for e in edges:
        s, t = e["Start"], e["End"]
        node_to_out_edges.setdefault(s, []).append(t)
        node_to_in_edges .setdefault(t, []).append(s)
    return node_to_out_edges, node_to_in_edges

def fitness(individual, node_to_out_edges, node_to_in_edges, total_nodes):
    G = nx.DiGraph()
    total = 0
    for step, node in enumerate(individual):
        G.add_node(node)

        for tgt in node_to_out_edges.get(node, []):
            if tgt in G:
                G.add_edge(node, tgt)

        for src in node_to_in_edges.get(node, []):
            if src in G:
                G.add_edge(src, node)

        if G.number_of_nodes() > 0:
            largest_scc = max(nx.strongly_connected_components(G), key=len)
            current_scc_size = len(largest_scc)

            remaining_steps = total_nodes - step
            weight = 1 / (remaining_steps + 1)

            total += current_scc_size * weight
    return total


def selection(population, fitness_scores, total_nodes, k):
    """
    Select k individuals by weighted roulette-wheel sampling with replacement.
    """
    total = sum(fitness_scores)
    if total <= 0:
        return random.choices(population, k=k)

    weighted_fitness = [f * (1 / max(total_nodes - i, 1)) for i, f in enumerate(fitness_scores)]
    weighted_total = sum(weighted_fitness)
    probs = [f / weighted_total for f in weighted_fitness]

    return random.choices(population, weights=probs, k=k)


def crossover(parent1, parent2):
    """
    Use order crossover to produce one offspring.
    """
    n = len(parent1)
    if n < 2:
        return parent1.copy()
    child = [None] * n
    i, j = sorted(random.sample(range(n), 2))
    child[i:j] = parent1[i:j]
    pos = j
    for gene in parent2[j:] + parent2[:j]:
        if gene not in child:
            child[pos] = gene
            pos = (pos + 1) % n
    return child


def mutation(individual, mutation_rate=0.02):
    """
    Swap a random pair with probability mutation_rate.
    """
    if len(individual) > 1 and random.random() < mutation_rate:
        i, j = random.sample(range(len(individual)), 2)
        individual[i], individual[j] = individual[j], individual[i]
    return individual

def recovery_order_determined_based_on_GSCC_by_GA(global_json_path, population_size=50, generations=100, crossover_rate=0.8,
                                    mutation_rate=0.02):
    """
    Optimize the recovery order using a genetic algorithm with a GSCC-based objective.
    :param global_json_path: Path to the global data JSON file
    :param population_size: Size of the population
    :param generations: Number of generations to run the algorithm
    :param crossover_rate: Probability of performing crossover
    :param mutation_rate: Probability of mutation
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

    failed_nodes = failure_data.get("all_failed_nodes", [])

    nodes = failed_nodes
    edges = network_data.get("edges", [])

    node_to_out_edges, node_to_in_edges = build_edge_maps(edges)

    population = initialize_population(nodes, population_size)

    best_ind, best_fit = None, -1
    fitness_history = []

    total_nodes = len(nodes)
    for gen in range(generations):
        scores = [fitness(ind, node_to_out_edges, node_to_in_edges, total_nodes) for ind in population]
        gen_best = max(scores)
        fitness_history.append(gen_best)
        if gen_best > best_fit:
            best_fit, best_ind = gen_best, population[scores.index(gen_best)]

        elite_cnt = max(1, int(0.05 * population_size))
        elite_idx = sorted(range(len(population)), key=lambda i: scores[i], reverse=True)[:elite_cnt]
        elites = [population[i] for i in elite_idx]

        needed = population_size - elite_cnt
        if needed <= 0:
            break

        pair_cnt = math.ceil(needed / 2)
        parents = selection(population, scores, total_nodes, k=pair_cnt * 2)
        offspring = []
        for i in range(0, len(parents), 2):
            p1, p2 = parents[i], parents[i + 1]
            if random.random() < crossover_rate:
                c1 = crossover(p1, p2)
                c2 = crossover(p2, p1)
            else:
                c1, c2 = p1[:], p2[:]
            offspring.extend([mutation(c1, mutation_rate), mutation(c2, mutation_rate)])
        offspring = offspring[:needed]

        population = elites + offspring

    plt.figure(figsize=(8, 5))
    plt.plot(range(1, len(fitness_history)+1), fitness_history, marker='o')
    plt.title('GA Recovery Strategy: Best Fitness per Generation')
    plt.xlabel('Generation')
    plt.ylabel('Max GSCC Size')
    plt.grid(True, linestyle='--', alpha=0.5)

    plt.show(block=False)
    plt.pause(2)
    plt.close()

    result = {
        'recovery_order': best_ind,
        'number_of_nodes': len(best_ind),
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get('all_failed_edges', []),
        'failure_input': failure_file,
        'fitness_history': fitness_history
    }
    output_json_path = 'recovery_order_determined_based_on_GSCC_by_GA.json'
    with open(output_json_path, 'w') as f:
        json.dump(result, f, indent=4)

    global_data["recovery_order_determined_based_on_GSCC_by_GA"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_GSCC_by_GA(global_json_path)
