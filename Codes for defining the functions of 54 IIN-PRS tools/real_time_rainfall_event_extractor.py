import json
import math
import os

import requests


LATITUDE = 35.1495
LONGITUDE = -90.0490
FORECAST_HOURS = 6


def _request_forecast(provider, url, params):
    try:
        response = requests.get(url, params=params, timeout=30)
    except requests.RequestException:
        raise RuntimeError(f"Unable to reach {provider}.") from None
    if not response.ok:
        raise RuntimeError(f"{provider} request failed (HTTP {response.status_code}).")
    return response.json()


def _weatherapi_forecast(api_key):
    if not api_key:
        raise RuntimeError("Set WEATHERAPI_API_KEY to request a live WeatherAPI forecast.")
    forecast = _request_forecast(
        "WeatherAPI",
        "https://api.weatherapi.com/v1/forecast.json",
        {"key": api_key, "q": f"{LATITUDE},{LONGITUDE}", "hours": 24},
    )
    days = forecast.get("forecast", {}).get("forecastday", [])
    hours = days[0].get("hour", []) if days else []
    if len(hours) < FORECAST_HOURS:
        raise ValueError("WeatherAPI did not return six hourly precipitation records.")
    return [
        {"Time": hour.get("time", ""), "Precipitation (mm)": hour.get("precip_mm", 0)}
        for hour in hours[:FORECAST_HOURS]
    ]


def _open_meteo_forecast():
    forecast = _request_forecast(
        "Open-Meteo",
        "https://api.open-meteo.com/v1/forecast",
        {
            "latitude": LATITUDE,
            "longitude": LONGITUDE,
            "hourly": "rain,showers",
            "precipitation_unit": "mm",
            "timezone": "America/Chicago",
            "forecast_days": 1,
        },
    )
    hourly = forecast.get("hourly", {})
    times = hourly.get("time", [])
    rain = hourly.get("rain", [])
    showers = hourly.get("showers", [])
    if min(len(times), len(rain), len(showers)) < FORECAST_HOURS:
        raise ValueError("Open-Meteo did not return six hourly precipitation records.")

    records = []
    for time, steady, convective in zip(times[:FORECAST_HOURS], rain, showers):
        if not isinstance(time, str) or not time or any(
            not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0
            for value in (steady, convective)
        ):
            raise ValueError("Open-Meteo returned an invalid hourly precipitation record.")
        records.append({"Time": time.replace("T", " "), "Precipitation (mm)": steady + convective})
    return records


def real_time_rainfall_event_extractor(global_json_path):
    """Use WEATHER_FORECAST_PROVIDER to select weatherapi, open-meteo, or local."""
    global_json_path = global_json_path.strip().strip('"')
    output_path = "real_time_rainfall_event.json"
    try:
        with open(global_json_path, 'r', encoding='utf-8') as file:
            global_data = json.load(file)
    except FileNotFoundError:
        global_data = {}

    api_key = os.getenv("WEATHERAPI_API_KEY")
    provider = os.getenv("WEATHER_FORECAST_PROVIDER", "weatherapi" if api_key else "local")
    provider = provider.strip().lower()
    if provider == "local":
        output_path = global_data.get("real_time_rainfall_event") or output_path
        with open(output_path, 'r', encoding='utf-8') as file:
            rainfall = json.load(file)
        if not isinstance(rainfall, list) or not rainfall:
            raise ValueError(f"Expected local rainfall records in {output_path}.")
        result = f"Loaded local rainfall input for real_time_rainfall_event: {output_path}."
    else:
        if provider == "weatherapi":
            rainfall = _weatherapi_forecast(api_key)
            source = "WeatherAPI"
        elif provider == "open-meteo":
            rainfall = _open_meteo_forecast()
            source = "Open-Meteo"
        else:
            raise ValueError("WEATHER_FORECAST_PROVIDER must be weatherapi, open-meteo, or local.")
        with open(output_path, 'w', encoding='utf-8') as file:
            json.dump(rainfall, file, indent=4, ensure_ascii=False)
        print(f"Saved rainfall data to {output_path}")
        result = f"Saved {source} rainfall to {output_path}."

    global_data["real_time_rainfall_event"] = output_path
    with open(global_json_path, 'w', encoding='utf-8') as file:
        json.dump(global_data, file, indent=4)
    return result


if __name__ == "__main__":
    real_time_rainfall_event_extractor("Global_Data.json")
