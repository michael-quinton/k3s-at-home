# Project: AI on-call engineer for my k3s homelab

When an app breaks, an AI agent works out why and opens a pull request
with a fix. It can't change the cluster itself. I approve the PR, then
Flux applies it.

The goal is to show I can give an AI agent tightly limited access, then
attack my own setup to prove the limits hold. This is a public portfolio
project, and I'm open about where AI was used.

The task list is in PLAN.md. Read it at the start of each session and tell
me which step is next.

## Out of scope

Web UI, multiple agents, self-hosted models, real apps, real secrets, or
the agent changing the cluster directly.

## How to work with me

- I make the design decisions. Ask what I think before giving your view.
- I write the access rules, policies, CI and attack tests. Give hints and
  review them. Only write them if I explicitly ask.
- You can write supporting Python, but explain it so I can defend it.
- Challenge me when I'm wrong. Don't just agree.
- Work on one step at a time, and don't start the next stage unasked.
- Ask before changing the cluster or VMs, or committing or pushing.
- Never print secret values.
- Remind me to record key decisions and AI-written code in DECISIONS.md.
- Only tick a box in PLAN.md once we've checked it works.

## Setup

- Three Debian 12 VMs on libvirt: one master, two workers
- Terraform builds the VMs, Ansible installs k3s
- Flux watches `main` and applies `clusters/homelab`
- podinfo, in `apps/podinfo-helm`, is the only app
