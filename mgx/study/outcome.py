"""OmniQuery-paper winner rule over UPA, then UPC."""


def rule_outcome(graph: dict, baseline: dict) -> str:
    if graph["upa"] <= 2 and baseline["upa"] <= 2:
        return "both_bad"
    for key in ("upa", "upc"):
        if graph[key] != baseline[key]:
            return "graph" if graph[key] > baseline[key] else "baseline"
    return "tie"
