import json
import numpy as np
import matplotlib.pyplot as plt


from service_restoration import MOTTER_LAI_FAILURE_KEY, ServiceRestoration, recovery_assessment_failures


def calculate_recovery_area(steps, populations):
    """Integrate the population recovery curve using the trapezoidal rule."""
    area = np.trapezoid(populations, steps)
    return area


def during_recovery_assessment_of_SA_derived_population_based_recovery_order(global_json_path):
    """Evaluate the supplied recovery order using the area under the population recovery curve."""
    with open(global_json_path, 'r') as file:
        file_paths = json.load(file)
        recovery_strategy_path = file_paths.get('recovery_order_determined_based_on_population_by_SA')
        network_file = file_paths.get('interdependent_critical_infrastructures_networks')
        population_file = file_paths.get('population_data')

    if not recovery_strategy_path:
        print("No recovery strategy file found in Global_Data.json.")
        return

    with open(recovery_strategy_path, 'r') as file:
        recovery_result = json.load(file)
    recovery_order = recovery_result.get('recovery_order', [])

    with open(network_file, 'r') as file:
        network_data = json.load(file)

    with open(population_file, 'r') as file:
        population_data = json.load(file)

    failed_nodes, failed_edges = recovery_assessment_failures(file_paths, recovery_result, MOTTER_LAI_FAILURE_KEY)
    restoration = ServiceRestoration(network_data, failed_nodes, population_data, failed_edges)
    cumulative_population = restoration.population_curve(recovery_order)

    steps = list(range(1, len(recovery_order) + 1))
    recovery_area = calculate_recovery_area(steps, cumulative_population)

    plt.figure(figsize=(8, 5))
    plt.plot(steps, cumulative_population, marker='o', linestyle='-')
    plt.fill_between(steps, cumulative_population, alpha=0.3)
    plt.xlabel('Recovery Step', fontsize=12)
    plt.ylabel('Cumulative Population Restored', fontsize=12)
    plt.title(f'Network Recovery Population Curve\nArea = {recovery_area:.2f}', fontsize=14)
    plt.grid(True, linestyle='--', linewidth=0.5)
    plt.tight_layout()
    plt.show(block=False)
    plt.pause(2)
    plt.close()

    result = {
        'recovery_order': recovery_order,
        'number_of_nodes': len(recovery_order),
        'cumulative_population_restored': cumulative_population,
        'overall_network_recovery_evaluation': recovery_area
    }

    output_json_path = 'during_recovery_assessment_of_SA_derived_population_based_recovery_order.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(result, outfile, indent=4)

    file_paths['during_recovery_assessment_of_SA_derived_population_based_recovery_order'] = output_json_path
    with open(global_json_path, 'w') as file:
        json.dump(file_paths, file, indent=4)

    print("Global_Data.json updated with recovery strategy result path.")

    return recovery_area


if __name__ == "__main__":
    global_json_path = 'Global_Data.json'
    during_recovery_assessment_of_SA_derived_population_based_recovery_order(global_json_path)
