"""Knowledge graph-driven planning for KGP-ReAct and KGP-EFA."""

import json
import re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter

import faiss
import numpy as np
from langchain_core.callbacks import BaseCallbackHandler


def run_kgp(question, llm, graph, embeddings, available_inputs, *,
            eligible=None, tool_io=None, metrics=None):
    """Plan over the subgraph and authorize only the tools in the validated plan."""
    metrics = metrics if metrics is not None else RunMetrics()
    graph = list(graph)
    state = PlanningState(graph, available_inputs, metrics, tool_io)
    with metrics.measure("retrieval"):
        references = retrieve_tool_chains(question, graph, state.contracts, embeddings, eligible=eligible)
    with metrics.measure("planning"):
        result = generate_execution_plan(question, llm, references, state)
    return {**result, **metrics.report()}


def replan(question, llm, graph, available_inputs, references, feedback, completed, remaining, goals,
           *, tool_io=None, metrics=None):
    """Reuse the same retrieved references after EFA reports a blocked plan."""
    metrics = metrics if metrics is not None else RunMetrics()
    state = PlanningState(list(graph), available_inputs, metrics, tool_io)
    state.completed, state.remaining, state.goal_tools = set(completed), list(remaining), set(goals)
    with metrics.measure("replanning"):
        result = generate_execution_plan(question, llm, references, state, feedback)
    return {**result, **metrics.report()}


PLAN_PROMPT = (
    "Build a complete executable tool plan for the task. Use only tools in the candidate catalog. "
    "The candidate workflow evidence may cover different parts of the task. "
    "Use the declared inputs and outputs to order steps, reuse shared steps, and cover all deliverables. "
    "The available_initial_inputs list contains the verified artifacts ready to use. "
    "Start from verified inputs already supplied for the task. Skip upstream producers whose outputs "
    "are already available unless the task asks you to recompute or replace them. "
    "Include only the tools needed for the requested deliverables. "
    "If a previous plan has a validation error, return a corrected complete plan. "
    'Return only JSON with an ordered "tools" array and a "goals" array of the tool names '
    "that produce the final deliverables. Use exact tool names and list each tool once.\n"
)


def rank_by_euclidean_distance(query_vector, vectors, top_k):
    """Retrieve the nearest tool chains using an exact FAISS L2 index."""
    keys = sorted(vectors)  # Keep chain names as the tie-breaker.
    query = np.asarray(query_vector, dtype=np.float32)
    matrix = np.asarray([vectors[key] for key in keys], dtype=np.float32)
    if query.ndim != 1 or not query.size or matrix.shape != (len(keys), query.size):
        raise ValueError("Embedding dimensions differ.")
    if not np.isfinite(query).all() or not np.isfinite(matrix).all():
        raise ValueError("Embeddings must contain only finite values.")

    index = faiss.IndexFlatL2(query.size)
    index.add(matrix)
    # Squared L2 distances give the same ranking as Euclidean distances.
    _, indices = index.search(query[None, :], min(top_k, len(keys)))
    if (indices < 0).any():
        raise ValueError("FAISS did not return enough valid tool chains.")
    return [keys[i] for i in indices[0]]


def retrieve_tool_chains(question, graph, tools, embeddings, *, eligible=None, top_k=7):
    """Rank eligible chains by Euclidean distance to the task description."""
    documents = {}
    references = {}
    for row in graph:
        key, steps = row["chainName"], row["chainSteps"]
        names = [step["tool"] for step in steps]
        if not names or set(names) - tools.keys() or (eligible and not eligible(row)):
            continue
        references[key] = names
        documents[key] = f"{key}. " + ", and then ".join(names)
    if not documents or top_k < 1:
        raise ValueError("No eligible candidate chains.")
    vectors = dict(zip(documents, embeddings.embed_documents(list(documents.values())), strict=True))
    ranked = rank_by_euclidean_distance(embeddings.embed_query(question), vectors, top_k)
    return {key: references[key] for key in ranked}


def parse_planning_response(text):
    """Accept one JSON object, optionally fenced or followed by commentary."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as original:
        blocks = re.findall(r"```(?:json)?\s*(.*?)\s*```", text, re.I | re.S)
        if blocks:
            if len(blocks) != 1 or any(c in re.sub(r"```.*?```", "", text, flags=re.S) for c in "{}[]"):
                raise original
            return json.loads(blocks[0])
        if not text.startswith("{"):
            raise original
        value, end = json.JSONDecoder().raw_decode(text)
        rest = text[end:].strip()
        if not rest or any(c in rest for c in "{}[]") or rest.startswith((",", ":")):
            raise original
        return value


def build_execution_steps(names, available, contracts):
    produced = {}
    steps = []
    for name in names:
        spec = contracts[name]
        if missing := set(spec["inputs"]) - available - produced.keys():
            raise ValueError(f"Tool {name} has unresolved inputs: {sorted(missing)}.")
        step = {"id": name, "tool": f"{name}_tool", "input": "Global_Data.json",
                "needs": list(spec["inputs"]), "outputs": list(spec["outputs"]),
                "requires": list(dict.fromkeys(produced[key] for key in spec["inputs"] if key in produced))}
        steps.append(step)
        produced.update(dict.fromkeys(spec["outputs"], name))
    return steps


def build_tool_subgraph(references, catalog):
    """Merge selected graph chains while retaining their edge membership."""
    adjacency = {}
    for chain_id, tools in references.items():
        for order, pair in enumerate(zip(tools, tools[1:])):
            adjacency.setdefault(pair, []).append({"chain_id": chain_id, "order": order})
    edges = [
        {"source": first, "target": second, "relation": "NEXT_TOOL", "memberships": memberships}
        for (first, second), memberships in adjacency.items()
    ]
    artifacts = set()
    for tool, contract in catalog.items():
        for relation, keys in (("HAS_INPUT", contract["inputs"]), ("HAS_OUTPUT", contract["outputs"])):
            artifacts.update(keys)
            edges.extend({"source": tool, "target": key, "relation": relation} for key in keys)
    return {
        "candidate_chain_ids": list(references),
        "tool_nodes": list(catalog),
        "artifact_nodes": sorted(artifacts),
        "edges": edges,
    }


def validate_model_plan(plan, catalog, contracts, available, *, completed=()):
    if not isinstance(plan, dict):
        raise ValueError("The planning model must return a JSON object.")
    names, goals = plan.get("tools"), plan.get("goals")
    if isinstance(names, list) and names and all(isinstance(t, dict) for t in names):
        if any(set(t) - {"name", "inputs", "outputs"} for t in names):
            raise ValueError("Unexpected fields in a tool description.")
        names = [t.get("name") for t in names]
    for value in (names, goals):
        if (not isinstance(value, list) or any(not isinstance(name, str) for name in value)
                or len(set(value)) != len(value)):
            raise ValueError("A plan needs lists of unique tool and goal names.")
    if not goals or set(names) - catalog.keys() or set(goals) - (set(names) | set(completed)):
        raise ValueError("The plan uses tools outside the candidate set or omits its stated goals.")
    if set(names).intersection(completed):
        raise ValueError("The plan repeats a completed tool whose outputs are still valid.")
    return build_execution_steps(names, available, contracts), goals


def generate_execution_plan(question, llm, references, state, feedback=None):
    names = sorted({name for chain in references.values() for name in chain})
    contracts = state.contracts
    catalog = {name: contracts[name] for name in names}
    inputs = {key for name in names for key in contracts[name]["inputs"]}
    payload = {"task": question, "tools": catalog, "tool_subgraph": build_tool_subgraph(references, catalog)}
    guide = PLAN_PROMPT
    completed = set()
    if feedback is not None:
        available = state.available()
        completed = {name for name in state.completed if contracts[name]["outputs"]
                     and set(contracts[name]["outputs"]) <= available}
        payload.update(execution_feedback=feedback, completed_tools=sorted(completed),
                       remaining_plan=state.remaining, previous_goals=sorted(state.goal_tools))
        guide += (
            "Revise the remaining plan in light of the execution feedback. Check the goals against the "
            "original task and preserve its requested deliverables. Preserve usable artifacts and avoid "
            "retrying failed calls without a way to address the cause. List only remaining calls in tools. "
            "Goals can include a completed tool with valid outputs. If all goals are already satisfied, "
            "return an empty tools array and include the completed goal tools.\n"
        )
    else:
        available = state.available(inputs)
    payload["available_initial_inputs"] = sorted(available)
    for attempt in range(2):
        response = llm.invoke(guide + json.dumps(payload, ensure_ascii=False),
                              config={"callbacks": [state.metrics]})
        body = getattr(response, "content", response).strip()
        try:
            steps, goals = validate_model_plan(parse_planning_response(body), catalog, contracts,
                                               available, completed=completed)
            return {
                "tool_set": sorted(step["id"] for step in steps),
                "plan": steps, "goals": goals,
                "catalog": catalog, "references": references,
            }
        except ValueError as error:
            if attempt or feedback is not None:
                raise
            payload.update(previous_plan=body, validation_error=str(error))


def format_execution_plan(steps):
    """Each step ID is the callable name. The _tool suffix identifies the Python wrapper."""
    return "\n".join(
        f"{s['id']} | Tool {s['tool']} | Input {s['input']} | "
        f"Needs {json.dumps(s.get('needs', []))} | Outputs {json.dumps(s['outputs'])} | "
        f"Predecessors {json.dumps(s['requires'])}"
        for s in steps
    )


class PlanningState:
    def __init__(self, chains, available_inputs, metrics, tool_io):
        self.metrics = metrics
        self.inputs = available_inputs
        self.contracts = {}
        for row in chains:
            for step in row["chainSteps"]:
                name = step["tool"]
                if tool_io is not None and name not in tool_io:
                    continue
                info = {"description": step["step"]}
                for kind in ("input", "output"):
                    keys = step.get(kind + "_keys")
                    if keys is None:
                        keys = [Path(x).stem for x in step["step_" + kind] if x and x != "None"]
                    field = kind + "s"
                    if tool_io is not None and sorted(tool_io[name][field]) != sorted(keys):
                        raise ValueError(f"Inconsistent {field} for {name}.")
                    if name in self.contracts and self.contracts[name][field] != list(keys):
                        raise ValueError(f"Conflicting {field} for {name}.")
                    info[field] = list(keys)
                self.contracts[name] = info

    def available(self, keys=None):
        if callable(self.inputs):
            return self.inputs(keys)
        current = set(self.inputs)
        return current if keys is None else current.intersection(keys)


class RunMetrics(BaseCallbackHandler):
    """One callback per task. Embedding requests are separate from LLM calls."""

    def __init__(self):
        self.start = perf_counter()
        self.times = Counter()
        self.model_calls = 0
        self.tokens, self.reports = Counter(), Counter()

    @contextmanager
    def measure(self, stage):
        start = perf_counter()
        try:
            yield
        finally:
            self.times[stage] += perf_counter() - start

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
            "model_calls": self.model_calls,
            "token_usage": dict(self.tokens) or None, "token_reported_calls": dict(self.reports),
        }
