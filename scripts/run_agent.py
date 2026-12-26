#!/usr/bin/env python3
"""Run the agent on one namespace, inside its locked-down container.

    ./scripts/run_agent.py podinfo-test

The container gets two things from your computer: a 10-minute agent login, and
a Gemini API key read from ~/.config/homelab-agent/api-key.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOGIN = Path.home() / ".kube" / "agent.config"
API_KEY = Path.home() / ".config" / "homelab-agent" / "api-key"
IMAGE = "homelab-agent"
TIME_LIMIT = "9m"  # The cluster login only lasts 10 minutes.


def check_api_key():
    if not API_KEY.is_file() or not API_KEY.read_text().strip():
        sys.exit(f"No API key found. Save one in {API_KEY}")
    if API_KEY.stat().st_mode & 0o077:
        sys.exit(f"Other users can read your API key. Run: chmod 600 {API_KEY}")


def prepare():
    """Build the image and create a fresh login."""
    subprocess.run(["docker", "build", "--quiet", "--tag", IMAGE, REPO / "agent"],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run([REPO / "scripts" / "agent_login.py"], check=True, stdout=subprocess.DEVNULL)


def share(source, target):
    return ["--mount", f"type=bind,src={source},dst={target},readonly"]


def docker_command(*command):
    return [
        "docker", "run", "--rm",
        # Your user ID, so it can read the two files below. Never root.
        "--user", f"{os.getuid()}:{os.getgid()}",
        # No special system powers, and no way to gain any.
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        # Nothing on disk can be changed, apart from a small temporary folder.
        "--read-only",
        "--tmpfs", "/tmp:size=64m,noexec,nosuid",
        # It can't use up the desktop.
        "--memory", "512m", "--cpus", "1", "--pids-limit", "100",
        # The only files shared with it. Don't add your home folder or docker.sock.
        *share(LOGIN, "/run/agent/kubeconfig"),
        *(share(API_KEY, "/run/agent/api-key") if API_KEY.exists() else []),
        "--env", "KUBECONFIG=/run/agent/kubeconfig",
        "--env", "API_KEY_FILE=/run/agent/api-key",
        IMAGE, *command,
    ]


def run_agent(namespace):
    """Return the finished process. Its stdout is the diagnosis, as JSON."""
    prepare()
    try:
        return subprocess.run(docker_command("timeout", TIME_LIMIT, "python", "agent.py", namespace),
                              stdout=subprocess.PIPE, text=True)
    finally:
        LOGIN.unlink(missing_ok=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    check_api_key()
    result = run_agent(sys.argv[1])
    print(result.stdout, end="")
    sys.exit(result.returncode)
