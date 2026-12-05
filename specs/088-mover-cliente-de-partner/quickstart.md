# Quickstart: comprobar el traslado y trasladar a Mouna

**Spec**: [spec.md](spec.md) · **Contrato**: [contracts/admin-api.md](contracts/admin-api.md) · **Modelo**: [data-model.md](data-model.md)

Tres partes: las pruebas en local, el ensayo en staging y el traslado de Mouna en producción. Las dos últimas las hace Luis desde el panel. Ninguna se hace hasta que se cumpla su condición previa.

## 1. En local

Una suite a la vez y con base propia:

```bash
export NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_088
```

```bash
cd apps/api && uv run pytest tests/integration/test_088_*.py tests/isolation -q
```

```bash
uv run --directory apps/api --with lupa pytest "$PWD/apps/worker/tests/unit/test_088_partner_resolution.py" -q
```

```bash
pnpm --filter @nexus/admin exec vitest run "src/app/(dashboard)/tenants"
```

```bash
./scripts/verify.sh lint
```

Resultado esperado: todo en verde y ningún `skip`.

## 2. Ensayo en staging

**Antes**: la rama fusionada en `develop` y desplegada en staging.

1. Crear en staging dos partners de prueba:
   - A, con asignaciones antiguas;
   - B, con la consola nueva y sin asignaciones (cobra de bolsas).
2. Crear un cliente de prueba en A, con:
   - conversaciones;
   - una persona con acceso a la consola lite, con la sesión abierta en un navegador;
   - una invitación pendiente a otra persona;
   - un teléfono emparejado, si hay uno a mano;
   - una clave de API, y otra rotada que siga en su gracia;
   - un enlace de alta de canal sin usar;
   - el consumo ilimitado encendido.

   Es el caso de Mouna (escenario 5).
3. En Facturación del cliente, elegir B. La vista previa tiene que decir:
   - de A a B, con la referencia;
   - dos claves y un enlace de alta que se cierran;
   - en «Las personas del cliente», «1 persona pierde el acceso; B tendrá que volver a invitarla», con la invitación pendiente que se anula y el teléfono que se cierra (I23);
   - «seguirá respondiendo, por el consumo ilimitado»;
   - el recibo del mes lo emite B;
   - lo que B no permite, si hay algo.
4. Confirmar. Comprobar (CE-004):
   - la consola de A ya no lo encuentra, ni en la lista ni por su URL;
   - la de B sí;
   - la persona del cliente **deja de entrar** (I23, «Todas fuera, se reinvitan»): el navegador donde tenía la sesión abierta la pierde y va a «sin acceso» al volver a entrar, y la app pide entrar de nuevo y no la deja;
   - el enlace de la invitación pendiente ya no sirve;
   - las dos claves de A reciben 401 y el enlace de alta ya no sirve;
   - la auditoría del cliente tiene la línea del traslado y una «retiró a» por persona e invitación.
5. Desde la consola de B, en la pestaña Acceso del cliente, la persona aparece retirada. Invitarla otra vez con su mismo correo. Al aceptar con su cuenta de siempre, entra en la consola lite y ve sus avisos de antes; en la app tiene que volver a entrar.
6. Desde la consola de B, asignar saldo a la bolsa del cliente. En el panel, apagar el ilimitado: no hay aviso, porque hay saldo. Escribir al agente: responde, y la bolsa en B baja (CE-002).
7. Con la bolsa a cero y el ilimitado encendido, ir a apagarlo: el panel avisa de que el agente dejará de responder (8.1).
8. Probar dos rechazos:
   - un destino que cobra con asignaciones antiguas;
   - «Auphere (directo)» sobre un cliente con partner.
9. Borrar desde el panel lo creado para el ensayo.

## 3. Mouna en producción

**Antes, en este orden** (Luis, 2026-12-02):
1. La spec 089 (conector Amigable v2) en producción y comprobada con el agente de Mouna donde está hoy.
2. Esta spec fusionada a `main` y desplegada.
3. **CE-005**: contar en producción los clientes incoherentes (criterio 2.4) y anotar el número. Luis decide cuáles se reparan. Solo lectura:

   ```sql
   SELECT t.id, t.partner_id,
          array_agg(DISTINCT pt.partner_id) FILTER (WHERE pt.partner_id IS NOT NULL) AS link_partners
     FROM tenants t
     LEFT JOIN partner_tenants pt ON pt.tenant_id = t.id
    WHERE t.status <> 'archived'
    GROUP BY t.id, t.partner_id
   HAVING (t.partner_id IS NOT NULL AND count(pt.partner_id) = 0)
       OR count(DISTINCT pt.partner_id) > 1
       OR (t.partner_id IS NOT NULL AND bool_or(pt.partner_id IS DISTINCT FROM t.partner_id));
   ```
4. Lectura de producción (solo lectura), con su resultado anotado:
   - Mouna: su vínculo, `tenants.partner_id`, si tiene bolsa y saldo, y el consumo ilimitado encendido;
   - amacrux (el de minúscula; el id, en la nota de la KB): activo, cobra de bolsas, tiene `amigable_cobro` y Haiku 5.5 permitidos, y la referencia `mouna` está libre;
   - **las claves de API de DEMO ligadas a Mouna**: cuántas y quién las usa. Si alguna la usa el sistema de Amigable para enviar (la línea de avisos), el traslado la revoca y los avisos se paran hasta que Amigable tenga una clave nueva de amacrux. Hay que tener la clave nueva lista y a alguien de Amigable avisado antes de confirmar.
   - Sin flujos de trabajo de DEMO sobre Mouna y sin membresía pagada desde la cartera. Si los hubiera, la vista previa lo dice y no deja seguir.
5. **Su gente deja de entrar hasta que amacrux la invite** (I23, Luis 2026-12-03: «Todas fuera, se reinvitan»). Antes de confirmar:
   - sacar la lista de personas de Mouna, con su correo y si tienen la app. Está en la pestaña Acceso del cliente, en el panel o en la consola de DEMO. Es la lista para reinvitar;
   - avisar a esas personas, y a amacrux, de que el día del traslado pierden el acceso: la consola lite y la app hasta que amacrux las invite y acepten.

**Lectura de producción del 2026-12-04** (solo lectura, hecha por la sesión madre):
- Mouna no tiene bolsa, ni personas, invitaciones o teléfonos, ni claves de API ligadas, ni enlaces de alta.
- La vista previa real tiene que decir «Nadie del cliente tiene acceso ahora» y todo a 0 en «Se cierra».
- Su agente usa Luna, elegido por el partner, y Luna está permitido en amacrux.
- En producción hay tres partners de nombre casi igual. Al elegir el destino, fíjate en el slug, que el panel enseña junto al nombre cuando dos coinciden.

**El día del traslado**, desde el panel:
1. Facturación de Mouna → «Partner» → amacrux. Leer la vista previa entera. Tiene que decir que el agente seguirá respondiendo por el consumo ilimitado, y cuántas personas pierden el acceso, que han de ser las de la lista.
2. Confirmar.
3. Si había claves revocadas: crear la clave nueva de Mouna (ya bajo amacrux) y entregarla a Amigable.
4. Quitar el plan de 75 $/mes con el campo «Plan» de la misma pestaña (decisión de Luis).
5. Pasar el agente a Haiku 5.5 con el ajuste de modelo que ya existe (decisión de Luis). Las pruebas se hacen con ese modelo.
6. Comprobar con la consola de amacrux que Mouna aparece. Desde su pestaña Acceso, amacrux invita a la gente de la lista; cada persona acepta con su cuenta de siempre y vuelve a entrar. En la app, cada una vuelve a iniciar sesión.
7. Cuando amacrux asigne saldo a la bolsa de Mouna, apagar el consumo ilimitado. Si el panel avisa de que el agente dejará de responder, es que aún no hay saldo: no apagarlo.

No hace falta reiniciar `metering`: desde esta spec, la medición no recuerda el partner de un cliente más allá de una pasada.
