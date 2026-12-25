"""Run an iRe-CoDeS recovery simulation from the supplied system configuration."""

from contextlib import redirect_stdout
from importlib.metadata import version
from io import StringIO
import json
from pathlib import Path


TOOL_NAME = "service_recovery_simulator_based_on_iReCoDeS"
RESOURCES = ("ElectricPower", "PotableWater")
SERIES_RESOURCES = (*RESOURCES, "HighLevelCommunication")


def service_recovery_simulator_based_on_iReCoDeS(global_json_path):
    from pyrecodes import main
    from pyrecodes.resilience_calculator.recodes_calculator import ReCoDeSCalculator

    index = Path(global_json_path.strip())
    paths = json.loads(index.read_text(encoding="utf-8-sig"))
    main_file = (index.parent / paths["recovery_model_main"]).resolve()
    with redirect_stdout(StringIO()):
        system = main.run(main_file.parent.as_posix(), main_file.name)
    calculator = next(calc for calc in system.resilience_calculators
                      if isinstance(calc, ReCoDeSCalculator) and calc.scope == "All")
    totals = calculator.calculate_resilience()
    result = {resource: float(totals[resource]) for resource in RESOURCES}
    result["pyrecodes_version"] = version("pyrecodes")
    result["series"] = {
        resource: {key: [float(amount) for amount in source[resource]] for key, source in (
            ("supply", calculator.system_supply), ("demand", calculator.system_demand),
            ("consumption", calculator.system_consumption))}
        for resource in SERIES_RESOURCES
    }
    filename = f"{TOOL_NAME}.json"
    (index.parent / filename).write_text(json.dumps(result, indent=2), encoding="utf-8")
    paths[TOOL_NAME] = filename
    index.write_text(json.dumps(paths, indent=2), encoding="utf-8")
    return "Saved the electricity and potable water supply, demand, consumption and unmet-demand totals."
