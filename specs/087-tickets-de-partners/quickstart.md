# Cómo comprobar la spec 087

## Pruebas automáticas

```bash
cd apps/api
# Base y Redis propios: otra sesión puede estar probando en la compartida.
export NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5432/nexus_test_087
uv run pytest tests/unit/test_support_sla.py tests/unit/test_support_states.py -x
uv run pytest tests/integration/test_support_console.py tests/integration/test_support_admin.py tests/integration/test_support_uploads.py -x
uv run pytest tests/isolation/test_support_tickets_isolation.py tests/isolation/test_support_console_sweep.py tests/isolation/test_console_scope.py -x
cd ../worker && uv run pytest -x   # el contrato de nombres del cron nuevo
cd ../.. && ./scripts/verify.sh lint && ./scripts/verify.sh js
```

Tras tocar esquemas o textos de la consola: `uv run python scripts/export_openapi.py`,
`pnpm gen` y `./scripts/verify.sh mobile`.

## Recorrido a mano (staging o local)

Necesitas dos partners (A y B) con una persona cada uno, y una cuenta de panel con rol admin y otra
con rol viewer.

1. **Abrir (historia 1).** Como A, en Clientes, pulsa los auriculares. Elige «Algo falla», escribe
   título y descripción, elige un cliente, «Puedo seguir», pega una captura con ⌘V y envía.
   Esperado: «Ticket AU-n enviado» con «Ver mi ticket». Ningún correo en Mailhog.
2. **Borrador.** Abre el modal, escribe, cierra con Esc, cambia de vista y vuelve a abrir: el texto
   y la captura siguen. Recarga: el texto sigue.
3. **Capturar (historia 4).** En Clientes, «Capturar esta pantalla»: los teléfonos y nombres salen
   en bloques; el modal no sale. Pon una flecha con `A` + dos Intro, un tapado con `O`, y «Usar
   esta captura». Repite en Safari y Firefox: se lee.
4. **Panel (historia 2).** Como admin: el número de «Tickets» cuenta el nuevo; aparece en «Sin
   asignar» con su reloj. Asígnatelo, sube la prioridad, guarda una nota interna con la palabra
   `NOTA-SECRETA`, responde al partner y pasa a «Esperando al partner».
5. **Viewer.** Con la cuenta viewer, abre el mismo ticket: se lee entero, no hay caja de respuesta
   ni controles, y `PATCH` a mano da 403.
6. **Seguir (historia 3).** Como A: punto en los auriculares y aviso en la campana con texto. El aviso
   lleva al ticket. `NOTA-SECRETA` no aparece en ningún sitio (busca en las respuestas de red).
   Responde con otra captura: pasa a «En curso».
7. **Aislamiento.** Como B, pide `/soporte/AU-n` del ticket de A: «no existe». La lista de B no lo
   tiene.
8. **Internos (historia 6).** En el panel, crea uno sin partner y otro con A y el interruptor
   apagado: A no ve ninguno. Crea otro con A y el interruptor encendido: A lo ve como «abierto por
   Auphere», con aviso.
9. **Ciclo de vida (historias 5 y 8).** En local, con `freezegun` o moviendo `status_changed_at`
   y `closed_at` en la base: el recordatorio sale una vez a los 3 días, a los 7 pasa a Resuelto, 7
   después a Cerrado; a los 90 días de cerrado los adjuntos desaparecen y el ticket dice por qué.
10. **Cerrado.** En un ticket cerrado, la consola ofrece abrir uno nuevo enlazado; los dos muestran
    el enlace.
11. **Companion.** Con el Companion encendido, pide ayuda hasta que proponga un ticket y confírmalo:
    aparece en Soporte «desde el Companion» y su comprobación sale en verde.
