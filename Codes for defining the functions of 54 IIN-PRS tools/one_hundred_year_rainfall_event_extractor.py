import json


def one_hundred_year_rainfall_event_extractor(global_json_path):
    """Register the existing design rainfall records for this return period."""
    output_path = "one_hundred_year_rainfall_event.json"

    with open(output_path, 'r', encoding='utf-8-sig') as event_file:
        event_data = json.load(event_file)
    if not isinstance(event_data, list) or not event_data:
        raise ValueError(f"Expected rainfall records in {output_path}.")

    try:
        with open(global_json_path, 'r', encoding='utf-8') as global_file:
            global_data = json.load(global_file)
    except FileNotFoundError:
        global_data = {}

    global_data["one_hundred_year_rainfall_event"] = output_path

    with open(global_json_path, 'w', encoding='utf-8') as global_file:
        json.dump(global_data, global_file, indent=4, ensure_ascii=False)

    print(f"Updated file index: {global_json_path}")
    return f"Loaded local rainfall input for one_hundred_year_rainfall_event: {output_path}."


if __name__ == "__main__":
    global_json_path = "Global_Data.json"
    one_hundred_year_rainfall_event_extractor(global_json_path)
