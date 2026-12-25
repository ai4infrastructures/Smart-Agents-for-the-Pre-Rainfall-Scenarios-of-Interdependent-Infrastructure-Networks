import json
import random
import math
import matplotlib.pyplot as plt
from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration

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


def fitness(individual, restoration):
    return sum(restoration.population_curve(individual))


def selection(population, fitness_scores, k):
    """Select k individuals by roulette-wheel sampling with replacement."""
    total = sum(fitness_scores)
    if total <= 0:
        return random.choices(population, k=k)
    probs = [f / total for f in fitness_scores]
    return random.choices(population, weights=probs, k=k)

def order_crossover(parent1, parent2):
    """Use order crossover to preserve a valid permutation."""
    n = len(parent1)
    if n < 2:
        return parent1.copy()
    i, j = sorted(random.sample(range(n), 2))
    child = [None] * n
    child[i:j] = parent1[i:j]
    pos = j
    for gene in parent2[j:] + parent2[:j]:
        if gene not in child:
            child[pos] = gene
            pos = (pos + 1) % n
    return child


def mutation(individual):
    """
    Perform mutation by randomly swapping two nodes in the individual.
    :param individual: The individual to mutate
    :return: Mutated individual
    """
    if len(individual) < 2:
        return individual
    i, j = random.sample(range(len(individual)), 2)
    individual[i], individual[j] = individual[j], individual[i]
    return individual


def recovery_order_determined_based_on_population_by_GA(global_json_path, population_size=50, generations=100,crossover_rate=0.8,mutation_rate=0.1, *, plot=True):
    """
    Optimize the recovery order of failed nodes using a genetic algorithm.
    :param global_json_path: Path to the global data JSON file
    :param population_size: Size of the population
    :param generations: Number of generations to run the algorithm
    :return: Confirmation that the result path has been registered
    """
    global_json_path = global_json_path.strip().replace('\n', '')

    with open(global_json_path, 'r') as f:
        global_data = json.load(f)

    network_path = global_data["interdependent_critical_infrastructures_networks"]
    population_data_path = global_data["population_data"]
    failure_file = global_data[MOTTER_LAI_FAILURE_KEY]

    with open(network_path, 'r') as f:
        network_data = json.load(f)
    with open(population_data_path, 'r') as f:
        population_data = json.load(f)

    with open(failure_file, 'r') as f:
        failure_data = json.load(f)

    failed_nodes = failure_data["all_failed_nodes"]

    nodes = [node["Code"] for node in network_data["nodes"] if node["Code"] in failed_nodes]

    fitness_history = []

    restoration = ServiceRestoration(network_data, failed_nodes, population_data, failure_data.get("all_failed_edges", ()))

    population = initialize_population(nodes, population_size)
    fitness_scores = [fitness(ind, restoration) for ind in population]
    best_idx = max(range(len(population)), key=lambda i: fitness_scores[i])
    best_individual = population[best_idx]
    best_fitness = fitness_scores[best_idx]
    fitness_history.append(best_fitness)
    for gen in range(1,generations):
        elite_count = max(1, int(0.05 * population_size))
        elite_idx = sorted(
            range(len(population)),
            key=lambda i: fitness_scores[i],
            reverse=True
        )[:elite_count]
        elites = [population[i] for i in elite_idx]

        offspring_count = population_size - elite_count

        others = [mutation(ind[:]) for ind in elites[:offspring_count]]
        pair_count = math.ceil((offspring_count - len(others)) / 2)
        selected = selection(population, fitness_scores, k=pair_count * 2)

        for i in range(0, len(selected), 2):
            p1, p2 = selected[i], selected[i + 1]
            if random.random() < crossover_rate:
                c1 = order_crossover(p1, p2)
                c2 = order_crossover(p2, p1)
            else:
                c1, c2 = p1[:], p2[:]
            if random.random() < mutation_rate:
                c1 = mutation(c1)
            if random.random() < mutation_rate:
                c2 = mutation(c2)
            others.extend([c1, c2])

        others = others[:offspring_count]

        new_population = elites + others

        new_fitness = [
            fitness(ind, restoration)
            for ind in new_population
        ]
        gen_best = max(new_fitness)
        fitness_history.append(gen_best)

        idx = max(range(len(new_population)), key=lambda k: new_fitness[k])
        if new_fitness[idx] > best_fitness:
            best_fitness, best_individual = new_fitness[idx], new_population[idx]

        population, fitness_scores = new_population, new_fitness

    if plot:
        plt.figure(figsize=(8, 5))
        plt.plot(range(1, generations + 1), fitness_history, marker='o')
        plt.title('GA Recovery: Best Population-Service Fitness')
        plt.xlabel('Generation')
        plt.ylabel('Weighted Service‐Pop Fitness')
        plt.grid(True, linestyle='--', alpha=0.5)
        plt.show(block=False)
        plt.pause(2)
        plt.close()

    recovery_order = best_individual

    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'fitness_history': fitness_history,
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get("all_failed_edges", []),
        'failure_input': failure_file,
        'cumulative_population_restored': restoration.population_curve(recovery_order),
    }

    output_json_path = 'recovery_order_determined_based_on_population_by_GA.json'
    with open(output_json_path, 'w') as f:
        json.dump(result, f, indent=4)

    global_data["recovery_order_determined_based_on_population_by_GA"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_population_by_GA(global_json_path)
