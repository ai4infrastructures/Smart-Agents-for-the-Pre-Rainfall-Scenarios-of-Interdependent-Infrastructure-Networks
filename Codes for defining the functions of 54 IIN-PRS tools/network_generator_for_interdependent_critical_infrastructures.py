import json
from service_restoration import build_service_dependencies

def network_generator_for_interdependent_critical_infrastructures(input_file):
    input_file = input_file.strip().replace('"', '')

    with open(input_file, 'r') as file:
        data = json.load(file)
    infrastructure_networks = data['infrastructures_networks']
    with open(infrastructure_networks, 'r') as file:
        json_data = json.load(file)

    nodes = json_data['nodes']
    edges = json_data['edges']

    edges.extend(build_service_dependencies(nodes))

    json_data['edges'] = edges
    with open('interdependent_critical_infrastructures_networks.json', 'w') as outfile:
        json.dump(json_data, outfile, indent=4)

    data['interdependent_critical_infrastructures_networks'] = 'interdependent_critical_infrastructures_networks.json'
    with open(input_file, 'w') as outfile:
        json.dump(data, outfile, indent=4)
    return "Registered interdependent_critical_infrastructures_networks.json in Global_Data.json."

if __name__ == "__main__":
    modified_network = network_generator_for_interdependent_critical_infrastructures('Global_Data.json')

