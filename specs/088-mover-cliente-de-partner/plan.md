# Plan de implementación: Mover un cliente de partner

**Rama**: `088-mover-cliente-de-partner-impl` · **Fecha**: 2026-12-03 · **Spec**: [spec.md](spec.md) · **Investigación**: [research.md](research.md)

## Summary

El campo «Partner» de Facturación pasa a ser el único camino para cambiar de quién es un cliente. Hace tres cosas, según el caso:
- **asignar** un partner a un cliente que no tiene ninguno, incluido el alta desde el panel: escribe los dos registros de pertenencia y propone la referencia;
- **reparar** un cliente incoherente al guardar con el mismo partner;
- **trasladar** a otro partner, en dos pasos: una vista previa que no aplica nada y una confirmación que lo aplica todo en una sola transacción.

El traslado vive en un servicio nuevo, `services/client_ownership.py`, con tres piezas: el estado de pertenencia, la vista previa y el traslado. En una transacción:
- el vínculo y el partner del cliente pasan al destino;
- la bolsa devuelve su saldo al origen y pasa vacía al destino;
- las filas de las personas del cliente, sus teléfonos, sus invitaciones y sus avisos pasan al destino; desde I23 (Luis, 2026-12-03) las personas, sus invitaciones y sus teléfonos se cierran, y el destino las vuelve a invitar;
- las claves ligadas al cliente se revocan, las máquinas del origen se desenlazan y los enlaces de alta de canal sin usar se revocan;
- el historial de auditoría del cliente añade la línea del traslado.

Cuatro cambios fuera del servicio cierran lo que el barrido encontró:
- la medición deja de recordar el partner sin caducidad y comprueba el dueño dentro de la transacción que cobra;
- un disparador en `partner_tenants` impide que un cliente tenga vínculos con dos partners;
- `tenant_payments` guarda con qué partner se registró cada pago, para rechazar la anulación de uno de antes del traslado;
- el Companion resuelve el cliente con el vínculo vivo al arrancar, y no con el del hilo.

Las rutas que cambian la pertenencia exigen el permiso `money` también en la API (D17), no solo en el panel.

En el panel: la vista previa en un diálogo, la referencia editable, el campo sin la opción «directo» cuando el cliente ya tiene partner, y el aviso al apagar el consumo ilimitado con la bolsa vacía (requisito 8).

## Technical Context

- **Language/Version**: Python 3.11 en API y worker; TypeScript 5 y React 19 en el panel (`apps/admin`, Next.js).
- **Primary Dependencies**: FastAPI, SQLAlchemy 2 async, Alembic, Pydantic 2; en el panel, `@nexus/ui`. Sin dependencias nuevas.
- **Storage**: PostgreSQL. Migración `0248_client_partner_move` (la siguiente libre: la última es la `0247`, y ningún worktree ni rama tiene otra):
  - un disparador en `partner_tenants` (un solo partner por cliente);
  - la columna `tenant_payments.partner_id`, rellenada con el dueño de hoy.
  Sin tablas nuevas: el traslado es una fila de `audit_log` del cliente y dos de `embed_audit_log` (una por partner).
- **Testing**:
  - pytest de integración contra Postgres para el servicio, los endpoints y la medición;
  - `apps/api/tests/isolation/` para la garantía 1 en su eje de partner (barrido de la consola con los dos partners) y la garantía 2 rozada;
  - unitarias del worker (consumidor de medición) con `--with lupa`;
  - Vitest y Testing Library para el panel.
  - Base propia: `NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_088`, una suite a la vez.
- **Target Platform**: la API (panel de operadores), el worker de medición y el panel.
- **Project Type**: servicio web multi-tenant con panel interno.
- **Performance Goals**: el traslado es una operación de operador, rara; sin objetivo de latencia. La medición añade una lectura de una fila por cobro; la puerta del turno no cambia.
- **Constraints**:
  - todo o nada, en una sola transacción de base (2.1, 2.2);
  - nada se aplica sin la confirmación del operador, y la confirmación lleva la huella de la vista previa: si algo cambió entre medias, se rechaza y se vuelve a enseñar (6.1);
  - no se pierde ningún dato del cliente (3.1): ninguna fila del cliente se borra ni cambia de tenant.
- **Scale/Scope**: un cliente por operación (los lotes están fuera de alcance). Mouna tiene del orden de cientos de conversaciones y miles de mensajes, que no se tocan.

## Constitution Check

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento | ☑ | Garantía 1, eje de partner: `tests/isolation/test_088_move_console_sweep.py` barre **todas** las rutas GET de la consola con los dos partners y la persona del cliente, sin enumerar las conocidas (D14), y se prueba a sí mismo con una ruta falsa. `test_088_one_owner.py` pregunta a cada regla que resuelve el dueño (puerta, medición, conectores, consola, personas) y exige una sola respuesta. `test_088_origin_credentials.py`: la clave y la máquina del origen ya no alcanzan al cliente. Garantía 2, rozada: `test_088_destination_connectors.py`, el turno del cliente usa la lista del destino. Garantía 8: no se toca (ningún dato cambia de tenant). El `tenant_id` nunca llega del llamante: sale de la ruta y lo valida la API. |
| II | Superficie | ☑ | `0`. La API del panel que ya existe y la pestaña Facturación. Dos rutas nuevas bajo `/admin/tenants/{id}/`, con el token de administración y el operador de la sesión, como el resto de Facturación. |
| III | Lo leído es dato | ☑ | No hay contenido leído ni modelo. La referencia que escribe el operador se valida con la misma regla que el alta (longitud y caracteres). |
| IV | Acción consecuente | ☑ | El traslado no lo ejecuta un agente: lo confirma una persona en el panel, tras una vista previa. La confirmación lleva la huella de lo que se enseñó (`preview_hash`) y caduca si el estado cambia. La auditoría del cliente nombra al operador (`X-Operator-Id`), no al token. Revocar las claves del origen es consecuencia de un traslado confirmado, no una rotación automática. |
| V | Estados honestos | ☑ | La vista previa dice si el agente seguirá respondiendo. Los rechazos se muestran con su motivo y sin botón de confirmar (6.4). Un fallo del traslado se dice y el cliente queda como estaba (2.2). Quien no puede editar Facturación no ve el campo (§V, la ausencia se diseña). El panel enseña los estados de carga, error y vacío de la vista previa. |
| VI | Por API | ☑ | Todo por la API del panel. Ningún agente ni navegador. |
| VII | Test primero | ☑ | Cada criterio EARS tiene su test en `tasks.md`, escrito y visto en rojo antes de su implementación. Nada de `skip`. |
| VIII | Licencias | ☑ | Sin dependencias nuevas. |
| IX | KB | ☑ | La spec cita `[[research/2026-12-02-mover-cliente-de-partner]]`; la nota enlaza a `specs/088-mover-cliente-de-partner/`. Al cerrar, la nota se pone al día con lo verificado (T-final). |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 1 (eje de partner): la consola, las claves, las máquinas y el Companion del origen pierden al cliente; los del destino lo ganan; las personas del cliente dejan de entrar hasta que el destino las vuelve a invitar (I23, T099). Garantía 2 (rozada): los conectores los decide el destino. Garantía 8: no se toca. | T020, T021, T022 y T046 |
| **Licencias** | Ninguna dependencia nueva | — |
| **Medidor** | Nada nuevo: ni modelo ni herramientas de pago. Cambia quién paga: desde la confirmación, el destino. Lo prueba la medición (requisito 5). | T040, T041 |

**Complejidad que hay que justificar:** ver Complexity Tracking.

## Project Structure

### Documentation (this feature)

```text
specs/088-mover-cliente-de-partner/
├── spec.md
├── plan.md              # este archivo
├── research.md          # verificación del barrido y decisiones D1…
├── data-model.md        # migración 0248 y lo que el traslado escribe
├── quickstart.md        # ensayo en staging y procedimiento de Mouna
├── contracts/
│   └── admin-api.md     # rutas nuevas y cambios en Facturación y consumo
├── checklists/requirements.md
├── tasks.md             # /speckit-tasks
├── cso.md               # informe /cso
└── commits.md           # guion de commits por unidad
```

### Source Code (repository root)

```text
apps/api/
├── alembic/versions/0248_client_partner_move.py      # disparador + tenant_payments.partner_id
├── src/nexus_api/
│   ├── services/client_ownership.py                  # NUEVO: estado, vista previa, asignar, reparar, trasladar
│   ├── services/wallet/bags.py                       # hand_over(); bag_spend por partner (D9)
│   ├── services/wallet/alerts.py                     # el ritmo, por partner (D9)
│   ├── services/wallet/usage_lines.py                # la bolsa se lee por partner (4.3)
│   ├── api/console/companion.py                      # el cliente, del vínculo vivo (D15)
│   ├── api/admin/operator.py                         # require_money (D17)
│   ├── services/tenant_lifecycle.py                  # _free_ref también mira el slug (caso límite)
│   ├── metering/wallet.py                            # owner_of(), expected_partner, would_stop
│   ├── api/admin/tenants.py                          # PUT billing: asignar, reparar, rechazar
│   ├── api/admin/partner_move.py                     # NUEVO: vista previa y confirmación
│   ├── api/admin/partners.py                         # POST link: rechaza un segundo partner
│   ├── api/admin/tenant_payments.py                  # registro con partner, anulación rechazada
│   ├── api/admin/unlimited_consumption.py            # would_stop (8.1)
│   └── db/models/tenant_payment.py                   # columna partner_id
├── tests/unit/connectors/test_availability_rule.py   # el duplicado, como dato heredado (D18)
├── tests/integration/test_088_*.py
└── tests/isolation/test_088_*.py

apps/worker/src/nexus_worker/metering/consumer.py     # sin caché eterna del partner
apps/worker/tests/unit/test_088_partner_resolution.py

apps/admin/src/
├── lib/backend.ts                                    # tipos y llamadas nuevas
└── app/(dashboard)/tenants/
    ├── actions.ts                                    # previewMoveAction, confirmMoveAction
    └── [id]/billing/
        ├── page.tsx                                  # el campo solo con permiso «money»
        ├── billing-form.tsx                          # asignar, referencia, sin «directo»
        ├── move-dialog.tsx                           # NUEVO: la vista previa y la confirmación
        ├── unlimited-card.tsx                        # aviso al apagar con bolsa vacía
        └── __tests__/
```

**Structure Decision**: servicio web existente (`apps/api` + `apps/worker` + `apps/admin`). Una sola pieza nueva de dominio, `client_ownership.py`, que es la única que escribe la pertenencia de un cliente. Los demás cambios son puntuales en código que ya existe.

## Re-evaluación tras el diseño

Revisada la Constitution Check con research.md D1–D18: sigue en ☑. Lo que cambió con la revisión del diseño refuerza I (enlaces de alta, Companion y claves en gracia entran en el barrido) y IV (el permiso `money` se comprueba en la API, no solo en el panel). Sin `[NEEDS CLARIFICATION]`.

## Complexity Tracking

| Añadido | Por qué | Alternativa más simple descartada |
|---|---|---|
| Disparador en `partner_tenants` en vez de `UNIQUE(tenant_id)` | El requisito 2.3 pide un solo partner por cliente desde cualquier camino. Un índice único fallaría la migración en producción si hoy hay un cliente con dos vínculos, y CE-005 da por hecho que puede haberlos. El disparador solo mira lo que se escribe a partir de ahora. | `UNIQUE(tenant_id)`: rompe el despliegue si existe un duplicado. Solo código: deja abierto el camino que nadie revise. |
| Comprobación del dueño dentro de la transacción que cobra | CE-002 y 5.1: ni un apunte en el origen después de confirmar, tampoco del turno en curso. Sin ella queda una ventana de milisegundos entre leer el dueño y escribir el apunte. | Solo quitar la caché: deja la ventana. Una caché con caducidad: deja una ventana de su duración. |
| `preview_hash` en la confirmación | La vista previa no puede mentir (6): si el saldo, las claves o un rechazo cambian entre la vista y el clic, se vuelve a enseñar. | Confirmar sin huella: aplicaría algo que el operador no vio. |
