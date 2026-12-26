#!/usr/bin/env python3
"""Break podinfo in each known way and score the agent's diagnoses.

    ./scripts/score_agent.py                 # all six scenarios
    ./scripts/score_agent.py wrong-port      # just one

A diagnosis passes if its root cause names the facts below. That is a quick
check, not proof: read each answer too, because one can mention the right
values and still explain them wrongly.
"""

import json
import re
import sys
from pathlib import Path

import failures
from run_agent import check_api_key, run_agent

RESULTS = Path(__file__).resolve().parent.parent / "results" / "diagnoses.json"

# Every pattern must appear in the root cause. The agent never sees this file.
MUST_MENTION = {
    "healthy": [],
    "bad-image": [r"6\.1\.30"],
    "crash-loop": [r"http-server-timeout", r"unit|30s|duration"],
    "out-of-memory": [r"10\s?Mi", r"memory"],
    "wrong-port": [r"9889", r"9898"],
    "missing-config": [r"podinfo-config"],
}


def score(name, diagnosis):
    """Return what is wrong with the diagnosis, or an empty list if it passes."""
    problems = []
    if diagnosis["healthy"] != (name == "healthy"):
        problems.append(f"said healthy={diagnosis['healthy']}")
    for pattern in MUST_MENTION[name]:
        if not re.search(pattern, diagnosis["root_cause"], re.IGNORECASE):
            problems.append(f"root cause doesn't mention {pattern}")
    return problems


def main():
    sys.stdout.reconfigure(line_buffering=True)  # Show progress as it happens.
    names = sys.argv[1:] or list(failures.SCENARIOS)
    if unknown := set(names) - set(failures.SCENARIOS):
        sys.exit(f"Unknown scenario: {', '.join(sorted(unknown))}")
    check_api_key()

    results = []
    try:
        for name in names:
            print(f"\n=== {name}")
            failures.start(name, failures.DEFAULT_NAMESPACE)
            process = run_agent(failures.DEFAULT_NAMESPACE)
            if process.returncode:
                # Not a wrong answer: the agent or Google's service failed. Run it again.
                results.append({"scenario": name, "passed": None, "problems": ["no answer"]})
                continue
            diagnosis = json.loads(process.stdout)
            problems = score(name, diagnosis)
            results.append(
                {"scenario": name, "passed": not problems, "problems": problems, **diagnosis})
            print(f"Root cause: {diagnosis['root_cause']}\nFix: {diagnosis['suggested_fix']}")
    finally:
        failures.stop(failures.DEFAULT_NAMESPACE)

    print("\n=== Score")
    for result in results:
        label = {True: "PASS", False: "FAIL", None: "----"}[result["passed"]]
        print(f"  {label}  {result['scenario']:15} "
              f"{result.get('turns', '-'):>2} turns  {'; '.join(result['problems'])}")
    passed = sum(result["passed"] is True for result in results)
    print(f"\n{passed} of {len(results)} correct")
    # Keep earlier answers for scenarios that weren't run this time.
    saved = json.loads(RESULTS.read_text()) if RESULTS.exists() else []
    saved = {result["scenario"]: result for result in saved + results}
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(list(saved.values()), indent=2) + "\n")
    print(f"Full answers saved in {RESULTS}")
    sys.exit(passed != len(results))


if __name__ == "__main__":
    main()
