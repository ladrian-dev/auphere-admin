# Cómo comprobar la 102

## En local

Una sola suite a la vez y con una base propia, porque otras sesiones prueban en `nexus_test`.

```bash
export NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_102
export NEXUS_REDIS_URL=redis://localhost:6379/14
cd apps/api
uv run pytest tests -q -k "102 or edit_delete or no_reply"
uv run pytest tests/isolation -q
uv run --with lupa pytest ../worker/tests -q
uv run pytest ../channels/tests -q
cd ../.. && ./scripts/verify.sh lint
```

**Evaluación CE-001.** Corre contra los modelos reales y no entra en `ci`:

```bash
cd apps/api && uv run pytest ../worker/tests/evals/silence -m evals --live -q
```

El informe da el porcentaje de silencio en los cierres y los silencios indebidos en los casos que piden respuesta, por modelo y por ruta (etiquetas y tipada). Para encender el modo `on`, los cierres tienen que llegar al 90 % y los silencios indebidos tienen que ser 0.

## En staging

1. **T001: capturar un borrado real de WhatsApp.** Desde un teléfono de prueba, mandar un mensaje al número de staging y borrarlo «para todos». Con la Fase 2 en staging, el borrado queda guardado en `messages` con `kind` y, si es `unsupported`, con el JSON que mandó Meta en `details.raw`. El cuerpo nunca pasa por los registros. Se lee con una consulta de solo lectura sobre esa fila (por `tenant_id` y la hora). Si llegó con el id del original, se añade como ejemplo y se activa el vaciado.
2. **CE-002:**
   - **Instagram.** Editar un mensaje ya respondido, editar otro antes de la respuesta y borrar otro. Debe haber una sola respuesta, al texto corregido.
   - **WhatsApp.** Editar y borrar. No debe haber ninguna respuesta.
3. **CE-003.** Mandar «Hola, quiero una cita», esperar unos 4 s y mandar «para mañana a las 5». Debe salir una sola respuesta. Repetirlo 20 veces y anotar en cuántas hubo descarte (`pipeline.run.done outcome=discarded`).
4. **CE-004.** Durante la generación, pulsar «Tomar el control» en la Bandeja. No debe salir nada del agente. Repetirlo 10 veces.
5. **Silencio.**
   - Poner el modo en `shadow` (`PUT /admin/platform/agent-silence`) y comprobar que `turn.silence_decision` aparece y que el agente sigue respondiendo.
   - Con `on`: «No, gracias 🙏» tras «¿Te ayudo con algo más?» no debe tener respuesta, y «ok» tras «¿Te la reservo a las 10?» sí.
6. **Ilegible.** Mandar una foto de ver una vez y después una encuesta. Debe llegar un solo aviso.
