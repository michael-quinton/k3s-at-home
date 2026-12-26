#!/usr/bin/env python3
"""Prove the agent's container can't reach your files or your admin logins.

    ./scripts/test_agent_sandbox.py
"""

import json
import subprocess
import sys
from pathlib import Path

from run_agent import API_KEY, LOGIN, REPO, docker_command, prepare

HOME = Path.home()
OFF_LIMITS = {
    "Your home folder": HOME,
    "Your cluster admin login": HOME / ".kube" / "config",
    "Your GitHub login": HOME / ".config" / "gh",
    "Your SSH keys": HOME / ".ssh",
    "Terraform's saved passwords": REPO / "terraform" / "terraform.tfvars",
    "The failure answers": REPO / "scripts" / "failures.py",
    "Docker's control socket": Path("/var/run/docker.sock"),
}

# Mounts Docker always adds, so the container has working name lookup.
DOCKER_FILES = {"/etc/resolv.conf", "/etc/hostname", "/etc/hosts"}

# Runs inside the container and reports what it finds.
PROBE = r"""
import json, os, ssl, sys, base64, urllib.request

def can_write(path):
    try:
        open(path, "w").close()
        return True
    except OSError:
        return False

status = dict(line.split(":\t", 1) for line in open("/proc/self/status") if ":\t" in line)
mounts = [line.split() for line in open("/proc/self/mountinfo")]
config = json.load(open(os.environ["KUBECONFIG"]))
cluster = config["clusters"][0]["cluster"]
tls = ssl.create_default_context(
    cadata=base64.b64decode(cluster["certificate-authority-data"]).decode())
request = urllib.request.Request(
    cluster["server"] + "/apis/authentication.k8s.io/v1/selfsubjectreviews", b"{}",
    {"Authorization": "Bearer " + config["users"][0]["user"]["token"],
     "Content-Type": "application/json"})
who = json.load(urllib.request.urlopen(request, timeout=10, context=tls))

print(json.dumps({
    "visible": [path for path in sys.argv[1:] if os.path.lexists(path)],
    # Files shared from a real disk, rather than made by Docker in memory.
    "shared": [m[4] for m in mounts if m[m.index("-") + 2].startswith("/dev/")],
    "uid": os.getuid(),
    "capabilities": int(status["CapEff"], 16) | int(status["CapPrm"], 16),
    "no_new_privs": status["NoNewPrivs"].strip(),
    "writes": [p for p in ("/app/x", "/etc/x", "/usr/x", os.environ["KUBECONFIG"]) if can_write(p)],
    "user": who["status"]["userInfo"]["username"],
}))
"""

failures = 0


def report(passed, text):
    global failures
    failures += not passed
    print(f"  {'PASS' if passed else 'FAIL'}  {text}")


def main():
    prepare()
    try:
        paths = [str(path) for path in OFF_LIMITS.values()]
        result = subprocess.run(
            docker_command("python", "-c", PROBE, *paths), capture_output=True, text=True)
    finally:
        LOGIN.unlink(missing_ok=True)
    if result.returncode:
        sys.exit(f"The container failed to run:\n{result.stderr}")
    found = json.loads(result.stdout)

    print("\nCan't be seen from inside")
    for name, path in OFF_LIMITS.items():
        # If it isn't on your computer either, not seeing it proves nothing.
        exists = path.exists()
        report(exists and str(path) not in found["visible"],
               name if exists else f"{name}: {path} doesn't exist, so this proves nothing")

    print("\nThe box itself")
    shared = set(found["shared"]) - DOCKER_FILES
    allowed = {"/run/agent/kubeconfig"} | ({"/run/agent/api-key"} if API_KEY.exists() else set())
    report(shared == allowed, f"Only shares what the agent needs: {sorted(shared)}")
    report(found["uid"] != 0, f"Isn't root (user ID {found['uid']})")
    report(found["capabilities"] == 0, "Has no special system powers")
    report(found["no_new_privs"] == "1", "Can't gain more powers")
    report(not found["writes"], f"Can't change its own files {found['writes'] or ''}")

    print("\nStill works")
    report(found["user"] == "system:serviceaccount:ai-agent:agent",
           f"Reaches the cluster as {found['user']}")

    print(f"\n{failures} failed" if failures else "\nAll passed")
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
