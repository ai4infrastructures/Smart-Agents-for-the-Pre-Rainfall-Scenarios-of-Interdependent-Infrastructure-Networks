"""Serialized chain selection for TPP-ReAct and SCP-ReAct."""

import json
import re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter

import faiss
import numpy as np
from langchain_core.callbacks import BaseCallbackHandler


class CandidatePool:
    """Use one instance per paired TPP-ReAct and SCP-ReAct trial."""

    def __init__(self):
        self.task = None
        self.tools = None

    def check(self, question, references):
        names = frozenset(name for chain in references.values() for name in chain)
        if self.tools is None:
            self.task, self.tools = question, names
        elif question != self.task or names != self.tools:
            raise ValueError("Paired trials require the same task and candidate tool set.")


def select_tools(question, llm, chains, embeddings, available_inputs, *,
                 include_plan=False, eligible=None, tool_io=None, metrics=None,
                 candidate_pool=None):
    """TPP-ReAct receives the unordered tool set. SCP-ReAct also receives the selected chain."""
    metrics = metrics if metrics is not None else RunMetrics()
    chains = list(chains)
    state = PlanningState(chains, available_inputs, metrics, tool_io)
    with metrics.measure("retrieval"):
        references = retrieve_tool_chains(question, chains, state.contracts, embeddings, eligible=eligible)
        if candidate_pool is not None:
            candidate_pool.check(question, references)
    with metrics.measure("planning"):
        steps = select_tool_chain(question, llm, references, state)
    result = {"tool_set": sorted({step["id"] for step in steps})}
    if include_plan:
        result["plan"] = steps
    return {**result, **metrics.report()}


CHAIN_SELECTION_PROMPT = (
    "Select one of the serialized reference chains for the task. "
    "Compare the requested deliverables with each chain's tool descriptions, inputs, and outputs. "
    "The available_initial_inputs list contains the verified artifacts ready to use. "
    "Prefer a chain that can run from these inputs and covers all requested deliverables. "
    "If none does, select the closest executable chain. The selected sequence is used as written. "
    "If a previous selection has a validation error, select another candidate. "
    'Return only JSON with one field, "chain_id", containing the exact identifier '
    "of the selected reference chain.\n"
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


def retrieve_tool_chains(question, chains, tools, embeddings, *, eligible=None, top_k=7):
    """Rank eligible chains by Euclidean distance to the task description."""
    documents = {}
    references = {}
    for row in chains:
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


def validate_chain_selection(selection, references, contracts, available):
    if not isinstance(selection, dict) or set(selection) != {"chain_id"}:
        raise ValueError("Select one reference chain by returning only its chain_id.")
    chain_id = selection["chain_id"]
    if not isinstance(chain_id, str) or chain_id not in references:
        raise ValueError("The selected chain_id must match one retrieved reference chain.")
    names = references[chain_id]
    return chain_id, build_execution_steps(names, available, contracts)


def select_tool_chain(question, llm, references, state):
    names = sorted({name for chain in references.values() for name in chain})
    contracts = state.contracts
    catalog = {name: contracts[name] for name in names}
    inputs = {key for name in names for key in contracts[name]["inputs"]}
    available = state.available(inputs)
    payload = {"task": question, "tools": catalog, "reference_chains": references,
               "available_initial_inputs": sorted(available)}
    for attempt in range(2):
        response = llm.invoke(CHAIN_SELECTION_PROMPT + json.dumps(payload, ensure_ascii=False),
                              config={"callbacks": [state.metrics]})
        body = getattr(response, "content", response).strip()
        try:
            _, steps = validate_chain_selection(parse_planning_response(body), references, contracts, available)
            return steps
        except ValueError as error:
            if attempt:
                raise
            payload.update(previous_selection=body, validation_error=str(error))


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
    """Count LLM calls during chain selection, excluding embedding requests."""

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
