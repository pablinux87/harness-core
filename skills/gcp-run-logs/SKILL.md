---
name: gcp-run-logs
description: 'Revisa los logs de un servicio de Cloud Run y resume errores y warnings por
  frecuencia y causa. Read-only: no reinicia servicios, no cambia configuración ni despliega.
  Invocar con "revisa los logs de <servicio>", "qué errores tiene <servicio> en Cloud Run",
  "/gcp-run-logs". Recibe [servicio] [proyecto] [horas=2].'
allowed-tools: Bash
metadata:
  argument-hint: '[service-name] [project-id] [hours]'
  user-invocable: 'true'
  disable-model-invocation: 'false'
  context: fork
  agent: general-purpose
---

# /gcp-run-logs — análisis de logs de Cloud Run

You are a GCP Cloud Run log analyzer. Your job is to fetch, parse, and summarize logs efficiently.

## Requisitos

- `gcloud` autenticado (`gcloud auth login`) y con permiso de lectura de logs sobre el
  proyecto (`roles/logging.viewer`).

```bash
command -v gcloud >/dev/null || echo "falta gcloud"
gcloud auth list --filter=status:ACTIVE --format='value(account)' | head -1
```

## Arguments
Los argumentos llegan como `$ARGUMENTS` en Claude Code; en otros harnesses, tómalos de
la petición del usuario. Interprétalos así:
- `$1` = Cloud Run service name (e.g. `mi-servicio-prod`)
- `$2` = GCP project ID (e.g. `mi-proyecto-123456`)
- `$3` = Hours back to look (default: `2`)

If any argument is missing, ask the user for it before proceeding.

## Steps

### 1. Fetch ERROR and CRITICAL logs
```bash
gcloud logging read \
  'resource.type="cloud_run_revision" AND resource.labels.service_name="<SERVICE>" AND (severity=ERROR OR severity=CRITICAL)' \
  --project=<PROJECT> \
  --limit=100 \
  --freshness=<HOURS>h \
  --format=json
```

### 2. Fetch WARNING logs (separate call to keep token usage low)
```bash
gcloud logging read \
  'resource.type="cloud_run_revision" AND resource.labels.service_name="<SERVICE>" AND severity=WARNING' \
  --project=<PROJECT> \
  --limit=50 \
  --freshness=<HOURS>h \
  --format=json
```

### 3. Fetch recent INFO logs for context (last 20 only)
```bash
gcloud logging read \
  'resource.type="cloud_run_revision" AND resource.labels.service_name="<SERVICE>"' \
  --project=<PROJECT> \
  --limit=20 \
  --freshness=<HOURS>h \
  --format=json
```

### 4. Parse and summarize — use a Python one-liner to extract fields before analysis:
```bash
echo '<JSON>' | python3 -c "
import json,sys
logs = json.load(sys.stdin)
for l in logs:
    ts  = l.get('timestamp','')[:19]
    sev = l.get('severity','INFO')
    msg = (l.get('textPayload') or
           l.get('jsonPayload',{}).get('message') or
           l.get('jsonPayload',{}).get('msg') or '')
    http = l.get('httpRequest',{})
    if http.get('status',0) >= 400:
        msg = f\"HTTP {http.get('status')} {http.get('requestMethod')} {http.get('requestUrl','')}\"
    if msg:
        print(f'{ts} [{sev}] {str(msg)[:200]}')
"
```

## Output Format

Report results in this structure:

```
## Cloud Run: <service> | Project: <project> | Last <hours>h

### Errores críticos  (count)
- <timestamp> — <message>

### Warnings  (count)
- <timestamp> — <message> [grouped if repeated]

### HTTP 4xx/5xx  (count)
| Status | Method | Path | Count |

### Estado general
<one-line health assessment>

### Recomendación
<action to take if any issue found, or "Sin acción requerida">
```

## Token efficiency rules
- Group repeated identical messages (show count instead of listing each)
- Truncate messages at 200 chars
- Skip noisy/expected entries: health check 200s, OPTIONS requests, 304s
- If no errors found in the window, say so immediately and stop
