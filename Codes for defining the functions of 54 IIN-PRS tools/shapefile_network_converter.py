import json
import geopandas as gpd

def shapefile_network_converter(json_input_path: str)-> str:
    json_input_path = json_input_path.strip().replace('"', '')

    with open(json_input_path, 'r') as file:
        data = json.load(file)

    infrastructure_information = data['infrastructures_information']
    with open(infrastructure_information, 'r') as file:
        data = json.load(file)

    network_files = data['network_shapefiles']
    all_network_data = {'nodes': [], 'edges': []}

    for network in network_files:
        points_file = network['points']
        lines_file = network['lines']


        points_gdf = gpd.read_file(points_file)
        lines_gdf = gpd.read_file(lines_file)

        points_gdf['coordinates'] = points_gdf.geometry.apply(lambda x: [x.x, x.y])

        points_gdf['node_properties'] = points_gdf.apply(
            lambda row: {'Code': row['Code'], 'Facility': row['Facility'],
                         'Service Area': row['SA'], 'Location': row['location'],'Demands': row['Demands'],
                         'Coordinates': [row.geometry.x, row.geometry.y],
                         'Infrastructure Type': row['IT']}, axis=1)

        lines_gdf['edge_properties'] = lines_gdf.apply(
            lambda row: {'Code': row['Code'], 'Start': row['Start_node'], 'End': row['End_node'],
                         'Infrastructure Type': row['IT'], 'Edge Kind': 'physical'}, axis=1)

        all_network_data['nodes'].extend(points_gdf['node_properties'].tolist())
        all_network_data['edges'].extend(lines_gdf['edge_properties'].tolist())

    output_json_path = 'infrastructures_networks.json'
    with open(output_json_path, 'w') as outfile:
        json.dump(all_network_data, outfile, indent=4)

    with open(json_input_path, 'r') as file:
        global_data = json.load(file)
    global_data['infrastructures_networks'] = output_json_path

    with open(json_input_path, 'w') as file:
        json.dump(global_data, file, indent=4)
        return f"Registered {output_json_path} in Global_Data.json."

if __name__ == "__main__":
    shapefile_network_converter('Global_Data.json')
