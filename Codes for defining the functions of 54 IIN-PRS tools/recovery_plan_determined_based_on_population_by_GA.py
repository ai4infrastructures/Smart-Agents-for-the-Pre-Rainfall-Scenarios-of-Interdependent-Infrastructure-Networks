import json
import random
from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration, daily_repair_inputs

def recovery_plan_determined_based_on_population_by_GA(global_json_path):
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

    population_size = 50
    generations = 100
    mutation_rate = 0.1

    def schedule(order):
        remaining = {node: repair_needs[node].copy() for node in order}
        repaired = set()
        day = 0
        while remaining:
            day += 1
            available = daily_resources.copy()
            repaired_today = []
            allocations = []
            for node, needs in list(remaining.items()):
                allocation = {}
                for resource, amount in needs.items():
                    used = min(amount, available[resource])
                    allocation[resource] = used
                    available[resource] -= used
                    needs[resource] -= used
                allocations.append({"node": node, "resources_used": allocation})
                if not any(needs.values()):
                    del remaining[node]
                    repaired_today.append(node)

            repaired.update(repaired_today)
            areas = restoration.restored_areas(repaired)
            yield {
                "day": day,
                "recovered_nodes": repaired_today,
                "restored_areas": sorted(areas),
                "cumulative_population_restored": restoration.population_of(areas),
                "resource_allocation": allocations,
            }

    def fitness(order):
        return sum(day["cumulative_population_restored"] for day in schedule(order))

    def mutate(order):
        if len(order) >= 2 and random.random() < mutation_rate:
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
        population = sorted(population, key=fitness, reverse=True)
        next_generation = population[:10]
        while len(next_generation) < population_size:
            parents = random.sample(population[:20], 2)
            child = crossover(parents[0], parents[1])
            child = mutate(child)
            next_generation.append(child)
        population = next_generation

    best_order = max(population, key=fitness)
    daily_recovery_order = list(schedule(best_order))

    output_json_path = 'recovery_plan_determined_based_on_population_by_GA.json'
    with open(output_json_path, 'w') as f:
        json.dump(daily_recovery_order, f, indent=4)

    global_data["recovery_plan_determined_based_on_population_by_GA"] = output_json_path
    with open(global_json_path, 'w') as f:
        json.dump(global_data, f, indent=4)

    return f"Registered {output_json_path} in Global_Data.json."

if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    recovery_plan_determined_based_on_population_by_GA(global_json_path)
