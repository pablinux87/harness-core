---
id: know_fix_006
type: troubleshooting
status: active
organization: CLIENT_23
client: CLIENT_13
project: Project_A
confidence: high
created: 2026-09-08
updated: 2026-09-08
tags:
  - CLIENT_20
  - troubleshooting
source: project_file
index:
  keyword: true
  semantic: true
---

# How we solved the CLIENT_20 migration problem

Root cause: Jakarta namespace mismatch with Tomcat 9.
Fix: rebuild Docker image on Tomcat 10 and update Jenkins pipeline.
