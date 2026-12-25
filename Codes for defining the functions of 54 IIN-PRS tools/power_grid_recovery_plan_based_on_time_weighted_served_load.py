"""Schedule generator and line repairs under a two-period DC power flow model."""

from itertools import combinations
from math import isclose, radians
import re

import numpy as np
from scipy.optimize import linprog

from external_case_io import parameter, read_index, save_artifact


TOOL_NAME = "power_grid_recovery_plan_based_on_time_weighted_served_load"
SOURCE_REVISION = "90e899c0fc1d01e84e1cad7abe1f31c5e0e7ea17"


def parse_case(path):
    """Read the MATPOWER arrays used in this no-storage benchmark."""
    content = re.sub(r"%[^\n]*", "", path.read_text(encoding="utf-8"))
    base_match = re.search(r"mpc\.baseMVA\s*=\s*([.\d]+)", content)
    arrays = {
        name: [list(map(float, line.split())) for line in body.split(";") if line.strip()]
        for name, body in re.findall(r"mpc\.(\w+)\s*=\s*\[([\s\S]*?)\]", content)
    }
    if (not base_match or "storage" in arrays
            or any(damaged or not status for damaged, status in arrays["bus_damage"])):
        raise ValueError("Expected the no-storage, undamaged-bus MATPOWER network.")
    buses = arrays["bus"]
    generators = arrays["gen"]
    branches = arrays["branch"]
    if any(bus[4] for bus in buses) or any(not row[7] for row in generators) or any(not row[10] for row in branches):
        raise ValueError("This model requires zero shunt conductance and initially active equipment.")
    damaged = [
        (kind, i) for kind in ("gen", "branch")
        for i, (flag,) in enumerate(arrays[f"{kind}_damage"]) if flag
    ]
    if len(arrays["gen_damage"]) != len(generators) or len(arrays["branch_damage"]) != len(branches):
        raise ValueError("Equipment and damage arrays must have matching lengths.")
    return float(base_match[1]), buses, generators, branches, damaged


def dispatch_plan(case, stages, weights):
    base, buses, generators, branches, _ = case
    bus_index = {int(row[0]): i for i, row in enumerate(buses)}
    n_bus, n_gen, n_branch = len(buses), len(generators), len(branches)
    n_period = len(stages)
    indices = np.arange(n_period * (2 * n_bus + n_gen + n_branch)).reshape(n_period, -1)
    angles, served, generation, flows = np.split(indices, (n_bus, 2 * n_bus, 2 * n_bus + n_gen), axis=1)
    size = indices.size
    cost = np.zeros(size)
    equal, unequal, maxima, bounds = [], [], [], []
    for period, offline in enumerate(stages):
        cost[served[period]] = -weights[period] / base
        bounds.extend((0, 0) if bus[1] == 3 else (None, None) for bus in buses)
        bounds.extend((0, bus[2]) for bus in buses)
        bounds.extend((row[9], row[8]) if ("gen", i) not in offline else (0, 0)
                      for i, row in enumerate(generators))
        balance = np.zeros((n_bus, size))
        balance[np.arange(n_bus), served[period]] = -1
        for i, row in enumerate(generators):
            balance[bus_index[row[0]], generation[period, i]] = 1
        for i, branch in enumerate(branches):
            if ("branch", i) in offline:
                bounds.append((0, 0))
                continue
            start, end, resistance, reactance, _, limit = branch[:6]
            u, v = bus_index[start], bus_index[end]
            index = flows[period, i]
            bounds.append((-limit, limit))
            balance[u, index], balance[v, index] = -1, 1
            difference = np.zeros(size)
            difference[angles[period, u]], difference[angles[period, v]] = 1, -1
            # DCP uses series susceptance and omits transformer tap and phase shift.
            susceptance = base * reactance / (resistance ** 2 + reactance ** 2)
            ohm = -susceptance * difference
            ohm[index] = 1
            equal.append(ohm)
            unequal.extend((difference, -difference))
            maxima.extend((radians(branch[12]), -radians(branch[11])))
        equal.extend(balance)
        if period:
            for prior, current in zip(served[period - 1], served[period], strict=True):
                constraint = np.zeros(size)
                constraint[prior], constraint[current] = 1, -1
                unequal.append(constraint)
                maxima.append(0)
    solved = linprog(cost, A_ub=unequal, b_ub=maxima, A_eq=equal,
                     b_eq=np.zeros(len(equal)), bounds=bounds, method="highs")
    if not solved.success:
        raise RuntimeError(solved.message)
    return -float(solved.fun), solved.x[served], solved.x[generation], solved.x[flows], solved.x[angles]


def repair_limit(index, paths):
    limit = parameter(index, paths, "repairs_per_period", 3)
    if type(limit) is not int or limit < 1:
        raise ValueError("repairs_per_period must be a positive integer.")
    return limit


def optimize_plan(path, *, case=None, limit=3):
    case = parse_case(path) if case is None else case
    _, buses, _, _, damaged = case
    # Keep the original weights for the initial, intermediate, and final states.
    all_damaged = set(damaged)
    weights = (3, 3, 1)
    best = None
    if len(damaged) > 2 * limit:
        raise ValueError("The damaged equipment cannot all be repaired within two periods.")
    sizes = range(max(0, len(damaged) - limit), min(len(damaged), limit) + 1)
    for first in (batch for size in sizes for batch in combinations(damaged, size)):
        second = all_damaged.difference(first)
        schedule = (all_damaged, second, set())
        result = dispatch_plan(case, schedule, weights)
        if best is None or result[0] > best[0][0] + 1e-9:
            best = (result, first, second)
    (objective, loads, generation, flows, angles), first, second = best
    periods = []
    for i, repairs in enumerate(((), first, second)):
        periods.append({
            "period": i,
            "repairs": [f"{kind}:{index + 1}" for kind, index in sorted(repairs)],
            "served_mw": float(loads[i].sum()),
            "served_by_bus_mw": {int(bus[0]): float(mw) for bus, mw in zip(buses, loads[i], strict=True)},
            "generation_mw": generation[i].tolist(),
            "branch_flow_mw": flows[i].tolist(),
            "bus_angle_rad": {int(bus[0]): float(angle) for bus, angle in zip(buses, angles[i], strict=True)},
        })
    return {"objective_pu_weighted": objective, "stage_weights": weights, "periods": periods,
            "model": "DC power flow", "source_revision": SOURCE_REVISION}


def verify_plan(path, result, *, limit=3):
    """Check a submitted plan against the original network, without reusing the optimizer."""
    base, buses, generators, branches, damaged = parse_case(path)
    weights = (3, 3, 1)
    remaining = {f"{kind}:{index + 1}" for kind, index in damaged}
    periods = result["periods"]
    if tuple(result["stage_weights"]) != weights or len(periods) != len(weights):
        raise ValueError("The case requires the initial state and two repair periods.")
    expected_buses = {int(bus[0]) for bus in buses}
    previous = dict.fromkeys(expected_buses, 0)
    totals = []
    tolerance = 1e-6
    for i, period in enumerate(periods):
        repairs = period["repairs"]
        if (period["period"] != i or len(repairs) > (0 if i == 0 else limit)
                or len(set(repairs)) != len(repairs) or not set(repairs) <= remaining):
            raise ValueError("A repair is ineligible, repeated, or violates the period limit.")
        remaining.difference_update(repairs)
        served = {int(bus): mw for bus, mw in period["served_by_bus_mw"].items()}
        angles = {int(bus): angle for bus, angle in period["bus_angle_rad"].items()}
        generation, flows = period["generation_mw"], period["branch_flow_mw"]
        if (served.keys() != expected_buses or angles.keys() != expected_buses
                or len(generation) != len(generators) or len(flows) != len(branches)
                or not np.isfinite([*served.values(), *angles.values(), *generation, *flows]).all()):
            raise ValueError("The dispatch is incomplete or non-finite.")
        balance = {bus: -served[bus] for bus in expected_buses}
        for bus, _, demand, *_ in buses:
            if not previous[bus] - tolerance <= served[bus] <= demand + tolerance:
                raise ValueError("Served load violates demand or decreases after repairs.")
        for j, (generator, mw) in enumerate(zip(generators, generation, strict=True), 1):
            lower, upper = (0, 0) if f"gen:{j}" in remaining else (generator[9], generator[8])
            if not lower - tolerance <= mw <= upper + tolerance:
                raise ValueError("Generator output exceeds its operating bounds.")
            balance[generator[0]] += mw
        for j, (branch, flow) in enumerate(zip(branches, flows, strict=True), 1):
            start, end, resistance, reactance, _, limit = branch[:6]
            if f"branch:{j}" in remaining:
                if abs(flow) > tolerance:
                    raise ValueError("A damaged line carries flow before its repair.")
                continue
            delta = angles[start] - angles[end]
            expected_flow = base * delta * reactance / (resistance ** 2 + reactance ** 2)
            if (abs(flow) > limit + tolerance
                    or not radians(branch[11]) - tolerance <= delta <= radians(branch[12]) + tolerance
                    or not isclose(flow, expected_flow, rel_tol=0, abs_tol=tolerance)):
                raise ValueError("Line flow violates the DC model, angle, or thermal limit.")
            balance[start] -= flow
            balance[end] += flow
        if any(abs(mw) > tolerance for mw in balance.values()):
            raise ValueError("The dispatch violates nodal power balance.")
        previous = served
        totals.append(sum(served.values()))
        if not isclose(totals[-1], period["served_mw"], rel_tol=0, abs_tol=tolerance):
            raise ValueError("Reported total load differs from the per-bus dispatch.")
    objective = sum(weight * mw for weight, mw in zip(weights, totals, strict=True)) / base
    if remaining or not isclose(objective, result["objective_pu_weighted"], rel_tol=0, abs_tol=tolerance):
        raise ValueError("The plan leaves repairs incomplete or reports an inconsistent objective.")


def power_grid_recovery_plan_based_on_time_weighted_served_load(global_json_path):
    from damaged_generator_and_line_extractor import case_with_inventory

    index, paths = read_index(global_json_path)
    case_path = index.parent / paths["power_grid_case"]
    result = optimize_plan(case_path, case=case_with_inventory(index, paths, case_path),
                           limit=repair_limit(index, paths))
    filename = save_artifact(index, paths, TOOL_NAME, result)
    return f"Saved the repair schedule and feasible dispatch to {filename}."
