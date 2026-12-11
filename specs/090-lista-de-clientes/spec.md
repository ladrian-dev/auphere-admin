# Especificación: un número sin configurar no tira la lista de clientes

**Rama**: `hotfix/090-lista-de-clientes` · **Creada**: 2026-12-03 · **Estado**: Hotfix P0, spec retroactiva (excepción §2 de `docs/spec-driven-development.md`)

**Entrada**: captura de la consola de producción de un partner: la lista de clientes dice «No pudimos cargar los clientes». Luis, 2026-12-03: «Sí, prepárala».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | La respuesta de la consola de partners que lleva el estado visible de cada agente: `GET /console/clients`, `GET /console/clients/{ref}/panel` y las respuestas de archivar y restaurar un cliente. No se abre ni se cierra ninguna ruta, y el contrato OpenAPI no cambia: `pause_reason` sigue siendo el mismo `Literal`, opcional. |
| **Garantías de aislamiento tocadas** | **Ninguna de las 7.** La lista sigue acotada por `partner_tenants.partner_id` del partner que llama; solo cambia qué se escribe en un campo de la respuesta. |
| **Nota de KB que la justifica** | Ninguna: hotfix P0. |
| **Qué se mide** | **Nada.** |

## Por qué

El estado visible de un agente (`services/agent_lifecycle.py`) lleva un motivo, `VisibleState.reason`, que sirve para dos cosas distintas:

- el motivo de una pausa (`manual`, `no_balance`, `agent_cap`, `client_paused`, `client_archived`);
- desde la spec 063 (2.6), el `unconfigured` de un agente publicado que no tiene ningún canal atendiendo y sí un número «Sin configurar».

El serializador de la consola (`_visible_out`, en `api/console/tenants.py`) copiaba ese motivo siempre en `pause_reason`. Su `Literal` no admite `unconfigured`, así que Pydantic lanzaba un `ValidationError` y la consola recibía un 500. Bastaba **un** agente en ese estado para que se cayera la lista entera de clientes del partner.

Ese estado es un paso normal del alta, porque todo número nace con la audiencia `unset`: se publica el agente, se enlaza el WhatsApp y todavía no se ha elegido la audiencia. Y si elegir «A todos» se bloquea (por ejemplo, un cliente nuevo sin saldo), el número se queda así.

Episodios en producción:
- 19-nov y 28-nov, con dos clientes de demostración.
- 2-dic a las 23:06 UTC, con el alta de un cliente nuevo de un partner. Diez cargas con 500 hasta el 3-dic, y la lista de ese partner seguía caída.

El arreglo se escribió el 28-nov (`5cda16ab`, durante la spec 082) y entró en `develop` el 30-nov con el PR 74, después del último paso a `main` (29-nov). Esta hotfix lleva a `main` solo ese cambio y su prueba, sin el resto del commit (el renombrado de la migración 0245 y un merge de `develop`).

## Requisitos

### 1. El motivo de pausa solo viaja con una pausa

1.1 WHEN un partner pide su lista de clientes y uno de sus agentes está publicado, sin canal que atienda y con un número «Sin configurar» THEN el sistema DEBE responder con la lista, no con un error.

1.2 WHEN el estado visible de un agente es `paused` THEN `pause_reason` DEBE llevar el motivo de la pausa.

1.3 WHEN el estado visible de un agente no es `paused` THEN `pause_reason` DEBE ser `null`.

1.4 Lo mismo vale para el panel de un cliente y para las respuestas de archivarlo y restaurarlo, que usan el mismo serializador.

Lo que se pierde es nada: quien lee `pause_reason` en la consola (`client-v2-model.ts::agentStateText`) solo lo usa cuando el estado es `paused`. `docs/agentes.md` §5 ya describe el motivo como cosa de la pausa, así que no cambia.

## Fuera

- Que la lista de clientes diga «número sin configurar» en vez de «Listo · sin canal». Hoy no lo dice en `develop` tampoco; la página del número sí.
- Que quede en los logs el código del 409 al guardar la audiencia de un número. El 2-dic no se pudo saber si fue `bag_empty`, `agent_not_published` o `audience_admin_only_template`.
- Que una fila con un estado inesperado no pueda tirar la lista entera (aislar el fallo por fila). Es un cambio de diseño y lleva su propia spec si se quiere.
