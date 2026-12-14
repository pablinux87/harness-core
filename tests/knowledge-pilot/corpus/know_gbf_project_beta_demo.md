---
id: know_northwind_project_beta_demo
type: project
status: active
organization: ACME
client: NORTHWIND
project: Project_Beta
environment: prod
confidence: high
source: system
authority: authoritative
created: 2026-09-08
updated: 2026-09-08
tags: [project, NORTHWIND, kubernetes, cicd, demo]
related:
  - "[[know_northwind_repo_beta_demo]]"
index:
  keyword: true
  semantic: true
---

# Project Beta (NORTHWIND demo)

Synthetic project under client NORTHWIND.

Repository: repo-beta.
Application runtime server: **WildFly 27** on host `beta-app-demo-01`.
CI/CD: Jenkins pipeline `gbf-beta-deploy-demo`.
Orchestration: Kubernetes cluster `gbf-k8s-demo`.
Environment: production (demo).
