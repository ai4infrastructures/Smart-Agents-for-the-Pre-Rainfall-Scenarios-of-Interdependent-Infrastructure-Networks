"""Extract repairable generators and lines from MATPOWER damage arrays."""

from external_case_io import read_artifact, read_index, save_artifact
from power_grid_recovery_plan_based_on_time_weighted_served_load import parse_case


def inventory(case):
    return [{"kind": kind, "equipment_id": index + 1, "initially_available": False}
            for kind, index in case[-1]]


def case_with_inventory(index, paths, case_path):
    case = parse_case(case_path)
    stored = read_artifact(index, paths, "damaged_generator_and_line_extractor")["damaged_equipment"]
    if stored != inventory(case):
        raise ValueError("The damage inventory does not match the supplied MATPOWER case.")
    return (*case[:-1], [(row["kind"], row["equipment_id"] - 1) for row in stored])


def damaged_generator_and_line_extractor(global_json_path):
    index, paths = read_index(global_json_path)
    case = parse_case(index.parent / paths["power_grid_case"])
    filename = save_artifact(index, paths, "damaged_generator_and_line_extractor",
                             {"damaged_equipment": inventory(case)})
    return f"Saved repairable generators and lines to {filename}."
