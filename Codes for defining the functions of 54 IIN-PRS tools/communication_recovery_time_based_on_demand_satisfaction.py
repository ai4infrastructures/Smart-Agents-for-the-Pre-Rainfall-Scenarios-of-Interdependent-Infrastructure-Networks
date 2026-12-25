from electricity_recovery_time_based_on_demand_satisfaction import recovery_goal


def communication_recovery_time_based_on_demand_satisfaction(global_json_path):
    return recovery_goal(global_json_path, "HighLevelCommunication", 0.90,
                         "communication_recovery_time_based_on_demand_satisfaction")
