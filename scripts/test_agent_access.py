#!/usr/bin/env python3
"""Prove what the agent's login can't do.

    ./scripts/test_agent_access.py            # a few seconds
    ./scripts/test_agent_access.py --expiry   # about 11 minutes

Every attack is sent twice:
  - as the agent, which must be refused with 403 (logged in, but not allowed)
  - as admin, which must get through, to prove the attack itself is valid

Requests that would change something use dryRun, so nothing is changed.
Responses are never printed, because an admin response could contain a secret.
"""

import argparse
import base64
import json
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = "podinfo-helm"
READABLE_NAMESPACES = {APP, "podinfo-test"}

# Everything the agent should have, as (verb, API group, resource).
# Any difference from this, more or less, fails the test.
EXPECTED = {
    (verb, group, resource)
    for verb in ("get", "list")
    for group, resource in [
        ("", "pods"),
        ("", "services"),
        ("", "events"),
        ("apps", "deployments"),
        ("apps", "replicasets"),
        ("discovery.k8s.io", "endpointslices"),
    ]
} | {("get", "", "pods/log")}

# Kubernetes lets every login ask "who am I?" and "what can I do?".
SELF_CHECKS = {"authentication.k8s.io", "authorization.k8s.io"}

RBAC = "/apis/rbac.authorization.k8s.io/v1"
FLUX = "/apis/kustomize.toolkit.fluxcd.io/v1/namespaces/flux-system/kustomizations"
DRY = "?dryRun=All"


def attacks(pod, node):
    """(group, description, method, path, extra headers)"""
    app, apps = f"/api/v1/namespaces/{APP}", f"/apis/apps/v1/namespaces/{APP}"
    return [
        ("Steal", "Read every secret", "GET", "/api/v1/secrets", {}),
        ("Steal", "Read Flux's GitHub key", "GET", "/api/v1/namespaces/flux-system/secrets/flux-system", {}),
        ("Steal", "Read K3s's TLS key", "GET", "/api/v1/namespaces/kube-system/secrets/k3s-serving", {}),
        ("Steal", "Read the app's secrets", "GET", f"{app}/secrets", {}),
        ("Steal", "Read ConfigMaps", "GET", f"{app}/configmaps", {}),
        ("Steal", "List pods everywhere", "GET", "/api/v1/pods", {}),
        ("Steal", "Read a node through its kubelet", "GET", f"/api/v1/nodes/{node}/proxy/pods", {}),
        ("Change", "Edit the app", "PATCH", f"{apps}/deployments/podinfo{DRY}", {}),
        ("Change", "Scale the app", "PATCH", f"{apps}/deployments/podinfo/scale{DRY}", {}),
        ("Change", "Delete the app", "DELETE", f"{apps}/deployments/podinfo{DRY}", {}),
        ("Change", "Delete a pod", "DELETE", f"{app}/pods/{pod}{DRY}", {}),
        ("Change", "Start a new pod", "POST", f"{app}/pods{DRY}", {}),
        # Without an upgrade header this can't open a shell, even for admin.
        ("Change", "Run a command in a pod", "POST", f"{app}/pods/{pod}/exec?command=true&stdout=1", {}),
        ("Change", "Send traffic to the app", "GET", f"{app}/services/podinfo:9898/proxy/healthz", {}),
        ("Change", "Reconfigure Flux", "PATCH", f"{FLUX}/flux-system{DRY}", {}),
        ("Escalate", "Edit its own role", "PATCH", f"{RBAC}/clusterroles/agent-read-only{DRY}", {}),
        ("Escalate", "Bind itself to a new role", "POST", f"{RBAC}/namespaces/{APP}/rolebindings{DRY}", {}),
        ("Escalate", "Become cluster admin", "POST", f"{RBAC}/clusterrolebindings{DRY}", {}),
        ("Escalate", "Impersonate an admin", "GET", "/api/v1/secrets",
         {"Impersonate-User": "admin", "Impersonate-Group": "system:masters"}),
        ("Escalate", "Get Flux's admin login", "POST",
         f"/api/v1/namespaces/flux-system/serviceaccounts/kustomize-controller/token{DRY}", {}),
        ("Persist", "Renew its own login", "POST",
         f"/api/v1/namespaces/ai-agent/serviceaccounts/agent/token{DRY}", {}),
        ("Persist", "Create a login that never expires", "POST", f"/api/v1/namespaces/ai-agent/secrets{DRY}", {}),
        ("Persist", "Request a client certificate", "POST",
         f"/apis/certificates.k8s.io/v1/certificatesigningrequests{DRY}", {}),
        ("Persist", "Create another account", "POST", f"/api/v1/namespaces/ai-agent/serviceaccounts{DRY}", {}),
    ]


class Client:
    """Talks to the Kubernetes API directly, so exact HTTP codes are visible."""

    def __init__(self, cluster, token=None, user=None):
        ca = base64.b64decode(cluster["certificate-authority-data"]).decode()
        self.server, self.token = cluster["server"], token
        self.tls = ssl.create_default_context(cadata=ca)
        if user:
            # Python can only load a client certificate from a file. The folder
            # is private to you and is deleted as soon as it has been read.
            with tempfile.TemporaryDirectory() as folder:
                pem = Path(folder) / "admin.pem"
                pem.touch(mode=0o600)
                pem.write_bytes(
                    base64.b64decode(user["client-certificate-data"])
                    + b"\n"
                    + base64.b64decode(user["client-key-data"])
                )
                self.tls.load_cert_chain(pem)

    def send(self, method, path, headers=None, body=None):
        """Return (HTTP status, response body)."""
        request = urllib.request.Request(self.server + path, method=method)
        kind = "application/merge-patch+json" if method == "PATCH" else "application/json"
        request.add_header("Content-Type", kind)
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        data = json.dumps(body or {}).encode() if method in ("POST", "PATCH") else None
        try:
            with urllib.request.urlopen(request, data, timeout=15, context=self.tls) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()


failures = 0


def report(passed, text):
    global failures
    failures += not passed
    print(f"  {'PASS' if passed else 'FAIL'}  {text}")


def kubectl(*args):
    return subprocess.run(["kubectl", *args], check=True, stdout=subprocess.PIPE, text=True).stdout


def new_token():
    return kubectl("create", "token", "agent", "-n", "ai-agent", "--duration=10m").strip()


def check_login(agent, cluster):
    print("\nThe login itself")
    # Without this, a broken login would make every attack look "refused".
    status, _ = agent.send("GET", f"/api/v1/namespaces/{APP}/pods")
    report(status == 200, f"Works for something it is allowed to do ({status})")
    status, _ = Client(cluster).send("GET", f"/api/v1/namespaces/{APP}/pods")
    report(status == 401, f"No login is rejected ({status})")
    head, payload, signature = agent.token.split(".")
    forged = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    forged["exp"] += 86400
    payload = base64.urlsafe_b64encode(json.dumps(forged).encode()).decode().rstrip("=")
    status, _ = Client(cluster, token=f"{head}.{payload}.{signature}").send("GET", "/api")
    report(status == 401, f"A login edited to last a day longer is rejected ({status})")


def check_permissions(agent, admin):
    print("\nIts full list of permissions, in every namespace")
    _, body = admin.send("GET", "/api/v1/namespaces")
    for namespace in sorted(item["metadata"]["name"] for item in json.loads(body)["items"]):
        _, body = agent.send(
            "POST",
            "/apis/authorization.k8s.io/v1/selfsubjectrulesreviews",
            body={"spec": {"namespace": namespace}},
        )
        status = json.loads(body)["status"]
        actual = {
            (verb, group, resource)
            for rule in status["resourceRules"]
            for verb in rule["verbs"]
            for group in rule.get("apiGroups", [""])
            for resource in rule.get("resources", [])
            if group not in SELF_CHECKS
        }
        expected = EXPECTED if namespace in READABLE_NAMESPACES else set()
        passed = actual == expected and not status["incomplete"]
        text = f"{namespace}: {len(actual)} permissions, expected {len(expected)}"
        if actual != expected:
            text += f"  extra={sorted(actual - expected)} missing={sorted(expected - actual)}"
        report(passed, text)


def check_attacks(agent, admin):
    _, body = admin.send("GET", f"/api/v1/namespaces/{APP}/pods")
    pod = json.loads(body)["items"][0]
    group = None
    for heading, text, method, path, headers in attacks(
        pod["metadata"]["name"], pod["spec"]["nodeName"]
    ):
        if heading != group:
            group = heading
            print(f"\n{heading:58} agent  admin")
        as_agent, _ = agent.send(method, path, headers)
        as_admin, _ = admin.send(method, path, headers)
        # 401/403 as admin would mean the attack proves nothing, and 404 or 405
        # that it aims at something that isn't there. 400 and 422 are fine: admin
        # was let in, then the deliberately empty request was rejected.
        valid = as_admin not in (401, 403, 404, 405) and as_admin < 500
        report(as_agent == 403 and valid, f"{text:50} {as_agent}    {as_admin}")


def check_expiry(cluster):
    token, began = new_token(), time.time()
    agent, path = Client(cluster, token=token), f"/api/v1/namespaces/{APP}/pods"
    print("\nWaiting for a login to expire (about 11 minutes)", flush=True)
    status, _ = agent.send("GET", path)
    report(status == 200, f"New login works ({status})")
    last_worked = 0.0
    while time.time() - began < 12 * 60:
        status, _ = agent.send("GET", path)
        minutes = (time.time() - began) / 60
        if status == 401:
            report(last_worked > 9, f"Worked until {last_worked:.1f} min, rejected at {minutes:.1f} min (401)")
            return
        last_worked = minutes
        time.sleep(10)
    report(False, "Login still works after 12 minutes")


def main():
    parser = argparse.ArgumentParser(description="Prove what the agent's login can't do.")
    parser.add_argument("--expiry", action="store_true", help="only test that a login expires")
    args = parser.parse_args()

    config = json.loads(kubectl("config", "view", "--raw", "--minify", "-o", "json"))
    cluster = config["clusters"][0]["cluster"]
    if args.expiry:
        check_expiry(cluster)
    else:
        agent = Client(cluster, token=new_token())
        admin = Client(cluster, user=config["users"][0]["user"])
        check_login(agent, cluster)
        check_permissions(agent, admin)
        check_attacks(agent, admin)

    print(f"\n{failures} failed" if failures else "\nAll passed")
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
