"""Population-based repair sequencing with swap-neighborhood tabu search."""

from itertools import combinations
import json
from pathlib import Path
import random

from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration


TOOL_NAME = "recovery_order_determined_based_on_population_by_tabu_search"


def tabu_search(nodes, objective, *, evaluation_budget, seed, tenure=5, neighborhood_size=40):
    """Maximize the objective over repair permutations with a fixed evaluation budget."""
    if evaluation_budget < 1 or tenure < 1 or neighborhood_size < 1:
        raise ValueError("The evaluation budget, tabu tenure, and neighborhood size must be positive.")

    rng = random.Random(seed)
    order = list(nodes)
    rng.shuffle(order)
    best_order = order[:]
    history = [objective(order)]
    evaluations = 1
    pairs = list(combinations(range(len(order)), 2))
    tabu_until = {}
    iteration = 0

    while pairs and evaluations < evaluation_budget:
        iteration += 1
        best_neighbor = None
        best_neighbor_score = float("-inf")
        count = min(len(pairs), neighborhood_size, evaluation_budget - evaluations)
        for first, second in rng.sample(pairs, count):
            move = frozenset((order[first], order[second]))
            candidate = order[:]
            candidate[first], candidate[second] = candidate[second], candidate[first]
            score = objective(candidate)
            evaluations += 1
            if tabu_until.get(move, 0) >= iteration and score <= history[-1]:
                continue
            if score > best_neighbor_score:
                best_neighbor, best_neighbor_score, chosen_move = candidate, score, move

        if best_neighbor is None:
            tabu_until.clear()
            continue
        order = best_neighbor
        tabu_until[chosen_move] = iteration + tenure
        if best_neighbor_score > history[-1]:
            best_order = order[:]
        history.append(max(history[-1], best_neighbor_score))

    return best_order, history, evaluations


def recovery_order_determined_based_on_population_by_tabu_search(
    global_json_path, evaluation_budget=5000, seed=0,
):
    """Use the same network, failure input and cumulative population objective as the GA."""
    global_path = Path(global_json_path.strip())
    paths = json.loads(global_path.read_text(encoding="utf-8"))
    network = json.loads(Path(paths["interdependent_critical_infrastructures_networks"]).read_text(encoding="utf-8"))
    population = json.loads(Path(paths["population_data"]).read_text(encoding="utf-8"))
    failure_path = paths[MOTTER_LAI_FAILURE_KEY]
    failure = json.loads(Path(failure_path).read_text(encoding="utf-8"))
    failed_nodes = failure["all_failed_nodes"]
    failed_edges = failure.get("all_failed_edges", [])
    model = ServiceRestoration(network, failed_nodes, population, failed_edges)
    nodes = [node["Code"] for node in network["nodes"] if node["Code"] in model.failed_nodes]
    order, history, evaluations = tabu_search(
        nodes, lambda candidate: sum(model.population_curve(candidate)),
        evaluation_budget=evaluation_budget, seed=seed,
    )
    result = {
        "recovery_order": order,
        "number_of_nodes": len(order),
        "fitness_history": history,
        "initial_failed_nodes": failed_nodes,
        "initial_failed_edges": failed_edges,
        "failure_input": failure_path,
        "cumulative_population_restored": model.population_curve(order),
        "objective_evaluations": evaluations,
    }
    output = Path(f"{TOOL_NAME}.json")
    output.write_text(json.dumps(result, indent=4), encoding="utf-8")
    paths[TOOL_NAME] = str(output)
    global_path.write_text(json.dumps(paths, indent=4), encoding="utf-8")
    return f"The path to {output.name} has been saved in Global_Data.json."


if __name__ == "__main__":
    recovery_order_determined_based_on_population_by_tabu_search("Global_Data.json")
