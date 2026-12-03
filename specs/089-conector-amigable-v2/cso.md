# Auditoría de seguridad (/cso): spec 089, conector Amigable Cobro v2

- **Fecha:** 2026-12-03
- **Alcance:** `git diff` y los archivos sin seguimiento del worktree `089-conector-amigable-v2` (rama `089-conector-amigable-v2`), sin `specs/`. Son 15 archivos modificados y 7 nuevos: conector, `turn_effects`, `bootstrap_api_key`, migración 0247, semillas y pruebas.
- **Modo:** diario, solo el diff, de solo lectura. Puerta de confianza 8/10 para lo introducido; lo anterior a la 089 se anota aparte y no bloquea.
- **Tarea:** T051. Un hallazgo HIGH o CRITICAL **introducido** bloquea.

## Resumen

| Severidad | Introducidos por la 089 | Anteriores, fuera del diff |
|---|---|---|
| CRITICAL | 0 | 0 |
| HIGH | 0 | 0 |
| MEDIUM | 0 | 1 (P1) |
| LOW | 0 | 1 (P2) |
| INFO | 2 | 0 |

**Veredicto:** la 089 no abre superficie nueva:

- La escritura nueva (`billing.register_global_payment`) pasa por las mismas cinco barreras que las de la 0046 y añade dos propias: un POST sin reintento y una vez por turno.
- La fusión de `endpoint_meta` al reconectar no da a nadie una capacidad que no tuviera.

Nada introducido bloquea. Luis aceptó el riesgo de P1 por ahora (2026-12-03).

## Hallazgos introducidos

| # | Sev | Fichero:línea | Hallazgo | Arreglo (una línea) |
|---|---|---|---|---|
| I1 | INFO | `apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py:1211-1215` | Si Amigable rechaza el abono con un 4xx, el texto de su error llega al modelo: el `message`, `error` o `detail` del JSON, o los primeros 300 caracteres del cuerpo (`base_client.py:181-192`). Es el mismo patrón que ya siguen las demás herramientas de cobro (`tools.py:341`). El origen es el proveedor que eligió el propio cliente, no un tercero, así que como canal de inyección es teórico. | Ninguno ahora. Si algún día se endurece, se hace en `_extract_error_message` para todos los conectores. |
| I2 | INFO | `apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py:1184` | La clave de «una vez por turno» es `sha256(identificador\|monto\|método\|fecha)[:32]`. Con un teléfono como identificador, el espacio es pequeño y el hash se puede invertir por fuerza bruta. Aun así: la fila vive en `turn_effects`, con RLS por tenant; el resultado guardado no lleva datos del cliente (lo comprueba `test_089_global_payment_once.py`), y esos mismos teléfonos ya están en claro en las tablas de contactos del tenant. | Aceptado. Si se quiere, usar un HMAC con una clave del tenant en vez de `sha256`. |

## Hallazgos anteriores a la 089 (no bloquean; se anotan)

| # | Sev | Fichero:línea | Hallazgo | Arreglo (una línea) |
|---|---|---|---|---|
| P1 | MEDIUM | `apps/api/src/nexus_api/api/console/schemas_agent_tools.py:228`, `apps/api/src/nexus_api/services/partner_provisioning.py:109`, `apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py:137` (igual en `inventory/tools.py:155`) | **El host saliente lo elige quien conecta.** `ConnectApiKeyIn.endpoint_meta` es un `dict[str, Any]` libre, y el alta de partners lo pasa tal cual. El worker usa `endpoint_meta.base_url` si existe, así que un miembro de partner con `agents:write` (o la API de alta) puede apuntar el conector a cualquier URL. El worker manda allí su token Bearer y peticiones desde dentro de la VPC (SSRF), y parte de la respuesta vuelve al modelo. El token es del propio cliente, así que no hay robo de una credencial ajena. El riesgo real es el SSRF hacia servicios internos. **Supuesto sin comprobar en el repo:** que el worker corre en Fargate sin IMDS, que el endpoint de credenciales de ECS exige un GUID que no se puede adivinar, y qué servicios HTTP internos alcanza desde su subred; la severidad MEDIUM depende de eso. **Lo que cambia la 089:** antes, una reconexión sin `base_url` lo borraba; ahora lo conserva (D8). Un valor malicioso ya puesto dura más. Se quita reconectando con `base_url` vacío (`test_an_empty_host_goes_back_to_the_default`), pero solo por la API: el formulario de la consola no tiene el campo. **Decisión de Luis (2026-12-03): riesgo aceptado por ahora.** La 089 se fusiona sin la lista de hosts; la spec de esa lista queda pendiente para más adelante. | Validar `base_url` contra una lista de hosts por conector, en el esquema de la consola y en `bootstrap_api_key`: para Amigable, `*.amacruxlab.com` y `venta-api.amigable.app`, solo `https`. Va en su propia spec. |
| P2 | LOW | `apps/mcp/src/nexus_mcp/servers/amigable_cobro/client.py:173-194`; reintentos en `apps/mcp/src/nexus_mcp/http/base_client.py:237-280` | **Las escrituras de cobro que ya existían reintentan.** `register_payment`, `apply_discount` y `create_cuenta` (POST) usan el cliente con `DEFAULT_MAX_RETRIES`. Tras un fallo de red o un 500/502/503/504, el POST se repite, y si Amigable sí lo procesó, el pago queda **dos veces**. Es integridad de datos, no confidencialidad, y viene de antes de la 089. El abono global nuevo ya no reintenta (`client.py:282-304`, probado: un timeout o un 503 dan 1 petición). | Usar la misma copia con `max_retries=0` en `register_payment`, `apply_discount` y `create_cuenta` (la de `create_account`). `add_charge` y `update_account` van por PUT con el total absoluto, así que repetirlos no duplica. Es una línea por método más su prueba; va en su propia tarea. |

## Controles comprobados (no son hallazgos)

**La escritura nueva, `billing.register_global_payment`:**

- **Admin de solo lectura:** `side_effects=("mutates_db",)`, así que el pipeline se la quita. Lo prueban `test_readonly_tool_filter.py` y `test_089_billing_tools_sweep.py`.
- **Playground:** la intercepta con `dry_run` y no la ejecuta.
- **Puerta de admin del dispatcher:** está en `OPERATOR_TOOLS` (`test_51`), así que un cliente final no la recibe.
- **Permiso «lectura» por agente:** lo filtra por el `read_only=false` del catálogo (`activations.py:190-225`), y la 0247 escribe ese valor. Lo cubre el barrido 089.
- **Una vez por turno:** `tool_once` y `claim_key`, en `turn_effects` con RLS por tenant.
  - Si Amigable rechaza el abono, la clave se libera, y un reintento con otros datos sí paga.
  - Si no contesta, la clave se queda tomada y no se repite.
  - Si el proceso muere, la clave sigue tomada sin resultado: no se ejecuta otra vez y responde «puede que se haya registrado».
- **Sin reintento:** el POST de `abono-global` sale con `max_retries=0`.
- **Cliente ambiguo:** con cero coincidencias o con varias, no se paga. Los candidatos se muestran sin teléfono ni documento.

**Aislamiento (garantía 1):**

- Ninguna entrada de `billing.*` deja al modelo elegir `business_uuid`, `business_id`, `base_url` ni `entity_id`. Es un barrido sobre el registro entero, no una lista (`test_089_billing_tools_sweep.py`).
- `turn_effects` se lee y se escribe con `tenant_scoped_session`.

**Reconexión (`service.py:1179`, `:1256`):**

- `_merge_endpoint_meta` solo conserva las claves que el `credentials_form` del conector no declara. Lo declarado se sustituye como siempre; para Quédate, `environment` se prueba en `test_reconnect_keeps_endpoint_meta.py`.
- Los secretos viajan en `secret_payload` y no pasan por la fusión.
- La auditoría registra el `endpoint_meta` fusionado: `business_uuid` y `base_url`, que no son secretos.

**Migración 0247:**

- El SQL va con parámetros.
- El `DELETE` del `downgrade` interpola una tupla de nombres constantes, sin entrada externa.
- Inserta la fila del conector con `ON CONFLICT DO NOTHING`, como la 0045, y no pisa los valores que gobierna la semilla.

**Logs:** los avisos nuevos (`claim_key`, abono incierto) llevan el tipo de error y la clave hash, ni teléfonos ni documentos ni nombres.

**Secretos en el diff:** busqué AKIA, `sk-`, `ghp_`, `xox*`, claves privadas, JWT y `NEXUS_ADMIN_TOKEN` en el diff y en los archivos nuevos. No hay nada. Las fixtures son sintéticas, sin datos de Mouna.

**Dependencias:** ninguna nueva.

## Límites de esta auditoría

- No se probó contra la API real de Amigable. La forma de la respuesta de `abono-global` y el comportamiento ante un 5xx después de aplicar el pago son de la documentación; los verifica T060.
- No se auditó el resto del flujo de conectores por clave fuera de `bootstrap_api_key`: la rotación de secretos y el almacén.
- Fases omitidas por el modo diario: arqueología de secretos en el historial de git, CI/CD, STRIDE completo e infraestructura.

> Esta auditoría es una revisión automatizada, de solo lectura y acotada al diff. No sustituye una revisión humana de seguridad ni las pruebas de aislamiento; las complementa.

## Enmienda 2026-12-03 (T078)

Diff de la rama `089-enmienda-saldo-y-trazas` sobre `develop` d947da25:

- `trace.py`, nuevo;
- `client.py`: `request` anota cada petición;
- `tools.py`: la búsqueda en el ranking, el saldo sin 0 mudo y la línea por llamada;
- las pruebas, la spec y el runbook.

Modo diario, acotado al diff.

**Resultado: 0 CRITICAL, 0 HIGH, 0 MEDIUM introducidos. Un LOW informativo.**

### Lo que se comprobó

**Traza (requisito 7.4):** la línea solo lleva:

- recuentos y booleanos;
- enumerados fijos: `outcome`, `resolved_by`, recursos y `period`;
- nombres de clase de excepción;
- el estado HTTP;
- el host, que se saca con `urlsplit(base_url).hostname`: sin usuario ni contraseña, sin puerto y sin ruta, aunque un partner pusiera credenciales en `base_url` (P1).

No lleva el texto de las excepciones, que puede traer el mensaje de Amigable con datos de deudores. La prueba `test_no_line_carries_personal_data` pasa seis herramientas con nombres, teléfonos, documentos e importes inventados y busca cada uno en las líneas.

**Contexto de la traza:** es un `ContextVar` por llamada. Se abre en `invoke` y se cierra en un `finally` con `reset`, así que no pasa de una llamada a otra ni de un cliente a otro. Fuera de una herramienta, en el cron de recordatorios, las notas no hacen nada.

**Cancelación:** `invoke` y `request` capturan `BaseException` para anotar una llamada cortada (`cancelled`), y vuelven a lanzarla siempre con `raise`. No se traga ninguna cancelación ni ninguna parada del proceso: solo se escribe la línea antes de seguir.

**Mensaje de 2.5:** el `ToolError` de «no sé su saldo» es un texto fijo, sin el teléfono ni importes.

**Búsqueda en el ranking (2.4):** el ranking entero se lee en memoria, pero al modelo solo le llegan las filas que coinciden, como antes. `client_balance` las recorta a 20, y el abono devuelve los candidatos sin teléfono ni documento. Una lista más larga no abre un camino nuevo para sacar datos.

**Secretos y dependencias:** busqué AKIA, `sk-`, `ghp_`, claves privadas, JWT y `NEXUS_ADMIN_TOKEN` en el diff, y no hay nada. No hay dependencias nuevas. Las IP de salida de AWS no están en el repo, que es público: se quedan en la nota de KB.

### LOW-1, informativo: la búsqueda por teléfono en local amplía el universo que se compara

- **Qué pasa:** `_phone_matches` compara los últimos `min(len, 10)` dígitos, con un mínimo de 7. Antes se aplicaba sobre lo que devolvía el filtro de Amigable; ahora, con el ranking completo, sobre todos los deudores.
- **Cuándo importa:** si Amigable guarda a un deudor con un teléfono corto (7 a 9 dígitos), ese deudor coincide con cualquier número que acabe igual. `get_my_debt`, la de cara al deudor, sumaría entonces su saldo al de quien pregunta.
- **Alcance hoy:** `get_my_debt` no está en ninguna semilla ni en el agente de Mouna, y los identificadores de WhatsApp son E.164, así que comparan 10 dígitos.
- **Qué hacer:** antes de poner `get_my_debt` de cara a deudores, exigir 10 dígitos en los dos lados o la coincidencia completa en E.164. Queda anotado; no bloquea.

### Límites

- Sin la API real: el camino del ranking depende de que `/resumen` sin filtro traiga a todos los deudores, y eso lo responde T060 (R1).
- No cubre el resto del cliente HTTP compartido (`base_client.py`), que no cambia.
