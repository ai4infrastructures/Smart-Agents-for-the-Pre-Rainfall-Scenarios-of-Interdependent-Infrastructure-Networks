import json
import random
import math
import matplotlib.pyplot as plt
from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration

def initial_solution(nodes):
    solution = nodes[:]
    random.shuffle(solution)
    return solution


def generate_neighbor(solution):
    neighbor = solution[:]
    if len(neighbor) < 2:
        return neighbor
    i, j = random.sample(range(len(neighbor)), 2)
    neighbor[i], neighbor[j] = neighbor[j], neighbor[i]
    return neighbor


def fitness(individual, restoration):
    curve = restoration.population_curve(individual)
    return sum(population * weight for population, weight in zip(curve, range(len(curve), 0, -1)))


def acceptance_probability(current_fitness, neighbor_fitness, temperature):
    if neighbor_fitness > current_fitness:
        return 1.0
    else:
        return math.exp((neighbor_fitness - current_fitness) / temperature)


def recovery_order_determined_based_on_population_by_SA(global_json_path, initial_temp=1000,
                                          cooling_rate=0.995,
                                          temperature_min=1e-3, max_iterations=100000, *,
                                          unweighted_objective=False, plot=True):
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

    restoration = ServiceRestoration(network_data, failed_nodes, population_data, failure_data.get("all_failed_edges", ()))
    current_solution = initial_solution(failed_nodes)
    def objective(order):
        if unweighted_objective:
            return sum(restoration.population_curve(order))
        return fitness(order, restoration)

    current_fitness = objective(current_solution)

    best_solution = current_solution[:]
    best_fitness = current_fitness

    fitness_history = [current_fitness]
    temperature_history = [initial_temp]
    iteration_history = [0]

    temperature = initial_temp
    iteration = 0

    while temperature > temperature_min and iteration < max_iterations:
        neighbor_solution = generate_neighbor(current_solution)
        neighbor_fitness = objective(neighbor_solution)
        ap = acceptance_probability(current_fitness, neighbor_fitness, temperature)

        if random.random() < ap:
            current_solution = neighbor_solution
            current_fitness = neighbor_fitness
            if current_fitness > best_fitness:
                best_solution = current_solution[:]
                best_fitness = current_fitness

        temperature *= cooling_rate
        iteration += 1

        fitness_history.append(best_fitness)
        temperature_history.append(temperature)
        iteration_history.append(iteration)

    if plot:
        plt.figure()
        plt.plot(iteration_history, temperature_history)
        plt.xlabel("Iteration")
        plt.ylabel("Temperature")
        plt.title("Simulated Annealing: Temperature Decay Curve")
        plt.tight_layout()
        plt.show(block=False)
        plt.pause(2)
        plt.close()

    recovery_order = best_solution
    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'initial_failed_nodes': failed_nodes,
        'initial_failed_edges': failure_data.get("all_failed_edges", []),
        'failure_input': failure_file,
        'cumulative_population_restored': restoration.population_curve(recovery_order),
    }
    output_json_path = 'recovery_order_determined_based_on_population_by_SA.json'
    with open(output_json_path, 'w') as f:
        json.dump(result, f, indent=4)
    global_data["recovery_order_determined_based_on_population_by_SA"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_order_determined_based_on_population_by_SA(global_json_path)
