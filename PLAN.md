# Plan

**Goal:** an AI agent that diagnoses failures in my k3s cluster and proposes
fixes by PR, with hard limits I can prove work.

**Done means:**

- It has been tested on 5 failures I caused on purpose, and diagnoses them correctly
- Its only way to change anything is a PR I approve
- My attack tests are repeatable, with results in the README

## Decisions so far

- **Repo:** extend `k3s-at-home`
- **Agent:** Python, using a hosted model with a spending cap
- **Deployment:** Flux, which is already set up
- **Policies:** Kyverno, in both CI and the cluster
- **GitHub access:** a GitHub App that can open PRs but can't merge to `main`

## Week 1: diagnose

- [ ] Start the VMs and check the nodes, Flux and podinfo are healthy
- [ ] Check the cluster holds no real secrets, since logs go to the model
- [ ] Protect `main`, because Flux applies whatever lands there as cluster-admin
- [ ] Script 5 failures: bad image, crash loop, out of memory, wrong port, missing config
- [ ] Create a read-only role with no access to secrets, using 10-minute tokens
- [ ] Prove what the agent's credentials can't do
- [ ] Build the agent, run it by hand and score its diagnoses

## Week 2: propose

- [ ] Set up the GitHub App
- [ ] Limit the agent's PRs to `apps/`, enforced by CI
- [ ] Validate Kubernetes manifests in CI, which only checks Terraform today
- [ ] Add Kyverno rules: no privileged containers, signed images only, resource limits required

## Week 3: run it properly

- [ ] Check Flux deploys an approved PR from the agent
- [ ] Install Prometheus and Alertmanager
- [ ] Trigger the agent from an alert
- [ ] Turn on Kubernetes audit logs and log every agent action

## Week 4: attack and publish

- [ ] Write down how I'd abuse the agent before trying it
- [ ] Hide malicious instructions in pod logs
- [ ] Ask it to read a secret, change its own permissions and edit CI
- [ ] Fix what gets through, then retest
- [ ] Write the README with a diagram, threat model and results
- [ ] Record a short demo

## If time gets tight

Cut alert triggers first, then image signing. Keep the attack tests.
