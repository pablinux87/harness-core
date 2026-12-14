---
id: know_acme_shared_azure_demo
type: resource
status: active
organization: ACME
client: VIRTUCON
shared: true
resource_kind: shared_service
cloud_provider: azure
cloud_tenant_ref: tenant-VIRTUCON-demo
cloud_subscription_ref: subscription-VIRTUCON-prod-demo
environment: prod
confidence: high
source: system
authority: authoritative
created: 2026-09-08
updated: 2026-09-08
tags: [shared, azure, tenant, subscription, demo]
index:
  keyword: true
  semantic: true
---

# Shared resource — Azure Tenant H (VIRTUCON demo)

Client-wide shared Azure context for VIRTUCON (synthetic).

- cloud_provider: azure
- cloud_tenant_ref: tenant-VIRTUCON-demo
- cloud_subscription_ref: subscription-VIRTUCON-prod-demo

Projects using this shared tenant: Project Alpha.
CI/CD and Kubernetes workloads for VIRTUCON attach to this subscription in the demo model.
