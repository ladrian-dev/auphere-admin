# Modelo de datos: spec 086

**Sin migración.** La última sigue siendo la `0244`. La spec cambia cómo se encuentra a un contacto, cómo se busca y a qué teléfono se le escribe, pero no cambia tablas.

## Contacto (`customers`, ya existe)

Es del cliente: `tenant_id`, con RLS forzada. Las columnas que usa esta spec:

| Columna | Qué es | Qué cambia |
|---|---|---|
| `identifier` | El fijo. En WhatsApp es el teléfono, o el BSUID si no lo había. En Instagram y Messenger, el id de Meta. Único por cliente (`uq_customers_tenant_identifier`). | Nada: **nunca se reescribe** (spec 050, D2). |
| `bsuid` | El BSUID de WhatsApp. Único por cliente cuando no es nulo. | Nada. |
| `phone` | El teléfono en cifras, sin `+`. No es único: hay duplicados de antes. Tiene el índice `ix_customers_tenant_phone`. | **Ahora también lo escribe Reservas** (al crear un contacto, criterio 1.6, o al darle teléfono a uno elegido, criterio 2.5) **y el agente** (criterio 4.4), siempre que ese número no sea de otro contacto. Con ello, los mensajes de WhatsApp de ese número caen en ese contacto: es el riesgo que Luis aceptó. Quién lo puso queda en `preferences.phone_by` (`person` o `agent`), con la fecha, para poder rastrearlo. |
| `username` | El @usuario de WhatsApp, si Meta lo da. | Entra en la búsqueda. |
| `name`, `preferences.name_by` | El nombre y quién lo escribió (spec 082, 5.5). | Nada. |

### Reglas

- **Encontrar a una persona** (R1, `services/contacts/identity.py`): por su BSUID; si no, por su teléfono, comparando sus formas (R2) con `phone`, con `identifier` y con `+identifier`; si no, por su identificador. Si hay varias coincidencias, gana la más antigua (`created_at`, y luego `id`). Nunca une dos contactos.
- **Formas de un teléfono** (R2): solo las cifras, con al menos 7. Para México, `52` más 10 cifras equivale a `521` más las mismas 10.
- **A qué teléfono escribir** (R3, `services/contacts/reach.py`): el teléfono de la cita; si no, `phone`; si no, `identifier`, solo si el contacto tiene alguna conversación de WhatsApp. Nunca el id de Meta de Instagram o Messenger, ni un BSUID.
- **Guardar un teléfono en un contacto:** solo si el contacto no tiene teléfono y ninguna otra fila del cliente lo tiene, según R1. Si otra lo tiene, el teléfono va solo en la cita.

## Cita (`reservations`) y entrada de la lista de espera (`reservation_waitlist`)

Son del cliente (`tenant_id`, RLS). Ya tienen `customer_id` y `contact_phone`; no cambian.

- `customer_id` ahora puede venir elegido desde la consola. El servicio comprueba que exista en el cliente: si no existe, o no es del cliente, responde `contact_not_found`, igual en los dos casos.
- Una llegada sin cita (`walkin`) puede llevar ahora `customer_id` y un `contact_phone` opcional.
- El canal de una cita del agente (`channel`) pasa a ser el de la conversación del turno, en vez de `whatsapp` fijo.

## Aviso de Reservas (outbox, ya existe)

No cambia la tabla. Cambia cómo se elige a quién escribir: el teléfono sale de R3, y el contacto al que se manda, de R1 a partir de ese teléfono (R5).

## Resumen de contacto (`ContactSummary`, solo en la API)

Lo que devuelve la búsqueda; no es una tabla. Su forma está en el [contrato](contracts/contacts-api.md):
- `id`, `name`, `phone`, `username` y `has_avatar`;
- `channels`: los canales en los que tiene conversaciones;
- `last_activity_at`: el último mensaje de cualquiera de sus conversaciones.

Es la pieza que reutilizará la futura pestaña Contactos.
