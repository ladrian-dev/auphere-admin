# Cómo comprobar la spec 086

## En local

**Base propia.** Nunca la de otra sesión (una suite a la vez por base), con la migración más reciente (`0244`):

```bash
cd apps/api
export NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_086 NEXUS_REDIS_URL=redis://localhost:6379/12
uv run --extra dev alembic upgrade head
```

**Por fases.** Cada fase de `tasks.md` se prueba sola:

| Fase | Qué se corre | Qué tiene que pasar |
|---|---|---|
| Pendientes (parte B) | Las pruebas de `performance`, `client_report`, el juez, `channels`, el constructor y las de la consola de Reservas, Bandeja, Consumo y Métricas | En verde. La prueba nueva del juez, en `tests/isolation/` |
| Una regla y un teléfono | Las pruebas de `services/contacts`, Reservas (`tests/integration/reservas/`) y el outbox | Una cita con el teléfono de un contacto con BSUID, o con `52` frente a `521`, va a ese contacto; el recordatorio de un contacto con BSUID sale a su teléfono |
| Elegir el contacto | La búsqueda, crear con `customer_id` y el aislamiento (`tests/isolation/`); vitest de los diálogos de Reservas y del panel de la Bandeja | Un contacto de otro cliente da `404`, igual que uno que no existe; sin Bandeja no se ofrecen contactos |
| El agente | Las pruebas de `reservas.create`, el barrido de firmas (`test_reservas_customer_axis`, `test_51`) y la prueba nueva de aislamiento del teléfono | Sin teléfono, `phone_required`; con el teléfono de otro contacto, la misma respuesta y no se lo queda |
| Los mensajes que entran | La prueba de aislamiento por la puerta real del worker | `52` y `521` caen en el mismo contacto; dos números distintos, nunca |

**Siempre, al cerrar:**

```bash
./scripts/verify.sh lint
cd apps/api && uv run --extra dev python scripts/export_openapi.py && cd ../mobile && pnpm gen && cd ../.. && ./scripts/verify.sh mobile
```

La consola, con vitest de lo tocado, `tsc`, eslint y `next build`.

## En staging

1. **Instagram.** Un contacto de Instagram con una conversación abierta. En Reservas › «Nueva cita», buscarlo por su nombre y elegirlo: la consola pide el teléfono; con él, la cita se crea. Después:
   - el contacto no se duplica;
   - el agente puede confirmar esa cita por Instagram sin que salte el freno;
   - el recordatorio llega por WhatsApp a ese teléfono;
   - si se responde por WhatsApp, cae en el mismo contacto.
2. **«Crear cita» desde la Bandeja.** En la conversación de ese contacto, «Crear cita» abre «Nueva cita» con el contacto elegido.
3. **El agente por Instagram.** Pedirle una cita por Instagram con una cuenta sin teléfono: lo pide antes de confirmar.
4. **México.** Una cita con `+52 55…` para un contacto que escribe por WhatsApp como `521 55…`: va a ese contacto.
5. **Pestañas.** Dos pestañas de la Bandeja: un mensaje suena una vez. Con la conversación abierta y a la vista en una de ellas, no suena.
6. **Métricas.** En un cliente sin el módulo de Reservas no salen Agenda ni Recordatorios. En inglés, los días salen en inglés.
7. **Duplicados.** Contarlos con el guion de solo lectura y apuntar el resultado en la nota de KB:

   ```bash
   uv run --extra dev python scripts/count_duplicate_contacts.py
   ```
