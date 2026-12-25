import os
from math import isfinite
from pathlib import Path
import pandas as pd
import json


def extract_flood_impacts(depth_tif, infrastructure_directory="."):
    """Screen facilities for functional interruption and all physical assets for surface exposure."""
    import geopandas as gpd
    import numpy as np
    import rasterio
    from rasterio.errors import WindowError
    from rasterio.features import geometry_mask, geometry_window

    # FEMA Hazus 6.0 Inventory Technical Manual, Tables 10-5, 10-11, and 10-13.
    # The station mapping follows the facility classes in the Shelby case inventory.
    functional_depths_m = {
        "Gate Station": 0.3048,
        "Regulator Station": 0.3048,
        "Power Plant": 1.2192,
        "12kv Substation": 1.2192,
        "23kv Substation": 1.2192,
        "Water Plant": 1.2192,
        "Pumping Station": 1.2192,
        "Regional Pumping Station": 1.2192,
        "Intersection Node": None,
        "Water Demand Junction": None,
    }
    # Shelby W16-W49 correspond to water demand junctions in Lin and El-Tawil (2020), Fig. 3.
    shelby_water_junctions = {f"W{number}" for number in range(16, 50)}
    # The RAS Mapper inundation boundary is the zero-depth contour.
    exposure_threshold_m = 0.0
    infrastructure_directory = Path(infrastructure_directory)
    node_screening = []
    line_screening = []

    with rasterio.open(depth_tif) as raster:
        # The Shelby depth exports use Web Mercator, including rasters without a CRS tag.
        raster_crs = raster.crs or "EPSG:3857"

        def read_layer(filename):
            return gpd.read_file(infrastructure_directory / filename).to_crs(raster_crs)

        def point_depth(geometry):
            if geometry is None or geometry.is_empty:
                return None
            row, col = raster.index(geometry.x, geometry.y)
            if not (0 <= row < raster.height and 0 <= col < raster.width):
                return None
            value = next(raster.sample([(geometry.x, geometry.y)], masked=True))[0]
            if np.ma.is_masked(value) or not np.isfinite(value) or value < 0:
                return None
            return float(value)

        def line_depth(geometry):
            if geometry is None or geometry.is_empty:
                return None, 0, 0
            try:
                window = geometry_window(raster, [geometry], pad_x=0.5, pad_y=0.5)
            except WindowError:
                return None, 0, 0
            depths = raster.read(1, window=window, masked=True)
            touched = geometry_mask(
                [geometry],
                out_shape=depths.shape,
                transform=raster.window_transform(window),
                all_touched=True,
                invert=True,
            )
            values = depths[touched].compressed()
            valid = values[np.isfinite(values) & (values >= 0)]
            maximum = float(valid.max()) if valid.size else None
            return maximum, int(valid.size), int(touched.sum())

        for system in ("gas", "power", "water"):
            nodes = read_layer(f"{system}_nodes.shp")
            for code, facility, geometry in zip(nodes["Code"], nodes["Facility"], nodes.geometry):
                depth = point_depth(geometry)
                screening_facility = facility
                if system == "water" and facility == "Regional Pumping Station" and code in shelby_water_junctions:
                    screening_facility = "Water Demand Junction"
                threshold = functional_depths_m.get(screening_facility)
                direct_failure = depth > threshold if depth is not None and threshold is not None else None
                node_screening.append({
                    "code": code,
                    "system": system,
                    "facility": facility,
                    "screening_facility": screening_facility,
                    "max_depth_m": depth,
                    "surface_exposed": depth > exposure_threshold_m if depth is not None else None,
                    "functional_depth_threshold_m": threshold,
                    "direct_failure": direct_failure,
                })

            lines = read_layer(f"{system}_pipeline.shp")
            for code, start, end, geometry in zip(
                lines["Code"], lines["Start_node"], lines["End_node"], lines.geometry
            ):
                depth, valid_cells, touched_cells = line_depth(geometry)
                line_screening.append({
                    "code": code,
                    "system": system,
                    "start": start,
                    "end": end,
                    "max_depth_m": depth,
                    "surface_exposed": depth > exposure_threshold_m if depth is not None else None,
                    "valid_depth_cells": valid_cells,
                    "touched_raster_cells": touched_cells,
                    "functional_depth_threshold_m": None,
                    "direct_failure": None,
                })

    failed_nodes = [node["code"] for node in node_screening if node["direct_failure"]]
    return {
        "all_failed_nodes": failed_nodes,
        "number_of_failed_nodes": len(failed_nodes),
        "surface_exposure_threshold_m": exposure_threshold_m,
        "node_flood_screening": node_screening,
        "line_flood_screening": line_screening,
    }


def save_flood_screening(global_json_path, depth_tif, rainfall_key, source):
    output_data = extract_flood_impacts(depth_tif)
    try:
        raster_path = Path(os.path.relpath(depth_tif))
    except ValueError:
        # For a project on another drive, use the HEC-RAS project folder as the base.
        raster_path = Path(depth_tif).relative_to(Path(depth_tif).parent.parent)
    output_data["water_depth_source"] = {
        "rainfall_scenario": rainfall_key,
        "type": source,
        "path": raster_path.as_posix(),
    }
    output_path = "failure_node_after_HECRAS_simulations.json"
    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(output_data, file, indent=4)

    with open(global_json_path, "r", encoding="utf-8") as file:
        global_data = json.load(file)
    global_data["failure_node_after_HECRAS_simulations"] = output_path
    with open(global_json_path, "w", encoding="utf-8") as file:
        json.dump(global_data, file, indent=4)

    message = f"Saved {rainfall_key} flood screening from {source} water depths to {output_path}."
    print(message)
    return {
        "message": message,
        "all_failed_nodes": output_data["all_failed_nodes"],
        "number_of_failed_nodes": output_data["number_of_failed_nodes"],
    }


def screen_after_simulation(global_json_path, depth_tif, previous_timestamp, rainfall_key):
    if not depth_tif.is_file() or depth_tif.stat().st_mtime_ns == previous_timestamp:
        raise RuntimeError(f"HEC-RAS did not update the maximum-depth raster for {rainfall_key}: {depth_tif}")
    return save_flood_screening(global_json_path, depth_tif, rainfall_key, "simulation")


def failure_node_extractor_for_HECRAS_simulations(global_json_path):
    import win32com.client

    global_json_path = global_json_path.strip().strip('"')
    project = Path(os.getenv("KGP_HECRAS_PROJECT", "shelby/shelby.prj"))
    if not project.is_file():
        raise FileNotFoundError(f"HEC-RAS project not found: {project}")
    with open(global_json_path, 'r', encoding='utf-8') as f:
        file_paths = json.load(f)
    rainfall_json_path = file_paths['one_hundred_year_rainfall_event']

    rainfall = pd.read_json(rainfall_json_path)
    if rainfall.empty:
        raise ValueError("Rainfall input must contain at least one hourly interval.")

    hour = pd.Timedelta(hours=1)
    interval_starts = pd.to_datetime(rainfall["Time"])
    interval_ends = (
        pd.to_datetime(rainfall["End Time"])
        if "End Time" in rainfall
        else interval_starts + hour
    )
    if not (interval_ends - interval_starts).eq(hour).all() or not (
        interval_starts.iloc[1:].reset_index(drop=True)
        .eq(interval_ends.iloc[:-1].reset_index(drop=True)).all()
    ):
        raise ValueError("Rainfall input must contain consecutive one-hour intervals.")

    depths = pd.to_numeric(rainfall["Precipitation (mm)"])
    if any(not isfinite(depth) or depth < 0 for depth in depths):
        raise ValueError("Hourly precipitation must be finite and nonnegative.")

    simStartTime = interval_starts.iloc[0].strftime("%d%b%Y,%H%M").upper()
    simEndTime = interval_ends.iloc[-1].strftime("%d%b%Y,%H%M").upper()

    def ChangeSimTime():
        with open(project.with_suffix(".p01"), 'r') as ufile:
            lines = ufile.readlines()

        for i, line in enumerate(lines):
            if 'Simulation Date' in line:
                lines[i] = 'Simulation Date=' + simStartTime + ',' + simEndTime + '\n'

        with open(project.with_suffix(".p01"), 'w') as ufile:
            ufile.writelines(lines)

    def ChangeBC():
        n = 0
        with open(project.with_suffix(".u01")) as ufile:
            lines = ufile.readlines()
            for line in lines:
                n+=1
                if 'Precipitation Hydrograph=' in line:
                    upBCStartIndex = n+1
            del lines[upBCStartIndex-2:]

        f = open(project.with_suffix(".u01"),'w')
        for line in lines[0:upBCStartIndex-1]:
            f.write(line)

        # HEC-RAS stores each incremental depth at the end of its interval.
        # The first hydrograph entry is at simulation start.
        flowts = [0.0, *depths]
        l_n = len(flowts)
        flow = [flowts[i:i+10] for i in range(0, len(flowts), 10)]
        f.write(f'Precipitation Hydrograph= {l_n} ' )
        f.write('\n')
        for k in flow:
            l_ce = 8
            s_space = ' '
            for j in k:
                j = round(j, 3)
                l_t = l_ce - len(str(j))
                s_l = s_space * l_t
                f.write(s_l)
                f.write(str(j))
            f.write('\n')
        f.write('''DSS Path=
Use DSS=False
Use Fixed Start Time=False
Fixed Start Date/Time=''' + simStartTime + '''
Is Critical Boundary=False
Critical Boundary Flow=
Met Point Raster Parameters=,,,,
Precipitation Mode=Disable
Wind Mode=No Wind Forces
Air Density Mode=
Wave Mode=No Wave Forcing
Met BC=Precipitation|Expanded View=0
Met BC=Precipitation|Point Interpolation=Nearest
Met BC=Precipitation|Gridded Source=DSS
Met BC=Precipitation|Gridded Interpolation=
Met BC=Evapotranspiration|Expanded View=0
Met BC=Evapotranspiration|Point Interpolation=Nearest
Met BC=Evapotranspiration|Gridded Source=DSS
Met BC=Evapotranspiration|Gridded Interpolation=
Met BC=Wind Speed|Expanded View=0
Met BC=Wind Speed|Point Interpolation=Nearest
Met BC=Wind Speed|Gridded Source=DSS
Met BC=Wind Speed|Gridded Interpolation=
Met BC=Wind Direction|Expanded View=0
Met BC=Wind Direction|Point Interpolation=Nearest
Met BC=Wind Direction|Gridded Source=DSS
Met BC=Wind Direction|Gridded Interpolation=
Met BC=Wind Velocity X|Expanded View=0
Met BC=Wind Velocity X|Point Interpolation=Nearest
Met BC=Wind Velocity X|Gridded Source=DSS
Met BC=Wind Velocity X|Gridded Interpolation=
Met BC=Wind Velocity Y|Expanded View=0
Met BC=Wind Velocity Y|Point Interpolation=Nearest
Met BC=Wind Velocity Y|Gridded Source=DSS
Met BC=Wind Velocity Y|Gridded Interpolation=
Met BC=Wave Forcing X|Expanded View=0
Met BC=Wave Forcing X|Point Interpolation=Nearest
Met BC=Wave Forcing X|Gridded Source=DSS
Met BC=Wave Forcing X|Gridded Interpolation=
Met BC=Wave Forcing Y|Expanded View=0
Met BC=Wave Forcing Y|Point Interpolation=Nearest
Met BC=Wave Forcing Y|Gridded Source=DSS
Met BC=Wave Forcing Y|Gridded Interpolation=
Met BC=Air Density|Mode=Constant
Met BC=Air Density|Expanded View=0
Met BC=Air Density|Constant Value=1.225
Met BC=Air Density|Constant Units=kg/m3
Met BC=Air Density|Point Interpolation=Nearest
Met BC=Air Density|Gridded Source=DSS
Met BC=Air Density|Gridded Interpolation=
Met BC=Air Temperature|Expanded View=0
Met BC=Air Temperature|Point Interpolation=Nearest
Met BC=Air Temperature|Gridded Source=DSS
Met BC=Air Temperature|Gridded Interpolation=
Met BC=Humidity|Expanded View=0
Met BC=Humidity|Point Interpolation=Nearest
Met BC=Humidity|Gridded Source=DSS
Met BC=Humidity|Gridded Interpolation=
Met BC=Air Pressure|Mode=Constant
Met BC=Air Pressure|Expanded View=0
Met BC=Air Pressure|Constant Value=1013.2
Met BC=Air Pressure|Constant Units=mb
Met BC=Air Pressure|Point Interpolation=Inv Distance
Met BC=Air Pressure|Gridded Source=DSS
Met BC=Air Pressure|Gridded Interpolation=
Non-Newtonian Method= 0 , 
Non-Newtonian Constant Vol Conc=0
Non-Newtonian Yield Method= 0 , 
Non-Newtonian Yield Coef=0, 0
User Yeild=   0
Non-Newtonian Sed Visc= 0 , 
Non-Newtonian Obrian B=0
User Viscosity=0
User Viscosity Ratio=0
Herschel-Bulkley Coef=0, 0
Clastic Method= 0 , 
Coulomb Phi=0
Voellmy X=0
Non-Newtonian Hindered FV= 0 
Non-Newtonian FV K=0
Non-Newtonian ds=0
Non-Newtonian Max Cv=0
Non-Newtonian Bulking Method= 0 , 
Non-Newtonian High C Transport= 0 , 
Lava Activation= 0 
Temperature=1300,15,,15,14,980
Heat Ballance=1,1200,0.5,1,70,0.95
Viscosity=1000,,,
Yield Strength=,,,
Consistency Factor=,,,
Profile Coefficient=4,1.3,
Lava Param=,2500,
''')

    try:
        hec = win32com.client.Dispatch("RAS66.HECRASController")
    except Exception as exc:
        raise RuntimeError("The HEC-RAS 6.6 COM controller is unavailable.") from exc

    depth_tif = project.parent / "Plan 01" / "Depth (Max).Terrain.output_USGS10m.tif"
    previous_timestamp = depth_tif.stat().st_mtime_ns if depth_tif.exists() else None

    filepath = str(project.resolve())
    ChangeBC()
    ChangeSimTime()
    hec.Project_Open(filepath)

    hec.Compute_CurrentPlan(None, None, True)

    hec.Project_Save()
    hec.Project_Close()
    hec.QuitRas()

    return screen_after_simulation(global_json_path, depth_tif, previous_timestamp, "one_hundred_year_rainfall_event")


if __name__ == "__main__":
    global_json_path = "Global_Data.json"
    failure_node_extractor_for_HECRAS_simulations(global_json_path)
