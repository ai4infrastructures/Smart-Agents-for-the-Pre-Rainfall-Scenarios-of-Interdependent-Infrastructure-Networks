import json
import random
from service_restoration import build_service_dependencies


def network_generator_for_resource_constrained_interdependent_critical_infrastructures(input_file, *, seed=0):
    input_file = input_file.strip().replace('"', '')
    rng = random.Random(seed)

    def find_nearest_service(nodes, target_location):
        """Return the first node whose service area covers the location."""
        for node in nodes:
            if node.get('Service Area'):
                if target_location in node['Service Area'].split(','):
                    return node['Code']
        return None

    def add_service_edges_and_demands(nodes, edges, total_resources, node_count):
        """Assign node and edge demands subject to the resource limits."""
        remaining_resource_1 = total_resources['resource_type_1']
        remaining_resource_2 = total_resources['resource_type_2']
        remaining_resource_3 = total_resources['resource_type_3']

        node_demand_type_1, node_demand_type_2, node_demand_type_3 = 0, 0, 0
        edge_demand_type_1, edge_demand_type_2, edge_demand_type_3 = 0, 0, 0

        for i, node in enumerate(nodes):
            target_location = node['Location']
            service_node_code = find_nearest_service(nodes, target_location)
            if service_node_code:
                edges.append({
                    "Code": f"{service_node_code}_{node['Code']}",
                    "Start": service_node_code,
                    "End": node['Code'],
                    "Infrastructure Type": "service_link"
                })

                if remaining_resource_1 > 0 and remaining_resource_2 > 0 and remaining_resource_3 > 0:
                    max_demand_per_node_1 = remaining_resource_1 // (node_count - i)
                    max_demand_per_node_2 = remaining_resource_2 // (node_count - i)
                    max_demand_per_node_3 = remaining_resource_3 // (node_count - i)

                    resource_demand_1 = rng.randint(1, max_demand_per_node_1)
                    resource_demand_2 = rng.randint(1, max_demand_per_node_2)
                    resource_demand_3 = rng.randint(1, max_demand_per_node_3)

                    node['resource_demand_type_1'] = resource_demand_1
                    node['resource_demand_type_2'] = resource_demand_2
                    node['resource_demand_type_3'] = resource_demand_3

                    node_demand_type_1 += resource_demand_1
                    node_demand_type_2 += resource_demand_2
                    node_demand_type_3 += resource_demand_3

                    remaining_resource_1 -= resource_demand_1
                    remaining_resource_2 -= resource_demand_2
                    remaining_resource_3 -= resource_demand_3

                else:
                    node['resource_demand_type_1'] = 0
                    node['resource_demand_type_2'] = 0
                    node['resource_demand_type_3'] = 0

        for edge in edges:
            edge_resource_type_1 = rng.randint(1, total_resources['resource_type_1'] // 200)
            edge_resource_type_2 = rng.randint(1, total_resources['resource_type_2'] // 200)
            edge_resource_type_3 = rng.randint(1, total_resources['resource_type_3'] // 200)

            edge['resource_allocation_type_1'] = edge_resource_type_1
            edge['resource_allocation_type_2'] = edge_resource_type_2
            edge['resource_allocation_type_3'] = edge_resource_type_3

            edge_demand_type_1 += edge_resource_type_1
            edge_demand_type_2 += edge_resource_type_2
            edge_demand_type_3 += edge_resource_type_3

        return {
            'node': {
                'resource_type_1': node_demand_type_1,
                'resource_type_2': node_demand_type_2,
                'resource_type_3': node_demand_type_3
            },
            'edge': {
                'resource_type_1': edge_demand_type_1,
                'resource_type_2': edge_demand_type_2,
                'resource_type_3': edge_demand_type_3
            }
        }

    with open(input_file, 'r') as file:
        data = json.load(file)
    infrastructure_networks = data['infrastructures_networks']
    with open(infrastructure_networks, 'r') as file:
        json_data = json.load(file)

    nodes = json_data['nodes']
    edges = json_data['edges']

    total_resources = {
        'resource_type_1': rng.randint(1500, 2000),
        'resource_type_2': rng.randint(1500, 2000),
        'resource_type_3': rng.randint(1500, 2000)
    }

    node_count = len(nodes)

    total_demands = add_service_edges_and_demands(nodes, edges, total_resources, node_count)

    json_data['edges'] = edges
    json_data['service_dependencies'] = build_service_dependencies(nodes)
    json_data['total_resources'] = total_resources
    json_data['resource_seed'] = seed
    json_data['total_demands'] = total_demands

    with open('resource_constrained_interdependent_critical_infrastructures_networks.json', 'w') as outfile:
        json.dump(json_data, outfile, indent=4)

    data['resource_constrained_interdependent_critical_infrastructures_networks'] = 'resource_constrained_interdependent_critical_infrastructures_networks.json'
    with open(input_file, 'w') as outfile:
        json.dump(data, outfile, indent=4)

    return json.dumps({"status": "success", "output_path": input_file})

if __name__ == "__main__":
    modified_network = network_generator_for_resource_constrained_interdependent_critical_infrastructures('Global_Data.json')

