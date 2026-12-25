"""KGP-EFA for IIN-PRS tasks.

Start with the tools in the initial KGP plan. Only a validated adjustment can change them.
"""

import json
from collections import Counter
from contextlib import contextmanager
from time import perf_counter

from langchain.agents import create_react_agent
from langchain_core.agents import AgentAction, AgentFinish
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import OutputParserException
from langchain_core.prompts import PromptTemplate
from langchain_core.tools import Tool

if __package__:
    from . import ReAct_io, KGP_module
else:
    import ReAct_io
    import KGP_module

MAX_ITERATIONS = 30


def run_agent(question, llm, graph, embeddings, *, tools=None, eligible=None,
              input_sha256=None, check_source=None):
    """Return the answer, authorized tools, trace and metrics for a single task."""
    tools = register_iin_prs_tools() if tools is None else list(tools)
    registry = {tool.name: tool for tool in tools}
    if not tools or len(tools) != len(registry):
        raise ValueError("A nonempty tool kit with unique tool names is required.")
    metrics = RunMetrics()
    graph = list(graph)
    state = EFA(registry, input_sha256, check_source, metrics, question, llm, graph)
    try:
        selection = KGP_module.run_kgp(
            question, llm, graph, embeddings, state.available,
            eligible=eligible, tool_io=state.contracts, metrics=metrics,
        )
        state.references = selection["references"]
        state.contracts = selection["catalog"]
        state.candidate_tools = {name: registry[name] for name in state.contracts}
        state.set_plan(selection["plan"], selection["goals"])
        with metrics.measure("execution"):
            answer = execute_react(question, llm, state, state.suggestion)
    except Exception as error:
        error.run_metrics = metrics.report()
        error.intermediate_steps = state.history
        raise
    return {"output": answer, "tool_set": sorted(state.tools),
            "intermediate_steps": state.history, **metrics.report()}


# Tool execution

class Execution(ReAct_io.ToolFiles):
    def __init__(self, tools, input_sha256, check_source, metrics):
        super().__init__(tools, input_sha256, check_source)
        self.tools = tools
        self.metrics = metrics
        self.history = []

    def call(self, action):
        name = action.tool
        tool = self.tools[name]
        paths = self.load_data_paths()
        problems = self.missing_inputs(name, paths)
        try:
            argument = ReAct_io.action_input(tool, action.tool_input, self.index)
        except (ValueError, SyntaxError, TypeError):
            problems["Action Input"] = (
                f"Retry with exactly Action Input: {self.index.name}. "
                "The tools are callable here and use their configured options."
            )
        before = self.output_signatures(name, paths)
        result = None
        invoked = not problems
        if invoked:
            try:
                result = tool.invoke(argument, config={"callbacks": [self.metrics]})
                if error := ReAct_io.check_tool_error(result):
                    problems["tool error"] = error
                    if isinstance(result, dict) and result.get("retryable") is True:
                        problems["retryable"] = True
                else:
                    for key, (stamp, issue) in self.output_signatures(name, self.load_data_paths()).items():
                        if issue:
                            problems[key] = issue
                        elif stamp == before[key][0] and not key.endswith("_rainfall_event"):
                            problems[key] = "tool did not create or refresh its declared output"
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                problems["tool error"] = f"{type(error).__name__}: {error}"

        if problems:
            if invoked:
                after = self.output_signatures(name, self.load_data_paths())
                self.unusable.update(key for key, (stamp, issue) in after.items()
                                     if issue or stamp != before[key][0])
            return None, problems
        self.completed.add(name)
        self.unusable.difference_update(self.contracts[name]["outputs"])
        if name in self.remaining:
            self.remaining.remove(name)
        return result, {}


# EFA module

class UnrecoverableInputs(RuntimeError):
    def __init__(self, missing):
        self.missing = sorted(missing)
        super().__init__("Cannot complete the task. Required inputs are unavailable: " + ", ".join(self.missing) + ".")


class LocalPlanBlocked(RuntimeError):
    """The current execution plan could not be repaired locally."""


class EFA(Execution):
    MAX_ADJUSTMENTS = 3
    MAX_PLANNING_RETURNS = 1

    def __init__(self, tools, input_sha256, check_source, metrics, question, llm, graph):
        super().__init__(tools, input_sha256, check_source, metrics)
        self.completed = set()
        self.remaining = []
        self.question, self.llm, self.graph = question, llm, graph
        self.retry_planned = set()
        self.number_of_adjustments = 0
        self.planning_returns = 0

    def set_plan(self, steps, goals):
        remaining = [step["id"] for step in steps]
        if any(not self.contracts[goal]["outputs"] for goal in goals):
            raise ValueError("Each goal tool must declare its outputs.")
        self.tools = {name: self.candidate_tools[name] for name in sorted(remaining)}
        self.remaining = remaining
        self.verified_goals = tuple(goals)
        self.goal_tools = set(goals)
        self.suggestion = KGP_module.format_execution_plan(steps)

    def check_execution_results(self):
        paths = self.load_data_paths()
        issues = {}
        for goal in self.verified_goals:
            problems = {}
            for key, (_, issue) in self.output_signatures(goal, paths).items():
                if issue or key in self.unusable:
                    problems[key] = issue or "output from an unsuccessful tool call"
                elif goal not in self.completed:
                    problems[key] = "the goal tool did not generate this output during the task"
            if problems:
                issues[goal] = problems
        return issues

    def identify_candidate_tools(self, blocked, paths, *, exclude=None):
        allowed = dict.fromkeys(
            name for name in (*self.remaining, blocked, *self.check_execution_results()) if name != exclude
        )
        checked = set()
        while unexamined := [tool for tool in allowed if tool not in checked]:
            for tool in unexamined:
                checked.add(tool)
                for key in self.missing_inputs(tool, paths):
                    if any(key in self.contracts[name]["outputs"] for name in allowed):
                        continue
                    producers = [name for name, spec in self.contracts.items()
                                 if key in spec["outputs"] and name in self.tools and name != exclude]
                    if len(producers) == 1:
                        allowed[producers[0]] = None
        return allowed

    def resolve_tool_dependencies(self, allowed, required, paths):
        """Order missing prerequisites only when each missing input has a unique producer."""
        ordered = []
        visiting = set()

        def schedule(name):
            if name in ordered:
                return
            if name in visiting:
                raise ValueError(f"Circular dependency on {name}.")
            visiting.add(name)
            for key in self.missing_inputs(name, paths):
                if any(key in self.contracts[tool]["outputs"] for tool in ordered):
                    continue
                producers = [tool for tool in allowed if key in self.contracts[tool]["outputs"]]
                if not producers and not any(key in spec["outputs"] for spec in self.contracts.values()):
                    raise UnrecoverableInputs([key])
                if len(producers) != 1:
                    raise ValueError(f"Missing input {key} has no unique producer in the repair set.")
                schedule(producers[0])
            visiting.remove(name)
            ordered.append(name)

        for name in allowed:
            if name in required:
                schedule(name)
        return ordered

    def adjust_execution_plan(self, name, problems):
        try:
            with self.metrics.measure("adjustment"):
                remaining = self._revise_remaining_steps(name, problems)
            steps = KGP_module.build_execution_steps(remaining, self.available(), self.contracts)
            self.set_plan(steps, self.verified_goals)
        except LocalPlanBlocked as error:
            if self.planning_returns >= self.MAX_PLANNING_RETURNS:
                raise
            self.planning_returns += 1
            feedback = {"blocked_tool": name, "problems": problems, "local_blockage": str(error)}
            revised = KGP_module.replan(
                self.question, self.llm, self.graph, self.available, self.references,
                feedback, self.completed, self.remaining, self.goal_tools,
                tool_io=self.contracts, metrics=self.metrics,
            )
            self.set_plan(revised["plan"], revised["goals"])
        return "Execution feedback and validated revised plan: " + json.dumps(
            {"feedback": problems, "remaining_tools": self.remaining}, ensure_ascii=False
        )

    def _revise_remaining_steps(self, blocked, problems):
        if self.number_of_adjustments >= self.MAX_ADJUSTMENTS:
            raise LocalPlanBlocked(f"Execution is still blocked after {self.MAX_ADJUSTMENTS} plan adjustments: {blocked}.")
        paths = self.load_data_paths()
        allowed = self.identify_candidate_tools(blocked, paths)
        if allowed.keys() - self.tools.keys():
            raise LocalPlanBlocked("A required tool is outside the current execution plan.")
        required_goals = (self.goal_tools - self.completed) | self.check_execution_results().keys()
        retryable = problems.get("retryable")
        if retryable:
            required_goals.add(blocked)
        if blocked not in required_goals:
            alternatives = self.identify_candidate_tools(blocked, paths, exclude=blocked)
            try:
                self.resolve_tool_dependencies(alternatives, required_goals, paths)
            except (UnrecoverableInputs, ValueError):
                pass
            else:
                allowed = alternatives
        message = {
            "task": self.question, "blocked_tool": blocked, "feedback": problems,
            "completed_tools": sorted(self.completed), "remaining_plan": self.remaining,
            "required_tools": sorted(required_goals),
            "available_tools": {name: {
                "description": self.contracts[name]["description"],
                "needs": self.contracts[name]["inputs"], "produces": self.contracts[name]["outputs"],
                "input_issues": self.missing_inputs(name, paths),
            } for name in allowed},
        }
        self.number_of_adjustments += 1
        result = self.llm.invoke(
            "Revise the remaining tool plan using the actual execution feedback. Return a JSON array of "
            "tool names in dependency order. Retain all required tools and include only the steps needed "
            "to reach them. Reuse already valid artifacts and omit failed steps when their work is unnecessary. "
            "If the task cannot be completed from these tools and artifacts, return an empty array.\n"
            + json.dumps(message, ensure_ascii=False),
            config={"callbacks": [self.metrics]},
        )
        body = getattr(result, "content", result).strip()

        def validate(revised):
            if not isinstance(revised, list) or any(not isinstance(name, str) for name in revised):
                raise ValueError("Expected a JSON array of tool names from the plan-adjustment model.")
            if (len(set(revised)) != len(revised) or set(revised) - allowed.keys()
                    or required_goals - set(revised)):
                raise ValueError("Adjusted plan contains invalid tools or omits required remaining work.")
            generated = set()
            for name in revised:
                spec = self.contracts[name]
                if name in self.completed and all(
                    key not in self.unusable and not self.artifact(paths, key)[1] for key in spec["outputs"]
                ):
                    raise ValueError(f"Adjusted plan repeats completed tool {name} with valid outputs.")
                blocked_inputs = set(self.missing_inputs(name, paths)) - generated
                if blocked_inputs:
                    raise ValueError(f"Adjusted plan leaves inputs of {name} unresolved: {sorted(blocked_inputs)}.")
                generated.update(spec["outputs"])

        try:
            revised = KGP_module.parse_planning_response(body)
            validate(revised)
        except (ValueError, RuntimeError) as error:
            if "tool error" in problems and not retryable and blocked in allowed:
                raise LocalPlanBlocked(f"Plan adjustment could not resolve {blocked}: {problems}.") from error
            try:
                revised = self.resolve_tool_dependencies(allowed, required_goals, paths)
                validate(revised)
            except ValueError as repair_error:
                raise LocalPlanBlocked(str(repair_error)) from repair_error
        return revised

    def execute(self, action):
        name = action.tool
        result, problems = self.call(action)
        if not problems:
            return result
        if problems.get("retryable"):
            if name in self.retry_planned:
                raise RuntimeError(f"Retryable tool error recurred after one retry: {name}.")
            self.retry_planned.add(name)
        observation = self.adjust_execution_plan(name, problems)
        if problems.get("retryable") and self.remaining[:1] == [name]:
            return self.execute(action)
        return observation


# ReAct execution

prompt_template = PromptTemplate(
    input_variables=["tools", "tool_names", "input", "agent_scratchpad"],
    template="""
You are an expert in interdependent infrastructure networks, and your task is to solve the problem step by step using the provided tools.
__________________________________________________________________
To solve a task, please use the following format:
Complete format:
Thought: (reflect on your progress and decide what to do next (based on observation if exist), do not skip)
Action: (the action name, should be one of [{tool_names}]. Decide the action based on previous Thought and Observation)
Action Input: (the input string to the action, decide the input based on previous Thought and Observation)
Observation: (the result of the action)
(this process can repeat, and you can only process one task at a time)

OR
Thought: (review original question and check my total process) 
Final Answer: (output the final answer to the original input question based on observation)
__________________________________________________________________

Answer the question below using the following tools: {tools} 
Use the tools provided, and use the most specific tool available for each action. Your final answer should contain all information necessary to answer the question and subquestions.
Question: {input}
__________________________________________________________________
REMEMBER:
1. You can only respond with a single complete "Thought, Action, Action Input, Observation" format OR a single "Final Answer" format.
2. Don't create files that don't exist yourself.
3. Before all actions begin, you need to first plan the overall execution steps to complete the task.
4. After writing Action Input, stop and wait for the Python executor to return the Observation.
Begin!
Thought: {agent_scratchpad}"""
)


def build_react_agent(llm, tools, suggested_steps=None):
    prompt = prompt_template
    if suggested_steps is not None:
        template = prompt.template.replace(
            "\nBegin!\n", "\nSuggested execution plan:\n{suggested_steps}\nBegin!\n",
        )
        prompt = PromptTemplate.from_template(template).partial(suggested_steps=suggested_steps)
    model = (getattr(llm, "model_name", None) or "").casefold()
    stop_sequence = not model.startswith(("gpt-5", "gpt-6", "o3", "o4"))
    return create_react_agent(
        llm, sorted(tools, key=lambda tool: tool.name), prompt,
        output_parser=ReAct_io.ActionParser(), stop_sequence=stop_sequence,
    )


def execute_react(question, llm, state, suggestion=None):
    agent = build_react_agent(llm, state.tools.values(), suggestion)
    for _ in range(MAX_ITERATIONS):
        try:
            action = agent.invoke({"input": question, "intermediate_steps": state.history},
                                  config={"callbacks": [state.metrics]})
        except OutputParserException as error:
            observation = "Use one Action and Action Input: Global_Data.json to call a tool, or Final Answer: to finish."
            action = AgentAction("_Exception", observation, str(error))
        else:
            if isinstance(action, AgentFinish):
                if not (missing := state.check_execution_results()):
                    return action.return_values["output"]
                observation = state.adjust_execution_plan(next(iter(missing)), {"missing task deliverable": missing})
                action = AgentAction("_GoalCheck", "", action.log)
            elif action.tool not in state.tools:
                observation = f"{action.tool} is not a valid tool, try one of [{', '.join(state.tools)}]."
            else:
                observation = state.execute(action)
        state.history.append((action, observation))
        if suggestion != state.suggestion:
            suggestion = state.suggestion
            agent = build_react_agent(llm, state.tools.values(), suggestion)
    if missing := state.check_execution_results():
        raise RuntimeError(f"Agent stopped before generating the task's target output: {missing}.")
    return "Agent stopped at the ReAct iteration limit."


# Per-task measurements

class RunMetrics(BaseCallbackHandler):
    """Measure each task once. Execution includes any adjustments and replanning."""

    def __init__(self):
        self.start = perf_counter()
        self.times = Counter()
        self.model_calls = self.tool_calls = 0
        self.tokens, self.reports = Counter(), Counter()

    @contextmanager
    def measure(self, stage):
        start = perf_counter()
        try:
            yield
        finally:
            self.times[stage] += perf_counter() - start

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.tool_calls += 1

    def on_llm_error(self, error, **kwargs):
        self.model_calls += 1

    def on_llm_end(self, response, **kwargs):
        self.model_calls += 1
        usage = (response.llm_output or {}).get("token_usage") or {}
        if not usage and response.generations and response.generations[0]:
            message = getattr(response.generations[0][0], "message", None)
            usage = getattr(message, "usage_metadata", None) or {}
        for key, alias in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"),
                           ("total_tokens", "total_tokens")):
            value = usage.get(key, usage.get(alias))
            if isinstance(value, int):
                self.tokens[key] += value
                self.reports[key] += 1

    def report(self):
        return {
            "seconds": perf_counter() - self.start,
            **{stage + "_seconds": duration for stage, duration in self.times.items()},
            "model_calls": self.model_calls, "tool_calls": self.tool_calls,
            "token_usage": dict(self.tokens) or None, "token_reported_calls": dict(self.reports),
        }


# IIN-PRS tool kit

def register_iin_prs_tools():
    """Bind each IIN-PRS function to the description shown to the agent."""
    from shapefile_network_converter import shapefile_network_converter
    from network_generator_for_interdependent_critical_infrastructures import network_generator_for_interdependent_critical_infrastructures
    from network_generator_for_resource_constrained_interdependent_critical_infrastructures import network_generator_for_resource_constrained_interdependent_critical_infrastructures
    from real_time_rainfall_event_extractor import real_time_rainfall_event_extractor
    from ten_year_rainfall_event_extractor import ten_year_rainfall_event_extractor
    from fifty_year_rainfall_event_extractor import fifty_year_rainfall_event_extractor
    from one_hundred_year_rainfall_event_extractor import one_hundred_year_rainfall_event_extractor
    from failure_node_extractor_for_HECRAS_simulations_under_real_time_rainfall_event import failure_node_extractor_for_HECRAS_simulations as failure_node_extractor_for_HECRAS_simulations_under_real_time_rainfall_event
    from failure_node_extractor_for_HECRAS_simulations_under_ten_year_rainfall_event import failure_node_extractor_for_HECRAS_simulations as failure_node_extractor_for_HECRAS_simulations_under_ten_year_rainfall_event
    from failure_node_extractor_for_HECRAS_simulations_under_fifty_year_rainfall_event import failure_node_extractor_for_HECRAS_simulations as failure_node_extractor_for_HECRAS_simulations_under_fifty_year_rainfall_event
    from failure_node_extractor_for_HECRAS_simulations_under_one_hundred_year_rainfall_event import failure_node_extractor_for_HECRAS_simulations as failure_node_extractor_for_HECRAS_simulations_under_one_hundred_year_rainfall_event
    from cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution import cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution
    from cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution import cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution
    from cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution import cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution
    from cascade_failure_simulator_based_on_Monte_Carlo_model import cascade_failure_simulator_based_on_Monte_Carlo_model
    from cascade_failure_simulator_based_on_Motter_Lai_model import cascade_failure_simulator_based_on_Motter_Lai_model
    from post_disaster_assessment_based_on_average_path_length import post_disaster_assessment_based_on_average_path_length
    from post_disaster_assessment_based_on_connectivity import post_disaster_assessment_based_on_connectivity
    from post_disaster_assessment_based_on_diameter import post_disaster_assessment_based_on_diameter
    from post_disaster_assessment_based_on_global_network_efficiency import post_disaster_assessment_based_on_global_network_efficiency
    from post_disaster_assessment_based_on_node_accessibility import post_disaster_assessment_based_on_node_accessibility
    from during_recovery_assessment_of_betweenness_based_recovery_order import during_recovery_assessment_of_betweenness_based_recovery_order
    from during_recovery_assessment_of_node_degree_based_recovery_order import during_recovery_assessment_of_node_degree_based_recovery_order
    from during_recovery_assessment_of_propagation_ranges_based_recovery_order import during_recovery_assessment_of_propagation_ranges_based_recovery_order
    from during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order import during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order
    from during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order import during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order
    from during_recovery_assessment_of_GA_derived_population_based_recovery_order import during_recovery_assessment_of_GA_derived_population_based_recovery_order
    from during_recovery_assessment_of_SA_derived_population_based_recovery_order import during_recovery_assessment_of_SA_derived_population_based_recovery_order
    from during_recovery_assessment_of_tabu_derived_population_based_recovery_order import during_recovery_assessment_of_tabu_derived_population_based_recovery_order
    from recovery_order_determined_based_on_betweenness import recovery_order_determined_based_on_betweenness
    from recovery_order_determined_based_on_node_degree import recovery_order_determined_based_on_node_degree
    from recovery_order_determined_based_on_propagation_ranges import recovery_order_determined_based_on_propagation_ranges
    from recovery_order_determined_based_on_GSCC_by_GA import recovery_order_determined_based_on_GSCC_by_GA
    from recovery_order_determined_based_on_GSCC_by_SA import recovery_order_determined_based_on_GSCC_by_SA
    from recovery_order_determined_based_on_population_by_GA import recovery_order_determined_based_on_population_by_GA
    from recovery_order_determined_based_on_population_by_SA import recovery_order_determined_based_on_population_by_SA
    from recovery_order_determined_based_on_population_by_tabu_search import recovery_order_determined_based_on_population_by_tabu_search
    from recovery_plan_determined_based_on_WCC_by_GA import recovery_plan_determined_based_on_WCC_by_GA
    from recovery_plan_determined_based_on_population_by_GA import recovery_plan_determined_based_on_population_by_GA
    from recovery_plan_determined_based_on_clustering_coefficient import recovery_plan_determined_based_on_clustering_coefficient
    from recovery_plan_determined_under_resource_constraints import recovery_plan_determined_under_resource_constraints
    from recovery_plan_determined_under_cost_constraints import recovery_plan_determined_under_cost_constraints
    from inundation_depth_extractor_for_roads_and_water_pipes import inundation_depth_extractor_for_roads_and_water_pipes
    from road_failure_extractor_based_on_inundation_depth import road_failure_extractor_based_on_inundation_depth
    from water_pipe_failure_extractor_based_on_inundation_depth import water_pipe_failure_extractor_based_on_inundation_depth
    from initial_flood_failure_assessment_for_roads_and_water_pipes import initial_flood_failure_assessment_for_roads_and_water_pipes
    from service_recovery_simulator_based_on_iReCoDeS import service_recovery_simulator_based_on_iReCoDeS
    from electricity_and_water_service_loss_based_on_unmet_demand import electricity_and_water_service_loss_based_on_unmet_demand
    from electricity_recovery_time_based_on_demand_satisfaction import electricity_recovery_time_based_on_demand_satisfaction
    from communication_recovery_time_based_on_demand_satisfaction import communication_recovery_time_based_on_demand_satisfaction
    from damaged_generator_and_line_extractor import damaged_generator_and_line_extractor
    from pre_repair_served_load_assessment_based_on_DC_power_flow import pre_repair_served_load_assessment_based_on_DC_power_flow
    from power_grid_recovery_plan_based_on_time_weighted_served_load import power_grid_recovery_plan_based_on_time_weighted_served_load
    from power_grid_recovery_plan_verifier_based_on_DC_power_flow import power_grid_recovery_plan_verifier_based_on_DC_power_flow

    shapefile_network_converter_tool = Tool.from_function(
        name="shapefile_network_converter",
        func=shapefile_network_converter,
        description="This tool converts infrastructure shapefiles to network data. It reads the shapefile information using the file paths in Global_Data.json. It writes the infrastructure networks to infrastructures_networks.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["infrastructures_information"], "outputs": ["infrastructures_networks"],
                  "input_files": ["infrastructures_information.json"], "output_files": ["infrastructures_networks.json"]},
    )

    network_generator_for_interdependent_critical_infrastructures_tool = Tool.from_function(
        name="network_generator_for_interdependent_critical_infrastructures",
        func=network_generator_for_interdependent_critical_infrastructures,
        description="This tool builds a network of interdependent critical infrastructures. It reads the infrastructure networks using the file paths in Global_Data.json. It writes the interdependent infrastructure network to interdependent_critical_infrastructures_networks.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["infrastructures_networks"], "outputs": ["interdependent_critical_infrastructures_networks"],
                  "input_files": ["infrastructures_networks.json"], "output_files": ["interdependent_critical_infrastructures_networks.json"]},
    )

    network_generator_for_resource_constrained_interdependent_critical_infrastructures_tool = Tool.from_function(
        name="network_generator_for_resource_constrained_interdependent_critical_infrastructures",
        func=network_generator_for_resource_constrained_interdependent_critical_infrastructures,
        description="This tool builds a resource-constrained network of interdependent critical infrastructures. It reads the infrastructure networks using the file paths in Global_Data.json. It writes the network with synthetic repair resource requirements to resource_constrained_interdependent_critical_infrastructures_networks.json and records the file path in Global_Data.json. The resource generator uses seed 0 by default.",
        metadata={"inputs": ["infrastructures_networks"], "outputs": ["resource_constrained_interdependent_critical_infrastructures_networks"],
                  "input_files": ["infrastructures_networks.json"], "output_files": ["resource_constrained_interdependent_critical_infrastructures_networks.json"]},
    )

    real_time_rainfall_event_extractor_tool = Tool.from_function(
        name="real_time_rainfall_event_extractor",
        func=real_time_rainfall_event_extractor,
        description="This tool obtains the real-time rainfall forecast from the configured provider or reads it from real_time_rainfall_event.json. It stores the forecast in real_time_rainfall_event.json and records the file path in Global_Data.json.",
        metadata={"inputs": [], "outputs": ["real_time_rainfall_event"],
                  "input_files": ["real_time_rainfall_event.json"], "output_files": ["real_time_rainfall_event.json"]},
    )

    ten_year_rainfall_event_extractor_tool = Tool.from_function(
        name="ten_year_rainfall_event_extractor",
        func=ten_year_rainfall_event_extractor,
        description="This tool reads the ten-year design rainfall data from ten_year_rainfall_event.json. It records the file path in Global_Data.json.",
        metadata={"inputs": [], "outputs": ["ten_year_rainfall_event"],
                  "input_files": ["ten_year_rainfall_event.json"], "output_files": ["ten_year_rainfall_event.json"]},
    )

    fifty_year_rainfall_event_extractor_tool = Tool.from_function(
        name="fifty_year_rainfall_event_extractor",
        func=fifty_year_rainfall_event_extractor,
        description="This tool reads the fifty-year design rainfall data from fifty_year_rainfall_event.json. It records the file path in Global_Data.json.",
        metadata={"inputs": [], "outputs": ["fifty_year_rainfall_event"],
                  "input_files": ["fifty_year_rainfall_event.json"], "output_files": ["fifty_year_rainfall_event.json"]},
    )

    one_hundred_year_rainfall_event_extractor_tool = Tool.from_function(
        name="one_hundred_year_rainfall_event_extractor",
        func=one_hundred_year_rainfall_event_extractor,
        description="This tool reads the one-hundred-year design rainfall data from one_hundred_year_rainfall_event.json. It records the file path in Global_Data.json.",
        metadata={"inputs": [], "outputs": ["one_hundred_year_rainfall_event"],
                  "input_files": ["one_hundred_year_rainfall_event.json"], "output_files": ["one_hundred_year_rainfall_event.json"]},
    )

    failure_node_extractor_for_HECRAS_simulations_under_real_time_rainfall_event_tool = Tool.from_function(
        name="failure_node_extractor_for_HECRAS_simulations_under_real_time_rainfall_event",
        func=failure_node_extractor_for_HECRAS_simulations_under_real_time_rainfall_event,
        description="This tool identifies directly failed facilities in the real-time rainfall scenario. It reads real_time_rainfall_event.json using its path in Global_Data.json. HEC-RAS simulates inundation from the rainfall data. The tool compares the maximum water depth at each facility with its failure threshold. It writes the directly failed facility nodes to failure_node_after_HECRAS_simulations.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["real_time_rainfall_event"], "outputs": ["failure_node_after_HECRAS_simulations"],
                  "input_files": ["real_time_rainfall_event.json"], "output_files": ["failure_node_after_HECRAS_simulations.json"]},
    )

    failure_node_extractor_for_HECRAS_simulations_under_ten_year_rainfall_event_tool = Tool.from_function(
        name="failure_node_extractor_for_HECRAS_simulations_under_ten_year_rainfall_event",
        func=failure_node_extractor_for_HECRAS_simulations_under_ten_year_rainfall_event,
        description="This tool identifies directly failed facilities in the ten-year rainfall scenario. It reads ten_year_rainfall_event.json using its path in Global_Data.json. HEC-RAS simulates inundation from the rainfall data. The tool compares the maximum water depth at each facility with its failure threshold. It writes the directly failed facility nodes to failure_node_after_HECRAS_simulations.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["ten_year_rainfall_event"], "outputs": ["failure_node_after_HECRAS_simulations"],
                  "input_files": ["ten_year_rainfall_event.json"], "output_files": ["failure_node_after_HECRAS_simulations.json"]},
    )

    failure_node_extractor_for_HECRAS_simulations_under_fifty_year_rainfall_event_tool = Tool.from_function(
        name="failure_node_extractor_for_HECRAS_simulations_under_fifty_year_rainfall_event",
        func=failure_node_extractor_for_HECRAS_simulations_under_fifty_year_rainfall_event,
        description="This tool identifies directly failed facilities in the fifty-year rainfall scenario. It reads fifty_year_rainfall_event.json using its path in Global_Data.json. HEC-RAS simulates inundation from the rainfall data. The tool compares the maximum water depth at each facility with its failure threshold. It writes the directly failed facility nodes to failure_node_after_HECRAS_simulations.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["fifty_year_rainfall_event"], "outputs": ["failure_node_after_HECRAS_simulations"],
                  "input_files": ["fifty_year_rainfall_event.json"], "output_files": ["failure_node_after_HECRAS_simulations.json"]},
    )

    failure_node_extractor_for_HECRAS_simulations_under_one_hundred_year_rainfall_event_tool = Tool.from_function(
        name="failure_node_extractor_for_HECRAS_simulations_under_one_hundred_year_rainfall_event",
        func=failure_node_extractor_for_HECRAS_simulations_under_one_hundred_year_rainfall_event,
        description="This tool identifies directly failed facilities in the one-hundred-year rainfall scenario. It reads one_hundred_year_rainfall_event.json using its path in Global_Data.json. HEC-RAS simulates inundation from the rainfall data. The tool compares the maximum water depth at each facility with its failure threshold. It writes the directly failed facility nodes to failure_node_after_HECRAS_simulations.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["one_hundred_year_rainfall_event"], "outputs": ["failure_node_after_HECRAS_simulations"],
                  "input_files": ["one_hundred_year_rainfall_event.json"], "output_files": ["failure_node_after_HECRAS_simulations.json"]},
    )

    cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution_tool = Tool.from_function(
        name="cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution",
        func=cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution,
        description="This tool simulates cascading failures with uniform load redistribution. It reads the infrastructure networks, the directly failed facility nodes, and the initial load distribution using the file paths in Global_Data.json. It writes the cascade failure results to cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "failure_node_after_HECRAS_simulations", "load_distribution"], "outputs": ["cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "failure_node_after_HECRAS_simulations.json", "load_distribution.json"], "output_files": ["cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution.json"]},
    )

    cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution_tool = Tool.from_function(
        name="cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution",
        func=cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution,
        description="This tool simulates cascading failures with proportional load redistribution. It reads the infrastructure networks, the directly failed facility nodes, and the initial load distribution using the file paths in Global_Data.json. It writes the cascade failure results to cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "failure_node_after_HECRAS_simulations", "load_distribution"], "outputs": ["cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "failure_node_after_HECRAS_simulations.json", "load_distribution.json"], "output_files": ["cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution.json"]},
    )

    cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution_tool = Tool.from_function(
        name="cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution",
        func=cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution,
        description="This tool simulates cascading failures with nearest-neighbor load redistribution. It reads the infrastructure networks, the directly failed facility nodes, and the initial load distribution using the file paths in Global_Data.json. It writes the cascade failure results to cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "failure_node_after_HECRAS_simulations", "load_distribution"], "outputs": ["cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "failure_node_after_HECRAS_simulations.json", "load_distribution.json"], "output_files": ["cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution.json"]},
    )

    cascade_failure_simulator_based_on_Monte_Carlo_model_tool = Tool.from_function(
        name="cascade_failure_simulator_based_on_Monte_Carlo_model",
        func=cascade_failure_simulator_based_on_Monte_Carlo_model,
        description="This tool simulates cascading failures using the Monte Carlo model. It reads the infrastructure networks and the directly failed facility nodes using the file paths in Global_Data.json. It writes the simulation results to cascade_failure_simulator_based_on_Monte_Carlo_model.json and records the file path in Global_Data.json. Simulation records are generated even when the initial failure set is empty.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "failure_node_after_HECRAS_simulations"], "outputs": ["cascade_failure_simulator_based_on_Monte_Carlo_model"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "failure_node_after_HECRAS_simulations.json"], "output_files": ["cascade_failure_simulator_based_on_Monte_Carlo_model.json"]},
    )

    cascade_failure_simulator_based_on_Motter_Lai_model_tool = Tool.from_function(
        name="cascade_failure_simulator_based_on_Motter_Lai_model",
        func=cascade_failure_simulator_based_on_Motter_Lai_model,
        description="This tool simulates cascading failures using the Motter–Lai model. It reads the infrastructure networks and the directly failed facility nodes using the file paths in Global_Data.json. It writes the cascade failure results to cascade_failure_simulator_based_on_Motter_Lai_model.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "failure_node_after_HECRAS_simulations"], "outputs": ["cascade_failure_simulator_based_on_Motter_Lai_model"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "failure_node_after_HECRAS_simulations.json"], "output_files": ["cascade_failure_simulator_based_on_Motter_Lai_model.json"]},
    )

    post_disaster_assessment_based_on_average_path_length_tool = Tool.from_function(
        name="post_disaster_assessment_based_on_average_path_length",
        func=post_disaster_assessment_based_on_average_path_length,
        description="This tool assesses the network using average path length. It reads the infrastructure networks and the Motter–Lai cascade results using the file paths in Global_Data.json. It writes the average path lengths before and after the cascade to post_disaster_assessment_based_on_average_path_length.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["post_disaster_assessment_based_on_average_path_length"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["post_disaster_assessment_based_on_average_path_length.json"]},
    )

    post_disaster_assessment_based_on_connectivity_tool = Tool.from_function(
        name="post_disaster_assessment_based_on_connectivity",
        func=post_disaster_assessment_based_on_connectivity,
        description="This tool assesses the network using connectivity. It reads the infrastructure networks and the Motter–Lai cascade results using the file paths in Global_Data.json. It writes the connectivity values before and after the cascade to post_disaster_assessment_based_on_connectivity.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["post_disaster_assessment_based_on_connectivity"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["post_disaster_assessment_based_on_connectivity.json"]},
    )

    post_disaster_assessment_based_on_diameter_tool = Tool.from_function(
        name="post_disaster_assessment_based_on_diameter",
        func=post_disaster_assessment_based_on_diameter,
        description="This tool assesses the network using diameter. It reads the infrastructure networks and the Motter–Lai cascade results using the file paths in Global_Data.json. It writes the network diameters before and after the cascade to post_disaster_assessment_based_on_diameter.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["post_disaster_assessment_based_on_diameter"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["post_disaster_assessment_based_on_diameter.json"]},
    )

    post_disaster_assessment_based_on_global_network_efficiency_tool = Tool.from_function(
        name="post_disaster_assessment_based_on_global_network_efficiency",
        func=post_disaster_assessment_based_on_global_network_efficiency,
        description="This tool assesses the network using directed global network efficiency. It reads the infrastructure networks and the Motter–Lai cascade results using the file paths in Global_Data.json. It writes the global network efficiency values before and after the cascade to post_disaster_assessment_based_on_global_network_efficiency.json and records the file path in Global_Data.json. The metric averages inverse unweighted shortest-path lengths over distinct ordered node pairs, with zero contribution from unreachable pairs.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["post_disaster_assessment_based_on_global_network_efficiency"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["post_disaster_assessment_based_on_global_network_efficiency.json"]},
    )

    post_disaster_assessment_based_on_node_accessibility_tool = Tool.from_function(
        name="post_disaster_assessment_based_on_node_accessibility",
        func=post_disaster_assessment_based_on_node_accessibility,
        description="This tool assesses the network using node accessibility. It reads the infrastructure networks and the Motter–Lai cascade results using the file paths in Global_Data.json. It writes the node accessibility values before and after the cascade to post_disaster_assessment_based_on_node_accessibility.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["post_disaster_assessment_based_on_node_accessibility"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["post_disaster_assessment_based_on_node_accessibility.json"]},
    )

    during_recovery_assessment_of_betweenness_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_betweenness_based_recovery_order",
        func=during_recovery_assessment_of_betweenness_based_recovery_order,
        description="This tool assesses service recovery for the betweenness-based recovery order. It reads the infrastructure networks, the service populations, and the betweenness-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_betweenness_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_betweenness"], "outputs": ["during_recovery_assessment_of_betweenness_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_betweenness.json"], "output_files": ["during_recovery_assessment_of_betweenness_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_node_degree_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_node_degree_based_recovery_order",
        func=during_recovery_assessment_of_node_degree_based_recovery_order,
        description="This tool assesses service recovery for the node-degree-based recovery order. It reads the infrastructure networks, the service populations, and the node-degree-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_node_degree_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_node_degree"], "outputs": ["during_recovery_assessment_of_node_degree_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_node_degree.json"], "output_files": ["during_recovery_assessment_of_node_degree_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_propagation_ranges_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_propagation_ranges_based_recovery_order",
        func=during_recovery_assessment_of_propagation_ranges_based_recovery_order,
        description="This tool assesses service recovery for the propagation-range-based recovery order. It reads the infrastructure networks, the service populations, and the propagation-range-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_propagation_ranges_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_propagation_ranges"], "outputs": ["during_recovery_assessment_of_propagation_ranges_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_propagation_ranges.json"], "output_files": ["during_recovery_assessment_of_propagation_ranges_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order",
        func=during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order,
        description="This tool assesses service recovery for the GA-derived GSCC-based recovery order. It reads the infrastructure networks, the service populations, and the GA-derived GSCC-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_GSCC_by_GA"], "outputs": ["during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_GSCC_by_GA.json"], "output_files": ["during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order",
        func=during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order,
        description="This tool assesses service recovery for the SA-derived GSCC-based recovery order. It reads the infrastructure networks, the service populations, and the SA-derived GSCC-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_GSCC_by_SA"], "outputs": ["during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_GSCC_by_SA.json"], "output_files": ["during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_GA_derived_population_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_GA_derived_population_based_recovery_order",
        func=during_recovery_assessment_of_GA_derived_population_based_recovery_order,
        description="This tool assesses service recovery for the GA-derived population-based recovery order. It reads the infrastructure networks, the service populations, and the GA-derived population-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_GA_derived_population_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_population_by_GA"], "outputs": ["during_recovery_assessment_of_GA_derived_population_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_population_by_GA.json"], "output_files": ["during_recovery_assessment_of_GA_derived_population_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_SA_derived_population_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_SA_derived_population_based_recovery_order",
        func=during_recovery_assessment_of_SA_derived_population_based_recovery_order,
        description="This tool assesses service recovery for the SA-derived population-based recovery order. It reads the infrastructure networks, the service populations, and the SA-derived population-based recovery order using the file paths in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_SA_derived_population_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_population_by_SA"], "outputs": ["during_recovery_assessment_of_SA_derived_population_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_population_by_SA.json"], "output_files": ["during_recovery_assessment_of_SA_derived_population_based_recovery_order.json"]},
    )

    during_recovery_assessment_of_tabu_derived_population_based_recovery_order_tool = Tool.from_function(
        name="during_recovery_assessment_of_tabu_derived_population_based_recovery_order",
        func=during_recovery_assessment_of_tabu_derived_population_based_recovery_order,
        description="This tool assesses service recovery for the population-based recovery order determined using tabu search. It reads the infrastructure networks, the service populations, and the tabu-search recovery order from the files indexed in Global_Data.json. It writes the cumulative restored population at each repair step and the area under the recovery curve to during_recovery_assessment_of_tabu_derived_population_based_recovery_order.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "population_data", "recovery_order_determined_based_on_population_by_tabu_search"], "outputs": ["during_recovery_assessment_of_tabu_derived_population_based_recovery_order"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "population_data.json", "recovery_order_determined_based_on_population_by_tabu_search.json"], "output_files": ["during_recovery_assessment_of_tabu_derived_population_based_recovery_order.json"]},
    )

    recovery_order_determined_based_on_betweenness_tool = Tool.from_function(
        name="recovery_order_determined_based_on_betweenness",
        func=recovery_order_determined_based_on_betweenness,
        description="This tool determines a recovery order based on betweenness. It reads the infrastructure networks and the cascade-failed facility nodes using the file paths in Global_Data.json. It writes the recovery order to recovery_order_determined_based_on_betweenness.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_order_determined_based_on_betweenness"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_order_determined_based_on_betweenness.json"]},
    )

    recovery_order_determined_based_on_node_degree_tool = Tool.from_function(
        name="recovery_order_determined_based_on_node_degree",
        func=recovery_order_determined_based_on_node_degree,
        description="This tool determines a recovery order based on node degree. It reads the infrastructure networks and the cascade-failed facility nodes using the file paths in Global_Data.json. It writes the recovery order to recovery_order_determined_based_on_node_degree.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_order_determined_based_on_node_degree"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_order_determined_based_on_node_degree.json"]},
    )

    recovery_order_determined_based_on_propagation_ranges_tool = Tool.from_function(
        name="recovery_order_determined_based_on_propagation_ranges",
        func=recovery_order_determined_based_on_propagation_ranges,
        description="This tool determines a recovery order based on propagation ranges. It reads the infrastructure networks and the cascade-failed facility nodes using the file paths in Global_Data.json. It writes the recovery order to recovery_order_determined_based_on_propagation_ranges.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_order_determined_based_on_propagation_ranges"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_order_determined_based_on_propagation_ranges.json"]},
    )

    recovery_order_determined_based_on_GSCC_by_GA_tool = Tool.from_function(
        name="recovery_order_determined_based_on_GSCC_by_GA",
        func=recovery_order_determined_based_on_GSCC_by_GA,
        description="This tool determines a GSCC-based recovery order using a GA. It reads the infrastructure networks and the cascade-failed facility nodes using the file paths in Global_Data.json. It writes the recovery order to recovery_order_determined_based_on_GSCC_by_GA.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_order_determined_based_on_GSCC_by_GA"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_order_determined_based_on_GSCC_by_GA.json"]},
    )

    recovery_order_determined_based_on_GSCC_by_SA_tool = Tool.from_function(
        name="recovery_order_determined_based_on_GSCC_by_SA",
        func=recovery_order_determined_based_on_GSCC_by_SA,
        description="This tool determines a GSCC-based recovery order using an SA. It reads the infrastructure networks and the cascade-failed facility nodes using the file paths in Global_Data.json. It writes the recovery order to recovery_order_determined_based_on_GSCC_by_SA.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_order_determined_based_on_GSCC_by_SA"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_order_determined_based_on_GSCC_by_SA.json"]},
    )

    recovery_order_determined_based_on_population_by_GA_tool = Tool.from_function(
        name="recovery_order_determined_based_on_population_by_GA",
        func=recovery_order_determined_based_on_population_by_GA,
        description="This tool determines a population-based recovery order using a genetic algorithm. It reads the infrastructure networks, the cascade-failed facility nodes, and the service populations using the file paths in Global_Data.json. It writes the recovery order and the cumulative restored population at each repair step to recovery_order_determined_based_on_population_by_GA.json and records the file path in Global_Data.json. Service availability depends on operational upstream suppliers, network connectivity, and cross-system dependencies.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model", "population_data"], "outputs": ["recovery_order_determined_based_on_population_by_GA"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json", "population_data.json"], "output_files": ["recovery_order_determined_based_on_population_by_GA.json"]},
    )

    recovery_order_determined_based_on_population_by_SA_tool = Tool.from_function(
        name="recovery_order_determined_based_on_population_by_SA",
        func=recovery_order_determined_based_on_population_by_SA,
        description="This tool determines a population-based recovery order using simulated annealing. It reads the infrastructure networks, the cascade-failed facility nodes, and the service populations using the file paths in Global_Data.json. It writes the recovery order and the cumulative restored population at each repair step to recovery_order_determined_based_on_population_by_SA.json and records the file path in Global_Data.json. Service availability depends on operational upstream suppliers, network connectivity, and cross-system dependencies.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model", "population_data"], "outputs": ["recovery_order_determined_based_on_population_by_SA"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json", "population_data.json"], "output_files": ["recovery_order_determined_based_on_population_by_SA.json"]},
    )

    recovery_order_determined_based_on_population_by_tabu_search_tool = Tool.from_function(
        name="recovery_order_determined_based_on_population_by_tabu_search",
        func=recovery_order_determined_based_on_population_by_tabu_search,
        description="This tool determines a population-based recovery order using tabu search. It reads the infrastructure networks, the cascade-failed facility nodes, and the service populations using the file paths in Global_Data.json. It writes the recovery order and the cumulative restored population at each repair step to recovery_order_determined_based_on_population_by_tabu_search.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["interdependent_critical_infrastructures_networks", "cascade_failure_simulator_based_on_Motter_Lai_model", "population_data"], "outputs": ["recovery_order_determined_based_on_population_by_tabu_search"],
                  "input_files": ["interdependent_critical_infrastructures_networks.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json", "population_data.json"], "output_files": ["recovery_order_determined_based_on_population_by_tabu_search.json"]},
    )

    recovery_plan_determined_based_on_WCC_by_GA_tool = Tool.from_function(
        name="recovery_plan_determined_based_on_WCC_by_GA",
        func=recovery_plan_determined_based_on_WCC_by_GA,
        description="This tool determines a WCC-based recovery plan using a GA. It reads the resource-constrained infrastructure networks, the cascade-failed facility nodes, the service populations, and the daily resource constraints using the file paths in Global_Data.json. It writes the recovery plan to recovery_plan_determined_based_on_WCC_by_GA.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["resource_constrained_interdependent_critical_infrastructures_networks", "resource_constraints_per_day", "population_data", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_plan_determined_based_on_WCC_by_GA"],
                  "input_files": ["resource_constrained_interdependent_critical_infrastructures_networks.json", "resource_constraints_per_day.json", "population_data.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_plan_determined_based_on_WCC_by_GA.json"]},
    )

    recovery_plan_determined_based_on_population_by_GA_tool = Tool.from_function(
        name="recovery_plan_determined_based_on_population_by_GA",
        func=recovery_plan_determined_based_on_population_by_GA,
        description="This tool determines a population-based recovery plan using a GA. It reads the resource-constrained infrastructure networks, the cascade-failed facility nodes, the service populations, and the daily resource constraints using the file paths in Global_Data.json. It writes the recovery plan to recovery_plan_determined_based_on_population_by_GA.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["resource_constrained_interdependent_critical_infrastructures_networks", "resource_constraints_per_day", "population_data", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_plan_determined_based_on_population_by_GA"],
                  "input_files": ["resource_constrained_interdependent_critical_infrastructures_networks.json", "resource_constraints_per_day.json", "population_data.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_plan_determined_based_on_population_by_GA.json"]},
    )

    recovery_plan_determined_based_on_clustering_coefficient_tool = Tool.from_function(
        name="recovery_plan_determined_based_on_clustering_coefficient",
        func=recovery_plan_determined_based_on_clustering_coefficient,
        description="This tool determines a recovery plan based on the clustering coefficient. It reads the resource-constrained infrastructure networks, the cascade-failed facility nodes, and the daily resource constraints using the file paths in Global_Data.json. It writes the recovery plan to recovery_plan_determined_based_on_clustering_coefficient.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["resource_constrained_interdependent_critical_infrastructures_networks", "resource_constraints_per_day", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_plan_determined_based_on_clustering_coefficient"],
                  "input_files": ["resource_constrained_interdependent_critical_infrastructures_networks.json", "resource_constraints_per_day.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_plan_determined_based_on_clustering_coefficient.json"]},
    )

    recovery_plan_determined_under_resource_constraints_tool = Tool.from_function(
        name="recovery_plan_determined_under_resource_constraints",
        func=recovery_plan_determined_under_resource_constraints,
        description="This tool selects facilities for repair under three fixed resource caps using integer linear programming. It reads the resource-constrained infrastructure networks, the cascade-failed facility nodes, and the service populations using the file paths in Global_Data.json. It writes the selected facilities, resource use, and modeled service restoration to recovery_plan_determined_under_resource_constraints.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["resource_constrained_interdependent_critical_infrastructures_networks", "population_data", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_plan_determined_under_resource_constraints"],
                  "input_files": ["resource_constrained_interdependent_critical_infrastructures_networks.json", "population_data.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_plan_determined_under_resource_constraints.json"]},
    )

    recovery_plan_determined_under_cost_constraints_tool = Tool.from_function(
        name="recovery_plan_determined_under_cost_constraints",
        func=recovery_plan_determined_under_cost_constraints,
        description="This tool selects facilities for repair under a total cost cap using integer linear programming. It reads the resource-constrained infrastructure networks, the cascade-failed facility nodes, and the service populations using the file paths in Global_Data.json. It writes the selected facilities, cost, and modeled service restoration to recovery_plan_determined_under_cost_constraints.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["resource_constrained_interdependent_critical_infrastructures_networks", "population_data", "cascade_failure_simulator_based_on_Motter_Lai_model"], "outputs": ["recovery_plan_determined_under_cost_constraints"],
                  "input_files": ["resource_constrained_interdependent_critical_infrastructures_networks.json", "population_data.json", "cascade_failure_simulator_based_on_Motter_Lai_model.json"], "output_files": ["recovery_plan_determined_under_cost_constraints.json"]},
    )

    inundation_depth_extractor_for_roads_and_water_pipes_tool = Tool.from_function(
        name="inundation_depth_extractor_for_roads_and_water_pipes",
        func=inundation_depth_extractor_for_roads_and_water_pipes,
        description="This tool extracts inundation depths for roads and water pipes. It reads the road and water pipe inundation data using the file paths in Global_Data.json. It writes the inundation depths in feet, the record identifiers, and the number of records in each network to inundation_depth_extractor_for_roads_and_water_pipes.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["road_inundation_depths", "water_pipe_inundation_depths"], "outputs": ["inundation_depth_extractor_for_roads_and_water_pipes"],
                  "input_files": ["Transportation-Irma.csv", "Water-Irma.csv"], "output_files": ["inundation_depth_extractor_for_roads_and_water_pipes.json"]},
    )

    road_failure_extractor_based_on_inundation_depth_tool = Tool.from_function(
        name="road_failure_extractor_based_on_inundation_depth",
        func=road_failure_extractor_based_on_inundation_depth,
        description="This tool identifies road records with inundation depths above the road failure threshold. It reads the inundation depths and road record identifiers using the file path in Global_Data.json. It writes the identifiers of the failed road records and the threshold in feet to road_failure_extractor_based_on_inundation_depth.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["inundation_depth_extractor_for_roads_and_water_pipes"], "outputs": ["road_failure_extractor_based_on_inundation_depth"],
                  "input_files": ["inundation_depth_extractor_for_roads_and_water_pipes.json"], "output_files": ["road_failure_extractor_based_on_inundation_depth.json"]},
    )

    water_pipe_failure_extractor_based_on_inundation_depth_tool = Tool.from_function(
        name="water_pipe_failure_extractor_based_on_inundation_depth",
        func=water_pipe_failure_extractor_based_on_inundation_depth,
        description="This tool identifies water pipe records with inundation depths above the water pipe failure threshold. It reads the inundation depths and water pipe record identifiers using the file path in Global_Data.json. It writes the identifiers of the failed water pipe records and the threshold in feet to water_pipe_failure_extractor_based_on_inundation_depth.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["inundation_depth_extractor_for_roads_and_water_pipes"], "outputs": ["water_pipe_failure_extractor_based_on_inundation_depth"],
                  "input_files": ["inundation_depth_extractor_for_roads_and_water_pipes.json"], "output_files": ["water_pipe_failure_extractor_based_on_inundation_depth.json"]},
    )

    initial_flood_failure_assessment_for_roads_and_water_pipes_tool = Tool.from_function(
        name="initial_flood_failure_assessment_for_roads_and_water_pipes",
        func=initial_flood_failure_assessment_for_roads_and_water_pipes,
        description="This tool assesses initial flood failures in road and water supply networks. It reads the inundation data and the identifiers of the failed road and water pipe records using the file paths in Global_Data.json. It writes the identifiers, counts, and fractions of failed records for each network to initial_flood_failure_assessment_for_roads_and_water_pipes.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["inundation_depth_extractor_for_roads_and_water_pipes", "road_failure_extractor_based_on_inundation_depth", "water_pipe_failure_extractor_based_on_inundation_depth"], "outputs": ["initial_flood_failure_assessment_for_roads_and_water_pipes"],
                  "input_files": ["inundation_depth_extractor_for_roads_and_water_pipes.json", "road_failure_extractor_based_on_inundation_depth.json", "water_pipe_failure_extractor_based_on_inundation_depth.json"], "output_files": ["initial_flood_failure_assessment_for_roads_and_water_pipes.json"]},
    )

    service_recovery_simulator_based_on_iReCoDeS_tool = Tool.from_function(
        name="service_recovery_simulator_based_on_iReCoDeS",
        func=service_recovery_simulator_based_on_iReCoDeS,
        description="This tool simulates service recovery in interdependent infrastructure networks using iRe-CoDeS. It reads the main configuration file using the file path in Global_Data.json and loads the system configuration, component library, network paths, and damage data. It writes the supply, demand, and consumption time series for electricity, potable water, and high-level communication and the cumulative unmet demand for electricity and potable water to service_recovery_simulator_based_on_iReCoDeS.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["recovery_model_main", "recovery_model_component_library", "recovery_model_configuration", "recovery_model_path_sets", "recovery_model_damage"], "outputs": ["service_recovery_simulator_based_on_iReCoDeS"],
                  "input_files": ["VirtualCommunity_Main.json", "VirtualCommunity_ComponentLibrary.json", "VirtualCommunity_SystemConfiguration.json", "potential_path_sets.json", "example_2_damage_input.txt"], "output_files": ["service_recovery_simulator_based_on_iReCoDeS.json"]},
    )

    electricity_and_water_service_loss_based_on_unmet_demand_tool = Tool.from_function(
        name="electricity_and_water_service_loss_based_on_unmet_demand",
        func=electricity_and_water_service_loss_based_on_unmet_demand,
        description="This tool assesses electricity and potable water service losses based on unmet demand. It reads the simulated demand and consumption time series for electricity and potable water using the file path in Global_Data.json. It writes the total demand, cumulative unmet demand, and fraction of demand unmet for each service to electricity_and_water_service_loss_based_on_unmet_demand.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["service_recovery_simulator_based_on_iReCoDeS"], "outputs": ["electricity_and_water_service_loss_based_on_unmet_demand"],
                  "input_files": ["service_recovery_simulator_based_on_iReCoDeS.json"], "output_files": ["electricity_and_water_service_loss_based_on_unmet_demand.json"]},
    )

    electricity_recovery_time_based_on_demand_satisfaction_tool = Tool.from_function(
        name="electricity_recovery_time_based_on_demand_satisfaction",
        func=electricity_recovery_time_based_on_demand_satisfaction,
        description="This tool determines the electricity recovery time based on demand satisfaction. It reads the simulated electricity demand and consumption time series using the file path in Global_Data.json. It writes the recovery threshold and the first time step from which demand satisfaction remains above that threshold through the end of the simulation to electricity_recovery_time_based_on_demand_satisfaction.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["service_recovery_simulator_based_on_iReCoDeS"], "outputs": ["electricity_recovery_time_based_on_demand_satisfaction"],
                  "input_files": ["service_recovery_simulator_based_on_iReCoDeS.json"], "output_files": ["electricity_recovery_time_based_on_demand_satisfaction.json"]},
    )

    communication_recovery_time_based_on_demand_satisfaction_tool = Tool.from_function(
        name="communication_recovery_time_based_on_demand_satisfaction",
        func=communication_recovery_time_based_on_demand_satisfaction,
        description="This tool determines the high-level communication recovery time based on demand satisfaction. It reads the simulated high-level communication demand and consumption time series using the file path in Global_Data.json. It writes the recovery threshold and the first time step from which demand satisfaction remains above that threshold through the end of the simulation to communication_recovery_time_based_on_demand_satisfaction.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["service_recovery_simulator_based_on_iReCoDeS"], "outputs": ["communication_recovery_time_based_on_demand_satisfaction"],
                  "input_files": ["service_recovery_simulator_based_on_iReCoDeS.json"], "output_files": ["communication_recovery_time_based_on_demand_satisfaction.json"]},
    )

    damaged_generator_and_line_extractor_tool = Tool.from_function(
        name="damaged_generator_and_line_extractor",
        func=damaged_generator_and_line_extractor,
        description="This tool identifies damaged generators and transmission lines eligible for repair. It reads the MATPOWER network data and equipment damage flags using the file path in Global_Data.json. It writes the equipment types, identifiers, and initial availability to damaged_generator_and_line_extractor.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["power_grid_case"], "outputs": ["damaged_generator_and_line_extractor"],
                  "input_files": ["case5_restoration.m"], "output_files": ["damaged_generator_and_line_extractor.json"]},
    )

    pre_repair_served_load_assessment_based_on_DC_power_flow_tool = Tool.from_function(
        name="pre_repair_served_load_assessment_based_on_DC_power_flow",
        func=pre_repair_served_load_assessment_based_on_DC_power_flow,
        description="This tool determines the maximum load served before repairs using DC power flow. It reads the MATPOWER network data and the list of damaged generators and transmission lines using the file paths in Global_Data.json. It writes the maximum served load, the load served at each bus, the generator outputs, the line flows, and the bus voltage angles to pre_repair_served_load_assessment_based_on_DC_power_flow.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["power_grid_case", "damaged_generator_and_line_extractor"], "outputs": ["pre_repair_served_load_assessment_based_on_DC_power_flow"],
                  "input_files": ["case5_restoration.m", "damaged_generator_and_line_extractor.json"], "output_files": ["pre_repair_served_load_assessment_based_on_DC_power_flow.json"]},
    )

    power_grid_recovery_plan_based_on_time_weighted_served_load_tool = Tool.from_function(
        name="power_grid_recovery_plan_based_on_time_weighted_served_load",
        func=power_grid_recovery_plan_based_on_time_weighted_served_load,
        description="This tool determines a two-period recovery plan for the power network by maximizing time-weighted served load under repair limits and DC power flow constraints. It reads the MATPOWER network data and the list of damaged generators and transmission lines using the file paths in Global_Data.json. It writes the repair schedule, dispatch, served loads, and time-weighted objective value to power_grid_recovery_plan_based_on_time_weighted_served_load.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["power_grid_case", "damaged_generator_and_line_extractor"], "outputs": ["power_grid_recovery_plan_based_on_time_weighted_served_load"],
                  "input_files": ["case5_restoration.m", "damaged_generator_and_line_extractor.json"], "output_files": ["power_grid_recovery_plan_based_on_time_weighted_served_load.json"]},
    )

    power_grid_recovery_plan_verifier_based_on_DC_power_flow_tool = Tool.from_function(
        name="power_grid_recovery_plan_verifier_based_on_DC_power_flow",
        func=power_grid_recovery_plan_verifier_based_on_DC_power_flow,
        description="This tool verifies a power network recovery plan against the repair limits, nodal power balance, and equipment limits. It reads the MATPOWER network data, the pre-repair dispatch, and the proposed recovery plan using the file paths in Global_Data.json. It writes the feasibility of the plan, the verified served loads, and the recalculated objective value to power_grid_recovery_plan_verifier_based_on_DC_power_flow.json and records the file path in Global_Data.json.",
        metadata={"inputs": ["power_grid_case", "pre_repair_served_load_assessment_based_on_DC_power_flow", "power_grid_recovery_plan_based_on_time_weighted_served_load"], "outputs": ["power_grid_recovery_plan_verifier_based_on_DC_power_flow"],
                  "input_files": ["case5_restoration.m", "pre_repair_served_load_assessment_based_on_DC_power_flow.json", "power_grid_recovery_plan_based_on_time_weighted_served_load.json"], "output_files": ["power_grid_recovery_plan_verifier_based_on_DC_power_flow.json"]},
    )

    all_tools = [
        shapefile_network_converter_tool,
        network_generator_for_interdependent_critical_infrastructures_tool,
        network_generator_for_resource_constrained_interdependent_critical_infrastructures_tool,
        real_time_rainfall_event_extractor_tool,
        ten_year_rainfall_event_extractor_tool,
        fifty_year_rainfall_event_extractor_tool,
        one_hundred_year_rainfall_event_extractor_tool,
        failure_node_extractor_for_HECRAS_simulations_under_real_time_rainfall_event_tool,
        failure_node_extractor_for_HECRAS_simulations_under_ten_year_rainfall_event_tool,
        failure_node_extractor_for_HECRAS_simulations_under_fifty_year_rainfall_event_tool,
        failure_node_extractor_for_HECRAS_simulations_under_one_hundred_year_rainfall_event_tool,
        cascade_failure_simulator_based_on_Load_Capacity_model_with_uniform_load_redistribution_tool,
        cascade_failure_simulator_based_on_Load_Capacity_model_with_proportional_load_redistribution_tool,
        cascade_failure_simulator_based_on_Load_Capacity_model_with_nearest_neighbour_load_redistribution_tool,
        cascade_failure_simulator_based_on_Monte_Carlo_model_tool,
        cascade_failure_simulator_based_on_Motter_Lai_model_tool,
        post_disaster_assessment_based_on_average_path_length_tool,
        post_disaster_assessment_based_on_connectivity_tool,
        post_disaster_assessment_based_on_diameter_tool,
        post_disaster_assessment_based_on_global_network_efficiency_tool,
        post_disaster_assessment_based_on_node_accessibility_tool,
        during_recovery_assessment_of_betweenness_based_recovery_order_tool,
        during_recovery_assessment_of_node_degree_based_recovery_order_tool,
        during_recovery_assessment_of_propagation_ranges_based_recovery_order_tool,
        during_recovery_assessment_of_GA_derived_GSCC_based_recovery_order_tool,
        during_recovery_assessment_of_SA_derived_GSCC_based_recovery_order_tool,
        during_recovery_assessment_of_GA_derived_population_based_recovery_order_tool,
        during_recovery_assessment_of_SA_derived_population_based_recovery_order_tool,
        during_recovery_assessment_of_tabu_derived_population_based_recovery_order_tool,
        recovery_order_determined_based_on_betweenness_tool,
        recovery_order_determined_based_on_node_degree_tool,
        recovery_order_determined_based_on_propagation_ranges_tool,
        recovery_order_determined_based_on_GSCC_by_GA_tool,
        recovery_order_determined_based_on_GSCC_by_SA_tool,
        recovery_order_determined_based_on_population_by_GA_tool,
        recovery_order_determined_based_on_population_by_SA_tool,
        recovery_order_determined_based_on_population_by_tabu_search_tool,
        recovery_plan_determined_based_on_WCC_by_GA_tool,
        recovery_plan_determined_based_on_population_by_GA_tool,
        recovery_plan_determined_based_on_clustering_coefficient_tool,
        recovery_plan_determined_under_resource_constraints_tool,
        recovery_plan_determined_under_cost_constraints_tool,
        inundation_depth_extractor_for_roads_and_water_pipes_tool,
        road_failure_extractor_based_on_inundation_depth_tool,
        water_pipe_failure_extractor_based_on_inundation_depth_tool,
        initial_flood_failure_assessment_for_roads_and_water_pipes_tool,
        service_recovery_simulator_based_on_iReCoDeS_tool,
        electricity_and_water_service_loss_based_on_unmet_demand_tool,
        electricity_recovery_time_based_on_demand_satisfaction_tool,
        communication_recovery_time_based_on_demand_satisfaction_tool,
        damaged_generator_and_line_extractor_tool,
        pre_repair_served_load_assessment_based_on_DC_power_flow_tool,
        power_grid_recovery_plan_based_on_time_weighted_served_load_tool,
        power_grid_recovery_plan_verifier_based_on_DC_power_flow_tool,
    ]
    return all_tools
