"""Solve the maximum served load before any repairs."""

from external_case_io import read_index, save_artifact
from damaged_generator_and_line_extractor import case_with_inventory
from power_grid_recovery_plan_based_on_time_weighted_served_load import dispatch_plan


def pre_repair_served_load_assessment_based_on_DC_power_flow(global_json_path):
    index, paths = read_index(global_json_path)
    case = case_with_inventory(index, paths, index.parent / paths["power_grid_case"])
    _, loads, generation, flows, angles = dispatch_plan(case, (set(case[-1]),), (1,))
    result = {"served_mw": float(loads[0].sum()), "generation_mw": generation[0].tolist(),
              "branch_flow_mw": flows[0].tolist(),
              "served_by_bus_mw": {int(bus[0]): float(mw)
                                   for bus, mw in zip(case[1], loads[0], strict=True)},
              "bus_angle_rad": {int(bus[0]): float(angle)
                                for bus, angle in zip(case[1], angles[0], strict=True)}}
    filename = save_artifact(index, paths, "pre_repair_served_load_assessment_based_on_DC_power_flow", result)
    return f"Saved the pre-repair dispatch to {filename}."
