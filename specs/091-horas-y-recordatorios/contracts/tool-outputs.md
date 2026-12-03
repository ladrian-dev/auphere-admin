# Contrato: lo que las herramientas devuelven al modelo

**Regla (3.3):** una hora o una fecha va en la zona del negocio y, si su formato no es el de 24 h, con el texto con el que se dice. Ningún modelo de salida lleva un instante UTC. Los argumentos de entrada no cambian.

`*_said` se omite cuando es igual al HH:MM (negocios en 24 h), igual que hoy se omiten los `None`.

## `reservas.*` — `BookingBrief`

```jsonc
// Antes
{"id": "…", "status": "confirmed", "date": "2026-12-04", "start": "15:00", "end": "16:00",
 "starts_at": "2026-12-04T19:00:00Z", "party_size": 1, "service_name": "Corte"}
// Después, negocio en 12 h
{"id": "…", "status": "confirmed", "date": "2026-12-04", "start": "15:00", "end": "16:00",
 "start_said": "3:00 p. m.", "end_said": "4:00 p. m.", "party_size": 1, "service_name": "Corte"}
// Después, negocio en 24 h
{"id": "…", "status": "confirmed", "date": "2026-12-04", "start": "15:00", "end": "16:00",
 "party_size": 1, "service_name": "Corte"}
```

## `reservas.find_slots` — `FindSlotsOutput`

- `slots[]`: `{time: "15:00", left: 2, said?: "3:00 p. m."}`.
- `first_fit: "15:00"` + `first_fit_said?: "3:00 p. m."`.
- `too_soon[]`: sigue en HH:MM. Solo explica por qué no se ofrece; el modelo no lo dice.

## `client.get_history` — `HistoryAppointment`

```jsonc
// Antes
{"appointment_id": "…", "starts_at": "2026-11-20T19:00:00Z", "service_name": "Corte", …}
// Después
{"appointment_id": "…", "date": "2026-11-20", "start": "15:00", "start_said": "3:00 p. m.",
 "service_name": "Corte", …}
```

## `notification.schedule_reminder`

- **Entrada.** `run_at` sin desfase se lee **en la zona del negocio** (3.4); con desfase, se respeta.
- **Descripción del campo.** Pasa a decir: «Local time of the business (its timezone) unless an offset is given».
- **Salida.** `run_at` local con desfase (`2026-12-04T10:00:00-04:00`) + `run_at_said?`.

## `booking.*` — `AvailableSlot`, `AppointmentBrief`

- `starts_at` y `ends_at` pasan a local con desfase, más `start_said?`.
- `from_date` y `to_date` cortan el día en la zona del negocio (3.5).

## `commission.*`

Los días se cortan en la zona del negocio (3.5). La salida no lleva horas.

## Notas de herramientas ya usadas (`pipeline.py`)

```text
Antes:   - 2026-12-03 19:02 UTC · reservas.create: ok
Después: - 2026-12-03 3:02 p. m. · reservas.create: ok      (12 h)
         - 2026-12-03 15:02 · reservas.create: ok           (24 h, en la zona del negocio)
```

## Simulación de la evaluación (`worker/simulation`)

`world.py` guarda su UTC por dentro. Lo que `registry.py` devuelve al modelo cumple este contrato: el mismo cambio, en el mismo commit.

## Barrido que lo protege

`apps/mcp/tests/test_091_no_utc_instants.py`:
- Recorre el registro MCP entero: cada `output_model` y sus modelos anidados.
- Falla si encuentra un campo `datetime` fuera de un inventario cerrado con techo de 5 entradas:
  - `ScheduleReminderOutput.run_at`;
  - `AvailableSlot.starts_at` y `ends_at`;
  - `AppointmentBrief.starts_at` y `ends_at`.
- Cada entrada del inventario se comprueba con un negocio en Caracas: tiene que serializarse con `-04:00`, nunca con `Z` ni `+00:00`.
