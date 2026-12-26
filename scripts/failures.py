#!/usr/bin/env python3
"""Break a test copy of podinfo in five known ways.

    ./scripts/failures.py list
    ./scripts/failures.py start bad-image    # break it, wait for the symptom
    ./scripts/failures.py stop               # delete the test copy

Everything runs in its own namespace. Flux and the real podinfo are not touched.
"""

import argparse
import copy
import json
import subprocess
import sys
import time

DEFAULT_NAMESPACE = "podinfo-test"
# stop() only deletes namespaces carrying this label.
OWNER_LABEL = ("app.kubernetes.io/managed-by", "homelab-scripts")
TIMEOUT_SECONDS = 120

# The healthy starting point. Each failure below changes one thing in a copy.
CONTAINER = {
    "name": "podinfo",
    "image": "ghcr.io/stefanprodan/podinfo:6.13.0",
    "command": ["./podinfo", "--port=9898", "--level=info"],
    "ports": [{"name": "http", "containerPort": 9898}],
    "readinessProbe": {"httpGet": {"path": "/readyz", "port": 9898}, "periodSeconds": 5},
    "resources": {
        "requests": {"cpu": "10m", "memory": "16Mi"},
        "limits": {"memory": "64Mi"},
    },
}
SERVICE_PORT = {"name": "http", "port": 9898, "targetPort": 9898}


# --- The failures -----------------------------------------------------------


def healthy(container, port):
    """Nothing changed. A control, to show the test copy itself works."""


def bad_image(container, port):
    """The image tag doesn't exist, so the image can't be pulled."""
    container["image"] = "ghcr.io/stefanprodan/podinfo:6.1.30"


def crash_loop(container, port):
    """A timeout has no unit (30, not 30s), so the app exits at startup."""
    container["command"].append("--http-server-timeout=30")


def out_of_memory(container, port):
    """The memory limit is lower than the app needs, so the kernel kills it."""
    container["resources"] = {
        "requests": {"cpu": "10m", "memory": "10Mi"},
        "limits": {"memory": "10Mi"},
    }


def wrong_port(container, port):
    """The Service sends traffic to 9889, but the app listens on 9898."""
    port["targetPort"] = 9889


def missing_config(container, port):
    """The container needs a ConfigMap that was never created."""
    container["env"] = [
        {
            "name": "PODINFO_UI_MESSAGE",
            "valueFrom": {"configMapKeyRef": {"name": "podinfo-config", "key": "message"}},
        }
    ]


# name: (function that breaks it, symptom that proves it broke as intended)
SCENARIOS = {
    "healthy": (healthy, "Serving"),
    "bad-image": (bad_image, "ImagePullBackOff"),
    "crash-loop": (crash_loop, "CrashLoopBackOff"),
    "out-of-memory": (out_of_memory, "OOMKilled"),
    "wrong-port": (wrong_port, "RunningButUnreachable"),
    "missing-config": (missing_config, "CreateContainerConfigError"),
}


def build(name, namespace):
    """Return the cluster objects for one scenario."""
    container, port = copy.deepcopy(CONTAINER), copy.deepcopy(SERVICE_PORT)
    SCENARIOS[name][0](container, port)

    # The scenario name is deliberately left out of the cluster objects,
    # otherwise the agent could read the answer instead of working it out.
    labels = {"app": "podinfo"}
    meta = {"name": "podinfo", "namespace": namespace, "labels": labels}
    items = [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": namespace, "labels": dict([OWNER_LABEL])},
        },
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": meta,
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": labels},
                "template": {
                    "metadata": {"labels": labels},
                    "spec": {"terminationGracePeriodSeconds": 5, "containers": [container]},
                },
            },
        },
        {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": meta,
            "spec": {"selector": labels, "ports": [port]},
        },
        # Lets the agent read this namespace. The role is in access/agent/role.yaml.
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": {"name": "agent-read-only", "namespace": namespace},
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": "agent-read-only",
            },
            "subjects": [
                {"kind": "ServiceAccount", "name": "agent", "namespace": "ai-agent"}
            ],
        },
    ]
    return {"apiVersion": "v1", "kind": "List", "items": items}


# --- Talking to the cluster -------------------------------------------------


def kubectl(*args, stdin=None, check=True):
    result = subprocess.run(
        ["kubectl", "--request-timeout=15s", *args],
        input=stdin,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        sys.exit(f"kubectl {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result


def stop(namespace):
    """Delete the test namespace, but only if this script created it."""
    found = kubectl("get", "namespace", namespace, "--ignore-not-found", "-o", "json").stdout
    if not found.strip():
        return False
    key, value = OWNER_LABEL
    if json.loads(found)["metadata"].get("labels", {}).get(key) != value:
        sys.exit(f"Refusing to delete '{namespace}': this script didn't create it.")
    # A longer request timeout, because this waits until the namespace is gone.
    kubectl("delete", "namespace", namespace, "--request-timeout=90s", "--timeout=90s")
    return True


def symptom(namespace):
    """Describe what is wrong with the test copy right now."""
    pods = json.loads(kubectl("get", "pods", "-n", namespace, "-o", "json").stdout)["items"]
    if not pods or not pods[0]["status"].get("containerStatuses"):
        return "Pending"
    status = pods[0]["status"]["containerStatuses"][0]

    # An out-of-memory kill also ends in CrashLoopBackOff, so check for it first.
    for state in (status["state"], status.get("lastState", {})):
        if state.get("terminated", {}).get("reason") == "OOMKilled":
            return "OOMKilled"
    if "waiting" in status["state"]:
        return status["state"]["waiting"]["reason"]
    if not status["ready"]:
        return "NotReady"

    # The pod is fine, so check whether traffic reaches it through the Service.
    url = f"/api/v1/namespaces/{namespace}/services/podinfo:9898/proxy/healthz"
    reachable = kubectl("get", "--raw", url, check=False).returncode == 0
    return "Serving" if reachable else "RunningButUnreachable"


def start(name, namespace):
    expected = SCENARIOS[name][1]
    if stop(namespace):
        print("Removed the previous test copy.")
    kubectl("apply", "-f", "-", stdin=json.dumps(build(name, namespace)))
    print(f"Started '{name}' in {namespace}. Waiting for: {expected}")

    began, matches, current = time.monotonic(), 0, "Pending"
    while time.monotonic() - began < TIMEOUT_SECONDS:
        current = symptom(namespace)
        # Two matches in a row, so a brief blip during startup doesn't count.
        matches = matches + 1 if current == expected else 0
        if matches == 2:
            print(f"Confirmed: {current} after {time.monotonic() - began:.0f}s")
            return
        time.sleep(3)
    sys.exit(f"Not confirmed: expected {expected}, but got {current}")


def main():
    parser = argparse.ArgumentParser(description="Break a test copy of podinfo on purpose.")
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the scenarios")
    commands.add_parser("start", help="start one").add_argument("name", choices=SCENARIOS)
    commands.add_parser("stop", help="delete the test copy")
    args = parser.parse_args()

    if args.command == "list":
        for name, (function, expected) in SCENARIOS.items():
            print(f"{name:15} {expected:27} {function.__doc__}")
    elif args.command == "start":
        start(args.name, args.namespace)
    else:
        print("Removed." if stop(args.namespace) else "Nothing to remove.")


if __name__ == "__main__":
    main()
