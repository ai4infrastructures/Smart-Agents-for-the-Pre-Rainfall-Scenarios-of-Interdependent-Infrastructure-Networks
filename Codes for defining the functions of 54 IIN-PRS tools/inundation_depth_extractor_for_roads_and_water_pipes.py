"""Standardize standing-water depth records without using the failure labels."""

import csv
from math import isfinite

from external_case_io import parameter, read_artifact, read_index, save_artifact


def read_depths(path, asset_column):
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    records = {}
    for i, row in enumerate(rows):
        identifier = row[asset_column].strip()
        if not identifier:
            raise ValueError(f"Missing asset identifier in {path}.")
        if asset_column == "OBJECTID":
            source_row = row.get("source_row_id", row.get("", i))
            identifier = f"{identifier}:{source_row}"
        depth = float(row["Waterlevel"])
        if identifier in records or not isfinite(depth) or depth < 0:
            raise ValueError(f"Duplicate identifier or invalid depth in {path}.")
        records[identifier] = depth
    if not records:
        raise ValueError(f"No standing-water depth records in {path}.")
    return records


def inundation_depth_extractor_for_roads_and_water_pipes(global_json_path):
    index, paths = read_index(global_json_path)
    records = {network: read_depths(index.parent / paths[key], asset)
               for network, key, asset in (
                   ("roads", "road_inundation_depths", "OBJECTID"),
                   ("water_pipes", "water_pipe_inundation_depths", "dc_id"),
               )}
    result = {"depth_unit": "ft", "depths": records,
              "record_counts": {network: len(depths) for network, depths in records.items()}}
    filename = save_artifact(index, paths, "inundation_depth_extractor_for_roads_and_water_pipes", result)
    return f"Saved standardized road and water pipe depths to {filename}."


def screen_network(argument, network, key):
    index, paths = read_index(argument)
    inventory = read_artifact(index, paths, "inundation_depth_extractor_for_roads_and_water_pipes")
    depths = inventory["depths"][network]
    threshold = parameter(index, paths, network + "_failure_depth_ft", 0.25)
    failed_ids = sorted(asset for asset, depth in depths.items() if depth > threshold)
    filename = save_artifact(index, paths, key, {"failed_ids": failed_ids, "threshold_ft": threshold})
    return f"Saved {len(failed_ids)} initially failed records to {filename}."
