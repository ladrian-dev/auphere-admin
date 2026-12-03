# Validación: Conector Amigable Cobro v2

Cómo se comprueba que la spec funciona, por orden. Contratos en [contracts/tools.md](contracts/tools.md).

## 1. Suites locales (sin red)

```bash
cd apps/mcp && uv run pytest tests/test_amigable_cobro_tools_unit.py tests/test_amigable_cobro_v2_unit.py -x
```

```bash
cd apps/worker && uv run pytest tests/unit/test_readonly_tool_filter.py tests/unit/test_turn_effects.py -x
```

```bash
cd apps/api && uv run pytest tests/isolation/test_51_new_tools_take_no_end_customer.py tests/isolation/test_089_billing_tools_sweep.py -x
```

```bash
cd apps/api && uv run pytest tests/unit -k "connector and (bootstrap or reconnect)" -x
```

```bash
./scripts/verify.sh lint
```

**Esperado**:
- **Totales**: salen tal cual del resumen sintético, primero los totales y el ranking con «N de M».
- **Listado**:
  - dos páginas con repetidas dan cada cuenta una vez;
  - las OVERDUE aparecen;
  - un recuento que no cuadra sale como `complete=false`.
- **Abono**:
  - un nombre con dos coincidencias no registra nada;
  - dos llamadas iguales en el mismo turno pagan una vez;
  - un timeout no reintenta.
- **Reconexión**: una reconexión sin dominio conserva el anterior.
- **Garantías 2 y 8**: en verde.

## 2. Contra la API real (T060, antes del PR a `main`)

Lo corre Claude con credenciales que no entran en el repo:
- del negocio de muestra, si Elias o Leo las dan;
- si no, solo lecturas de Mouna, con el OK de Luis para cada lectura.

Un guion fuera de la suite en el scratchpad:

1. `portfolio_summary`: el `total_pending_debt` coincide con el dashboard de Amigable en ese momento.
2. `collection_kpis` con los cinco periodos.
3. `client_balance`:
   - por nombre parcial;
   - por teléfono en dos formatos (`+58…` y `04…`);
   - por documento.

   Se anota cómo compara Amigable (D13).
4. `list_overdue` hasta el final: `complete` y `expected_pending`.
5. Solo en el negocio de muestra: `register_global_payment` con un monto mayor que la deuda. `leftover_unapplied` > 0.

Resultado en la nota de KB. Si el pendiente de `is_pending` no cuadra con el resumen, se corrige D3 antes de seguir.

## 3. Mouna en el Playground (T064, con la sesión de Luis)

En el panel, la versión nueva sin publicar. Las preguntas:

- «¿cuánto me deben en total?»: la cifra del resumen pedido en ese momento, con una sola llamada.
- «¿quién me debe más?»: el orden de Amigable, y «N de M» si recorta.
- «¿cuánto he facturado este año?»: `collection_kpis(this_year)`.
- «¿cuánto facturé en agosto?»: dice qué periodos hay y no calcula.
- «¿cuánto debe Crisalida?»: incluye las cuentas #453 y #400.
- Las preguntas reales de sus administradores, sacadas de sus conversaciones.

En cada turno, la traza muestra una llamada a herramienta antes de cada cifra.

## 4. Producción (T065 y T066)

1. Publicar la versión nueva.
2. Una semana después, barrer las trazas de Mouna. Ninguna cifra de cartera sin herramienta en su turno (CE-004), y ningún barrido de recordatorios con «Credenciales inválidas» (CE-005).

**Volver atrás**: reactivar la versión anterior en el panel.
