# Contribuir

Gracias por mirar el harness. Es chico a propósito: antes que agregar, se busca
que lo que ya está siga siendo verificable.

## Antes de tocar nada

```
python -m pip install -r requirements/harness.txt
python harness.py doctor          # debe dar "sin problemas"
bash core/healthcheck.sh          # 0 FAIL
bash adapters/mcp/tests/run_regression_battery.sh
```

Si la batería no está verde **antes** de tu cambio, no es tu cambio.

## Reglas del repo

- **Sin datos reales.** Ni nombres de clientes, proyectos u organizaciones, ni
  rutas personales, ni tokens. Para ejemplos: `ACME`, `NORTHWIND`, `GLOBEX`.
- **Todo test nuevo entra a la batería.** `core/setup/check-tests.py` falla si un
  `test_*.py` del repo no está en el gate; es intencional.
- **Idioma**: español rioplatense en docs y comentarios, igual que el resto.
- **Sin criptografía propia.** El vault usa `age`/`pyrage` y su formato.
- **Fail-open en hooks.** Un hook nunca debe romper la sesión del agente.

## Flujo

1. Abrí un issue o describí el cambio en el PR (qué, por qué, cómo se verifica).
2. Un cambio por PR. Si toca el contrato (formato de notas, registry, vault),
   incluí un ADR en `docs/adr/`.
3. Corré la batería y pegá el resumen en el PR.
4. Si el cambio afecta al instalador, verificá el camino documentado:
   `init` → `doctor` en un directorio limpio.

## Convenciones de código

- Python 3.10+ (el core corre en 3.12; el entrypoint soporta 3.10).
- Sin dependencias nuevas sin justificarlo: hoy son `pyyaml` y `pyrage`.
- Los módulos del core no deben importar adapters (dependencia en un solo
  sentido: `adapters` → `core`).
