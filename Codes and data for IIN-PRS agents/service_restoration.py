from functools import lru_cache
from math import isfinite
from pathlib import Path
import json

import networkx as nx


SOURCE_TYPES = {"power": "Power Plant", "gas": "Gate Station", "water": "Water Plant"}
MOTTER_LAI_FAILURE_KEY = "cascade_failure_simulator_based_on_Motter_Lai_model"


def service_areas(node):
    return {item.strip() for item in (node.get("Service Area") or "").split(",") if item.strip()}


def required_services(node):
    return {item.strip().lower() for item in (node.get("Demands") or "").split(",") if item.strip()}


def build_service_dependencies(nodes):
    coverage = {}
    for node in nodes:
        system = node["Infrastructure Type"]
        for area in service_areas(node):
            coverage.setdefault((system, area), node["Code"])

    edges = []
    for system in SOURCE_TYPES:
        for node in nodes:
            if system not in required_services(node):
                continue
            source = coverage.get((system, node.get("Location")))
            if source is not None:
                target = node["Code"]
                edges.append({
                    "Code": f"{source}_{target}", "Start": source, "End": target,
                    "Infrastructure Type": system, "Edge Kind": "service_dependency",
                })
    return edges


class ServiceRestoration:
    """Evaluate binary service availability on the repaired physical network."""

    def __init__(self, network, failed_nodes, population=(), failed_edges=()):
        nodes = {node["Code"]: node for node in network["nodes"]}
        self.failed_nodes = frozenset(failed_nodes)
        self.physical = nx.Graph()
        self.physical.add_nodes_from(nodes)
        self.sources = {
            code for code, node in nodes.items()
            if node.get("Facility") == SOURCE_TYPES.get(node["Infrastructure Type"])
            and node["Infrastructure Type"] in SOURCE_TYPES
        }
        self.providers_by_area = {}
        for code, node in nodes.items():
            for area in service_areas(node):
                self.providers_by_area.setdefault(area, set()).add(code)
        self.population = {str(row["Id"]): row["Population"] for row in population}

        failed_edges = set(failed_edges)
        dependencies = []
        has_resource_links = False
        for edge in network["edges"]:
            start, end = edge["Start"], edge["End"]
            if edge["Infrastructure Type"] == "service_link":
                has_resource_links = True
                continue
            kind = edge.get("Edge Kind")
            if kind == "service_dependency" or (kind is None and edge["Code"] == f"{start}_{end}"):
                dependencies.append(edge)
            elif edge["Code"] not in failed_edges and nodes[start]["Infrastructure Type"] == nodes[end]["Infrastructure Type"]:
                self.physical.add_edge(start, end)

        if "service_dependencies" in network:
            dependencies = network["service_dependencies"]
        elif has_resource_links and not dependencies:
            dependencies = build_service_dependencies(network["nodes"])

        self.suppliers = {code: set() for code in nodes}
        supplied_types = {code: set() for code in nodes}
        self.blocked = set()
        for edge in dependencies:
            start, end = edge["Start"], edge["End"]
            self.suppliers[end].add(start)
            supplied_types[end].add(nodes[start]["Infrastructure Type"])
            if edge["Code"] in failed_edges:
                self.blocked.add(end)
        self.blocked.update(
            code for code, node in nodes.items() if required_services(node) - supplied_types[code]
        )
        self._operational = lru_cache(maxsize=4096)(self._operational_nodes)
        self.initial_operational = self.operational_nodes()
        self.initial_areas = self.service_areas(self.initial_operational)

    def _operational_nodes(self, unavailable):
        active = set(self.physical) - unavailable - self.blocked
        while active:
            supplied = {node for node in active if self.suppliers[node] <= active}
            connected = set()
            for component in nx.connected_components(self.physical.subgraph(supplied)):
                if component & self.sources:
                    connected.update(component)
            if connected == active:
                break
            active = connected
        return frozenset(active)

    def operational_nodes(self, repaired=()):
        return self._operational(self.failed_nodes.difference(repaired))

    def service_areas(self, active, majority=False):
        if majority:
            return {area for area, providers in self.providers_by_area.items() if 2 * len(providers & active) >= len(providers)}
        return {area for area, providers in self.providers_by_area.items() if providers & active}

    def restored_areas(self, repaired=()):
        return self.service_areas(self.operational_nodes(repaired)) - self.initial_areas

    def population_of(self, areas):
        return sum(self.population.get(area, 0) for area in areas)

    def population_curve(self, order):
        repaired = set()
        curve = []
        for node in order:
            repaired.add(node)
            curve.append(self.population_of(self.restored_areas(repaired)))
        return curve


def initial_failures_for_assessment(file_paths, cascade_data):
    if "initial_failed_nodes" in cascade_data:
        return cascade_data["initial_failed_nodes"]
    source = file_paths.get("failure_node_after_HECRAS_simulations")
    if source and Path(source).is_file():
        with open(source, encoding="utf-8") as file:
            return json.load(file)["all_failed_nodes"]
    return []


def daily_repair_inputs(repair_teams, network_nodes, failed_nodes):
    """Return capacities and demands, rejecting schedules that cannot make progress."""
    capacities = {resource: spec["resource_per_day"] for resource, spec in repair_teams.items()}
    nodes = {node["Code"]: node for node in network_nodes}
    if len(set(failed_nodes)) != len(failed_nodes) or set(failed_nodes).difference(nodes):
        raise ValueError("Invalid or duplicate facilities in the cascade failure set.")
    demands = {code: {resource: nodes[code].get(resource, 0) for resource in capacities} for code in failed_nodes}
    if any(not isfinite(amount) or amount < 0 for amount in capacities.values()):
        raise ValueError("Daily repair capacities must be finite and nonnegative.")
    for needs in demands.values():
        for resource, amount in needs.items():
            if not isfinite(amount) or amount < 0:
                raise ValueError("Repair demands must be finite and nonnegative.")
            if amount > 0 and capacities[resource] == 0:
                raise ValueError(f"No daily allocation is available for {resource}.")
    return capacities, demands


def recovery_assessment_failures(file_paths, recovery_result, failure_key=MOTTER_LAI_FAILURE_KEY):
    if "initial_failed_nodes" in recovery_result:
        return recovery_result["initial_failed_nodes"], recovery_result.get("initial_failed_edges", ())

    failure_path = file_paths.get(failure_key)
    if failure_path and Path(failure_path).is_file():
        with open(failure_path, encoding="utf-8") as file:
            failure_data = json.load(file)
        return failure_data["all_failed_nodes"], failure_data.get("all_failed_edges", ())
    return recovery_result["recovery_order"], recovery_result.get("initial_failed_edges", ())
