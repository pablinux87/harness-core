---
name: database-poy
description: Genera comandos SQL de PostgreSQL para crear usuarios y bases de datos por lote. Usar cuando el usuario pida crear múltiples bases con su usuario owner, sufijo _user y passwords alfanuméricas de 18 caracteres sin caracteres especiales.
---

# Database POY

## Objetivo

Estandarizar la generación de SQL para PostgreSQL en este patrón:

- Crear un usuario por base con sufijo `_user`.
- Usar password alfanumérica de exactamente 18 caracteres (sin símbolos).
- Crear la base de datos con `OWNER` igual al usuario creado.
- No incluir `ALTER DATABASE ... OWNER` si ya se define `OWNER` en `CREATE DATABASE`.

## Flujo

1. Recibir una lista de nombres de bases de datos.
2. Para cada base `mi_base`:
   - Usuario: `mi_base_user`
   - Password: cadena alfanumérica de 18 caracteres (A-Z, a-z, 0-9)
3. Entregar SQL en este formato:

```sql
CREATE USER mi_base_user WITH PASSWORD 'Ab12Cd34Ef56Gh78Ij';
CREATE DATABASE mi_base OWNER mi_base_user;
```

4. **Al finalizar la tarea**, después del bloque SQL, incluir siempre un listado para repartir credenciales al usuario final (ver sección [Formato para el usuario final](#formato-para-el-usuario-final)).

5. Si el usuario pregunta por `LOGIN`, aclarar:
   - `CREATE USER` en PostgreSQL ya implica `LOGIN`.
   - Solo con `CREATE ROLE` hay que agregar `LOGIN`.

## Reglas de salida

- Responder en espanol.
- Mantener el output claro y directo.
- No agregar statements extra (grants, alter owner, etc.) salvo que el usuario lo pida.
- Si se generan varias bases, agrupar por bloques comentados con el nombre de cada base.
- **Siempre** cerrar con el bloque [Formato para el usuario final](#formato-para-el-usuario-final) cuando se hayan generado una o más bases (salvo que el usuario pida explícitamente omitirlo).

## Formato para el usuario final

Al terminar, repetir por cada base el siguiente bloque de texto plano (sin markdown code fence obligatorio; puede ir en un bloque de código si ayuda a copiar). Separador entre bases: una línea de guiones de ancho fijo como en el ejemplo.

Plantilla por base:

```text
DB: <nombre_base>
User DB: <nombre_base>_user
Pass DB: <password_18_chars>
----------------------------------------------------------------------
```

Reglas:

- Una entrada por base, en el mismo orden que en el SQL si hay varias.
- La última base puede terminar con la línea de guiones o sin ella; mantener consistencia (preferible incluir el separador también después de la última entrada si el equipo suele pegar bloques sueltos).

Ejemplo con dos bases:

```text
DB: mi_app
User DB: mi_app_user
Pass DB: Ab12Cd34Ef56Gh78Ij
----------------------------------------------------------------------
DB: mi_otra_app
User DB: mi_otra_app_user
Pass DB: Kl98Mn76Op54Qr32St
```

## Plantilla reutilizable

```sql
-- <db_name>
CREATE USER <db_name>_user WITH PASSWORD '<18_alnum_password>';
CREATE DATABASE <db_name> OWNER <db_name>_user;
```

## Validaciones rapidas

- Usuario termina en `_user`.
- Password tiene 18 caracteres.
- Password es solo alfanumérica.
- `CREATE DATABASE` incluye `OWNER`.
