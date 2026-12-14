---
id: mem_YYYYMMDD_NNN
type: semantic                  # core | semantic | episodic | candidate | secret_reference
scope: GLOBAL                   # GLOBAL | OPERATOR | WORK | PROJECT (hint, no gate)
status: proposed                # confirmed | inferred | proposed | obsolete | invalidated
confidence: medium              # low | medium | high
source: conversation            # conversation | user_explicit | project_file | system | agent_inference | external_source
project:                        # slug de nivel 2 o _org; omitir si no aplica
created: <YYYY-MM-DD>
updated: <YYYY-MM-DD>
supersedes:                     # id del registro que este reemplaza
superseded_by:                  # id del registro que reemplaza a este (lo pone el corrector)
content_fingerprint:            # derivado: core/memory/fingerprints.py --apply
tags: []
related: []
---
<Qué se aprendió, en una o dos frases. Preferencia, corrección o patrón de trabajo.
Si nace de una tarea puntual, declarar COTO / BORDE / ORIGEN (ver KNOWLEDGE/SHARED).>
