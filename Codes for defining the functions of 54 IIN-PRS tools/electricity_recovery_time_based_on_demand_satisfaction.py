"""Find the first time at which demand satisfaction remains above a target."""

from math import isfinite

from external_case_io import parameter, read_artifact, read_index, save_artifact
from service_recovery_simulator_based_on_iReCoDeS import TOOL_NAME as SIMULATION


def recovery_goal(argument, resource, threshold, key):
    index, paths = read_index(argument)
    threshold = parameter(index, paths, resource + "_recovery_threshold", threshold, maximum=1)
    series = read_artifact(index, paths, SIMULATION)["series"][resource]
    demand, consumption = series["demand"], series["consumption"]
    if not demand or len(demand) != len(consumption):
        raise ValueError(f"Missing or misaligned time series for {resource}.")
    last_miss = -1
    for time, (required, served) in enumerate(zip(demand, consumption, strict=True)):
        if not isfinite(required) or not isfinite(served) or required < 0 or served < 0 or served > required + 1e-9:
            raise ValueError(f"Invalid demand or consumption for {resource} at time step {time}.")
        if required > 0 and served / required <= threshold:
            last_miss = time
    sustained_step = last_miss + 1
    first = sustained_step if sustained_step < len(demand) else None
    result = {"resource": resource, "threshold": threshold, "first_sustained_time_step": first}
    filename = save_artifact(index, paths, key, result)
    return f"Saved the sustained {resource} recovery time to {filename}."


def electricity_recovery_time_based_on_demand_satisfaction(global_json_path):
    return recovery_goal(global_json_path, "ElectricPower", 0.95, "electricity_recovery_time_based_on_demand_satisfaction")
