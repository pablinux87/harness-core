---
id: know_northwind_shared_azure_demo
type: resource
status: active
organization: ACME
client: NORTHWIND
shared: true
resource_kind: shared_service
cloud_provider: azure
cloud_tenant_ref: tenant-northwind_note-demo
cloud_subscription_ref: subscription-northwind_note-prod-demo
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

# Shared resource — Azure Tenant G (NORTHWIND demo)

Client-wide shared Azure context for NORTHWIND (synthetic).

- cloud_provider: azure
- cloud_tenant_ref: tenant-northwind_note-demo
- cloud_subscription_ref: subscription-northwind_note-prod-demo

Projects using this shared tenant: Project Beta.
CI/CD and Kubernetes workloads for NORTHWIND attach to this subscription in the demo model.
