"""Summarize initial flood failures for roads and water pipes."""

from external_case_io import read_artifact, read_index, save_artifact


def initial_flood_failure_assessment_for_roads_and_water_pipes(global_json_path):
    index, paths = read_index(global_json_path)
    counts = read_artifact(index, paths, "inundation_depth_extractor_for_roads_and_water_pipes")["record_counts"]
    roads = read_artifact(index, paths, "road_failure_extractor_based_on_inundation_depth")["failed_ids"]
    pipes = read_artifact(index, paths, "water_pipe_failure_extractor_based_on_inundation_depth")["failed_ids"]
    result = {"road_ids": roads, "water_pipe_ids": pipes, "road_count": len(roads),
              "water_pipe_count": len(pipes), "total_road_records": counts["roads"],
              "total_water_pipe_records": counts["water_pipes"],
              "road_failure_fraction": len(roads) / counts["roads"],
              "water_pipe_failure_fraction": len(pipes) / counts["water_pipes"]}
    filename = save_artifact(index, paths, "initial_flood_failure_assessment_for_roads_and_water_pipes", result)
    return f"Initial failures: {len(roads)} road records and {len(pipes)} water pipe records. Output: {filename}."
