# Guía de validación: el calendario del centro

Cómo comprobar que funciona, de punta a punta. Los detalles de la API están en `contracts/center-calendar.md` y los de la base, en `data-model.md`.

## Antes

- `./scripts/verify.sh lint` en verde.
- Una base propia para las pruebas, para no pisar otras sesiones: `NEXUS_DATABASE_URL=…/nexus_test_100`.
- Para staging:
  - un cliente de prueba en modo servicios con dos profesionales y citas futuras;
  - otro en modo aforo;
  - una cuenta de Google de prueba con dos calendarios.

## En local (doble de la puerta, sin Google)

```bash
cd apps/api && uv run alembic upgrade head            # 0252 sube
cd apps/api && uv run alembic downgrade -1 && uv run alembic upgrade head   # y baja
cd apps/api && uv run pytest tests/integration/reservas/test_calendario_del_centro.py -x
cd apps/api && uv run pytest tests/isolation/test_center_calendar_isolation.py -x
cd apps/api && uv run pytest tests/isolation/test_console_scope.py -x
cd apps/worker && uv run --with lupa pytest -x -k calendar
pnpm --filter @nexus/console test -- reservas business
```

Lo que tiene que pasar:
- **Escribe:** tres citas de dos profesionales salen en el centro con «‹servicio› · ‹cliente› (con ‹profesional›)», y los calendarios de los profesionales siguen con «Ocupado».
- **Cambia:**
  - cambiar de profesional o de hora deja un solo evento, con el título o la hora nueva;
  - cancelar lo quita;
  - pendiente lleva «Por confirmar · ».
- **No bloquea:** un evento ajeno en el calendario del centro no cambia los huecos.
- **Exclusividad:** elegir para el centro el calendario de un profesional da 409 `calendar_in_use`, también por SQL directo.
- **Aforo:** salen «4 personas · Ana».
- **Cambio de modo:** de servicios a aforo, el centro sigue conectado y los profesionales se desconectan.
- **Desconectar:** quita los eventos por venir y revoca.
- **Lo antiguo:** la lectura del «Google del negocio» no cuenta como ocupado un evento con la marca del centro.

## En la consola (local o staging)

1. **Partner, Negocio de un cliente en servicios.** Equipo ya no tiene calendarios. Reservas termina con «Calendarios de Google»: primero el calendario del centro, luego los profesionales.
2. **Enlace del centro.** «Enviar enlace» lo enseña una vez. La fila dice «Enlace enviado · caduca en 7 días».
3. **La página del enlace,** en otro navegador: dice el negocio, que se verán los nombres de los clientes y que use la cuenta del negocio. Se conecta con Google y se elige un calendario: ninguno viene marcado, y el de un profesional sale deshabilitado.
4. **Vuelta al partner:** la fila dice «Conectado» con la cuenta y sin el nombre del calendario. A los 2 o 4 minutos, las citas están en Google.
5. **Analista:** ve la fila sin botones.
6. **Cliente, Ajustes de Reservas:** la fila del centro, con el nombre del calendario, «Cambiar calendario» y «Desconectar».
7. **Desconectar:** confirma con la cuenta, y las citas por venir desaparecen de Google.

## Antes de dar por hecho

```bash
./scripts/verify.sh lint
cd apps/api && uv run python scripts/export_openapi.py && cd ../.. && pnpm --dir apps/mobile gen && ./scripts/verify.sh mobile
./scripts/verify.sh js
```

Después, `/cso` sobre el diff: página pública con token, alcance por tenant y datos personales que salen a Google.
