---
id: know_acme_procedure_deploy_demo
type: procedure
status: active
organization: ACME
client: VIRTUCON
project: Project_Alpha
repository: repo-alpha
environment: prod
confidence: high
source: system
authority: authoritative
created: 2026-09-08
updated: 2026-09-08
tags: [procedure, deploy, jenkins, kubernetes, demo]
index:
  keyword: true
  semantic: true
---

# Procedure — Deploy Project Alpha (demo)

1. Trigger Jenkins pipeline `hk-alpha-deploy-demo`.
2. Build image from `repo-alpha`.
3. Apply Kubernetes manifests to cluster `hk-k8s-demo`.
4. Verify Tomcat 10 health on `alpha-app-demo-01`.

Production environment only (synthetic).
