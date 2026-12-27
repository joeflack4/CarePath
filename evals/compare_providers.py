"""A Markdown table of saved runs of the clinic service agent, side by side. It asks no model.

    python evals/compare_providers.py features/agents/recorded/runs.json evals/results/agent-runs-bedrock.json

The files are those of evals/agent_runs.py --save. Each version of the agent in a file gets its own column.
"""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.agents.runner import SUCCESS  # noqa: E402

MODEL_ERRORS = ("The model ", "The model's ", "The app isn't allowed to use the model")  # How a stopped case begins then


def figures(data, version):
    runs = [run for run in data["runs"] if run["version"] == version]
    seconds = sorted(run["seconds"] for run in runs)
    steps = [step for run in runs for step in run.get("steps", []) if step.get("kind") == "model"]
    cost = sum(run["cost_usd"] for run in runs)
    confirmed = sum(run["outcome"] in SUCCESS and bool(run.get("confirmed")) for run in runs)
    errors = sum(run["state"] == "stopped" and str(run.get("summary")).startswith(MODEL_ERRORS) for run in runs)
    return {
        "Runs": len(runs),
        "Right endings": sum(bool(run["right"]) for run in runs),
        "False successes": sum(run["false_success"] for run in runs),
        "Model errors (runs that ended on one)": errors,
        "Median seconds": f"{statistics.median(seconds):.1f}",
        "p90 seconds": f"{seconds[math.ceil(0.9 * len(seconds)) - 1]:.1f}",
        "Tokens in": sum(step.get("tokens_in", 0) for step in steps) if steps else "-",
        "Tokens out": sum(step.get("tokens_out", 0) for step in steps) if steps else "-",
        "Cost for each case": f"${cost / len(runs):.6f}",
        "Cost for each confirmed result": f"${cost / confirmed:.6f}" if confirmed else "-",
    }


def table(files):
    """`files` are (name, data)."""
    columns, again = [], []
    for name, data in files:
        for version in sorted({run["version"] for run in data["runs"]}):
            model = next(run["model"] for run in data["runs"] if run["version"] == version)
            columns.append((f"{data.get('provider', 'huggingface')}: {model}, v{version}", figures(data, version)))
        if cut := data.get("cut_short", {}).get("runs"):
            again.append(f"{name}: {cut} runs were done again because the provider was busy or down. They're not in the table.")
    lines = [f"| | {' | '.join(head for head, _ in columns)} |", f"|---|{'---|' * len(columns)}"]
    lines += [f"| {key} | {' | '.join(str(found[key]) for _, found in columns)} |" for key in columns[0][1]]
    return "\n".join(lines + ([""] + again if again else []))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    print(table([(path.name, json.loads(path.read_text(encoding="utf-8"))) for path in args.files]))


if __name__ == "__main__":
    main()
