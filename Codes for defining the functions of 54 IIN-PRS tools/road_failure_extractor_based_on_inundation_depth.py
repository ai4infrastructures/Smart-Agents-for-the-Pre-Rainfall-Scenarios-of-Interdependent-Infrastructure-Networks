from inundation_depth_extractor_for_roads_and_water_pipes import screen_network


def road_failure_extractor_based_on_inundation_depth(global_json_path):
    return screen_network(global_json_path, "roads", "road_failure_extractor_based_on_inundation_depth")
