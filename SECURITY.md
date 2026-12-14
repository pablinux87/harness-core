# Seguridad

## Alcance

Este repositorio es el **mecanismo** del harness: no contiene datos, notas,
secretos ni configuración de ninguna instalación. Los datos viven en cada
instalación (`knowledge/`, `memory/`, `vault/`, `config/site.env`), que no se
versionan aquí.

## Cómo reportar una vulnerabilidad

No abras un issue público. Escribí a **pablinux87@users.noreply.github.com** con:

- versión o commit afectado,
- pasos para reproducir,
- impacto que estimás (lectura de datos, ejecución, denegación).

Respondemos lo antes posible y coordinamos la divulgación después del arreglo.

## Modelo de seguridad (resumen)

- **Secretos cifrados con age** (`pyrage` o el binario `age`). La identidad
  privada vive fuera del repo, con permisos `600`, y nunca se versiona
  (ADR-0001).
- **Nada de criptografía propia**: se usa el formato `age` tal cual.
- **Hooks fail-open**: un hook nunca rompe la sesión del agente; ante error
  emite `{}` y sale 0.
- **Política de acciones** (`config/policy.yaml`): las operaciones de alto
  impacto requieren aprobación explícita.
- **CI bloqueante** para el contrato (gate de tests, instalación limpia,
  healthcheck) y para el escaneo de secretos.

## Lo que este repo no protege

- Una máquina comprometida con la identidad del vault descifrada: ahí no hay
  defensa posible desde el harness.
- Los `.age` son seguros de versionar, pero su confidencialidad depende de la
  identidad, no del repositorio.
