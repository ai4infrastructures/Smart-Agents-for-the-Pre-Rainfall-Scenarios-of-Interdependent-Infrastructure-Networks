"""Check the proposed restoration plan and independently calculated baseline."""

from math import isclose

from external_case_io import read_artifact, read_index, save_artifact
from power_grid_recovery_plan_based_on_time_weighted_served_load import parse_case, repair_limit, verify_plan


def power_grid_recovery_plan_verifier_based_on_DC_power_flow(global_json_path):
    index, paths = read_index(global_json_path)
    case_path = index.parent / paths["power_grid_case"]
    baseline = read_artifact(index, paths, "pre_repair_served_load_assessment_based_on_DC_power_flow")
    result = read_artifact(index, paths, "power_grid_recovery_plan_based_on_time_weighted_served_load")
    verify_plan(case_path, result, limit=repair_limit(index, paths))
    trajectory = [sum(period["served_by_bus_mw"].values()) for period in result["periods"]]
    if not isclose(trajectory[0], baseline["served_mw"], rel_tol=0, abs_tol=1e-6):
        raise ValueError("The schedule's initial served load differs from the pre-repair baseline.")
    base_mva = parse_case(case_path)[0]
    objective = sum(weight * load for weight, load in zip(result["stage_weights"], trajectory, strict=True))
    filename = save_artifact(index, paths, "power_grid_recovery_plan_verifier_based_on_DC_power_flow",
                             {"feasible": True, "served_loads_mw": trajectory,
                              "objective_pu_weighted": objective / base_mva})
    return f"Verified the repair schedule and saved its served loads and objective to {filename}."
