#!/usr/bin/env python3
"""Create a kubeconfig that logs in as the agent for 10 minutes.

    ./scripts/agent_login.py
    kubectl --kubeconfig ~/.kube/agent.config get pods -n podinfo-helm

You run this with your own admin access. The agent only gets the file it writes.
"""

import json
import os
import subprocess
from pathlib import Path

OUTPUT = Path.home() / ".kube" / "agent.config"


def kubectl(*args):
    return subprocess.run(
        ["kubectl", *args], check=True, stdout=subprocess.PIPE, text=True
    ).stdout


# --raw includes the cluster's CA certificate. Only the cluster's address and CA
# are copied. Your admin certificate must never end up in the agent's file.
admin = json.loads(kubectl("config", "view", "--raw", "--minify", "-o", "json"))
cluster = admin["clusters"][0]["cluster"]

# 10 minutes is the shortest lifetime Kubernetes allows.
token = kubectl("create", "token", "agent", "-n", "ai-agent", "--duration=10m").strip()

config = {
    "apiVersion": "v1",
    "kind": "Config",
    "clusters": [{"name": "homelab", "cluster": cluster}],
    "users": [{"name": "agent", "user": {"token": token}}],
    "contexts": [{"name": "agent", "context": {"cluster": "homelab", "user": "agent"}}],
    "current-context": "agent",
}

# Create the file readable only by you, before anything is written to it.
OUTPUT.unlink(missing_ok=True)
with open(os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
    json.dump(config, file)

print(f"Wrote {OUTPUT}. It stops working in 10 minutes.")
