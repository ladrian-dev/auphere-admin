# Guía de validación: logs limpios (spec 096)

Cómo comprobar que la spec se cumple, en local y en staging. Los nombres de
campo están en [contracts/log-record.md](contracts/log-record.md) y
[contracts/events.md](contracts/events.md); la lista de campos con
identificadores, en [data-model.md](data-model.md).

## 1. En local

Requisitos: el entorno de desarrollo de siempre (`docker compose up -d`) y `uv`.

```bash
./scripts/verify.sh lint
uv run --directory apps/api pytest "$PWD/apps/api/tests/isolation" -q
uv run --directory apps/api pytest "$PWD/apps/api/tests/unit" -q
uv run --directory apps/api pytest "$PWD/apps/worker/tests" -q
```

Es lo mismo que corre `./scripts/verify.sh py` para la API y el worker (las
suites del worker se lanzan desde el proyecto de la API). Los nombres de los
ficheros de prueba nuevos los fija `tasks.md`.

Qué tiene que pasar:

| Prueba | Criterios | Resultado esperado |
|---|---|---|
| Barrido de identificadores | 1.1–1.5, 8.1 | Turnos de WhatsApp, Instagram y Messenger: el identificador no aparece en ninguna línea renderizada; el seudónimo, sí, y es el mismo en todas |
| Barrido de texto | 1.7, 4.4, 8.3 | El texto centinela no aparece, tampoco cuando falla una herramienta, el modelo o la base de datos con él en el mensaje, ni en los logs que registran ese fallo más arriba |
| Turnos intercalados | 2.1–2.3, 8.2 | Toda línea de un turno lleva su `tenant_id` y ninguna el del otro |
| Clave ausente | 1.6 | Con `NEXUS_ENVIRONMENT=staging` y sin clave, `Settings()` falla y nombra `NEXUS_LOG_PSEUDONYM_KEY` ; con `ci` o `dev`, arranca con la de desarrollo |
| Barrido estático | 1.7, 4.4 | Ninguna llamada de log pasa `str(exc)`, `repr(exc)` ni un f-string con la excepción |
| `http.request` | 3.1–3.7 | Una línea por petición con plantilla; ninguna por `/health` en verde; una por `/health/ready` en 503; `unmatched` en un 404 |
| Campos de error | 4.1–4.3 | `error.kind`, `error.message` y `error.stack` separados; no queda `exception` |
| Versión | 5.1–5.2 | `version = unknown` en local |
| Eventos de cierre | 7.1–7.7 | Un único evento de cierre por concepto; los sustituidos ya no se emiten |
| Lo que leen las alarmas | 9.1–9.2 | Los tres eventos y el texto de asyncpg siguen en la línea |

Los tests leen **la salida renderizada** de la cadena real, no
`structlog.testing.capture_logs()` (ver [research.md](research.md) R9).

## 2. Antes de fusionar en `develop`

1. El secreto `nexus/staging/log-pseudonym` existe y tiene valor (lo crea Luis;
   el comando está en `tasks.md`).
2. `terraform apply` de `20-services` en staging, limitado a lo que toca esta
   spec (definiciones de tarea, pgbouncer y el permiso del rol de ejecución).
3. `./scripts/verify.sh` entero en verde.

## 3. En staging, después del despliegue

```bash
aws logs tail /nexus/staging/api --since 10m --profile nexus --region eu-south-2 --format short | head
```

| Comprobación | Cómo | Esperado |
|---|---|---|
| Versión | Logs Insights: `fields version \| stats count() by version` en `api` y `runner` | El commit desplegado, nunca `unknown` |
| Health checks | `filter event = "http.request" and http.route like "/health"` | Solo peticiones con estado ≥ 400 |
| 5xx por ruta | `filter event = "http.request" and http.status_code >= 500 \| stats count() by http.route` | Una consulta, una fila por ruta (CE-004) |
| Teléfono en claro | Mandar un mensaje desde un número de prueba y buscar sus últimos 8 dígitos en todos los grupos `/nexus/staging/*` de esa hora | Cero resultados (CE-001) |
| `tenant_id` | En `runner`, las líneas de esa hora con `turn_id` y sin `tenant_id` | Cero (CE-002) |
| Líneas de la API | Líneas de `/nexus/staging/api` en una hora, antes y después, con tráfico parecido | Baja ≥ 60 % (CE-003) |
| pgbouncer | Líneas de `/nexus/staging/pgbouncer` en una hora, antes y después. Y un login con contraseña equivocada contra pgbouncer | Baja ≥ 95 % (CE-007), y el login fallido deja su línea (6.3) |
| Crons | `filter event = "cron.run_complete" \| stats count() by cron, outcome` en `scheduler` | Todos los crons del arranque aparecen (CE-006) |
| Tope de los crons | `filter event = "cron.run_complete" \| stats count()` en `scheduler` durante 24 h, por 30 | ≤ 200.000 al mes (CE-006) |
| Alarmas | `aws logs describe-metric-filters` sobre `/nexus/staging/*` | Los mismos filtros; las métricas siguen recibiendo datos |

Las cifras de volumen (CE-003, CE-006, CE-007) se comparan con una hora
equivalente de la semana anterior al despliegue.

Los escenarios de pgbouncer (Historia 6) solo se pueden medir aquí: en local
no hay pgbouncer (`docker-compose.yml` va directo a Postgres). Antes de
fusionar, lo que se prueba es la configuración (`test_096_infra_logs.py`).
