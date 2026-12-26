#!/usr/bin/env python3

import subprocess


def run(command):
    print(f"$ {' '.join(command)}")
    subprocess.run(command, check=True)


def flux_installed():
    result = subprocess.run(
        ["kubectl", "get", "namespace", "flux-system"],
        capture_output=True,
    )
    return result.returncode == 0


run(["kubectl", "get", "nodes", "-o", "wide"])
run(["kubectl", "get", "pods", "-A"])

if flux_installed():
    run(["flux", "get", "all", "-A"])
else:
    print("Flux is not installed")