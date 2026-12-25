from during_recovery_assessment_of_GA_derived_population_based_recovery_order import assess_population_recovery_order
from recovery_order_determined_based_on_population_by_tabu_search import TOOL_NAME as STRATEGY_KEY


def during_recovery_assessment_of_tabu_derived_population_based_recovery_order(global_json_path):
    """Evaluate the recovery order from tabu search using the service restoration model."""
    return assess_population_recovery_order(
        global_json_path, strategy_key=STRATEGY_KEY,
        assessment_key="during_recovery_assessment_of_tabu_derived_population_based_recovery_order", plot=False,
    )
