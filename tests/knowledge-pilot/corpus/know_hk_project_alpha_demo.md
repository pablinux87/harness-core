---
id: know_acme_project_alpha_demo
type: project
status: active
organization: ACME
client: VIRTUCON
project: Project_Alpha
environment: prod
confidence: high
source: system
authority: authoritative
created: 2026-09-08
updated: 2026-09-08
tags: [project, VIRTUCON, kubernetes, cicd, demo]
related:
  - "[[know_acme_repo_alpha_demo]]"
index:
  keyword: true
  semantic: true
---

# Project Alpha (VIRTUCON demo)

Synthetic project under client VIRTUCON.

Repository: repo-alpha.
Application runtime server: **Tomcat 10** on host `alpha-app-demo-01`.
CI/CD: Jenkins pipeline `hk-alpha-deploy-demo`.
Orchestration: Kubernetes cluster `hk-k8s-demo`.
Environment: production (demo).
