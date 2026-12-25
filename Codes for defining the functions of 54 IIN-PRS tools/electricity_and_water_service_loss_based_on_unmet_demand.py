"""Summarize the service deficits from a completed service recovery simulation."""

import json
from math import fsum, isfinite
from pathlib import Path

from service_recovery_simulator_based_on_iReCoDeS import RESOURCES, TOOL_NAME as SIMULATION


TOOL_NAME = "electricity_and_water_service_loss_based_on_unmet_demand"


def electricity_and_water_service_loss_based_on_unmet_demand(global_json_path):
    index = Path(global_json_path.strip())
    paths = json.loads(index.read_text(encoding="utf-8-sig"))
    simulation = json.loads((index.parent / paths[SIMULATION]).read_text(encoding="utf-8"))
    summary = {}
    for resource in RESOURCES:
        series = simulation["series"][resource]
        demand, consumption = series["demand"], series["consumption"]
        if not demand or len(demand) != len(consumption):
            raise ValueError(f"Missing or misaligned time series for {resource}.")
        if any(not isfinite(required) or not isfinite(served) or required < 0 or served < 0
               or served > required + 1e-9 for required, served in zip(demand, consumption)):
            raise ValueError(f"Invalid demand or consumption for {resource}.")
        total_demand = fsum(demand)
        unmet = fsum(max(0, required - served) for required, served in zip(demand, consumption))
        summary[resource] = {
            "total_unmet_demand": unmet,
            "total_demand": total_demand,
            "unmet_demand_fraction": unmet / total_demand if total_demand else None,
        }

    filename = f"{TOOL_NAME}.json"
    (index.parent / filename).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    paths[TOOL_NAME] = filename
    index.write_text(json.dumps(paths, indent=2), encoding="utf-8")
    return f"Saved the cumulative unmet demand and fraction for each service to {filename}."
