"""El stack ``50-datadog`` (spec 099, historias 2 y 6).

Lectura estática de ``infra/terraform/50-datadog``: ni el ``apply`` ni Datadog
corren en una prueba, pero lo que el stack tiene que llevar sí se comprueba
antes de fusionar. Las listas salen de ``data-model.md`` §2, §3.2 y §4, y de
``research.md`` R9, R10 y R19.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "infra" / "terraform" / "50-datadog"

# R10: los tres secretos del paso 0, y el de Firehose de cada entorno que manda
# (T036). Terraform los adopta, nunca su valor.
SECRETS = {
    "nexus/staging/datadog",
    "nexus/prod/datadog",
    "nexus/shared/datadog-terraform",
}
FIREHOSE_SECRET = "nexus/${env}/datadog-firehose"

# data-model.md §2.
INDEXES = {
    "nexus-prod": {"query": "env:prod", "retention_days": 15, "daily_limit": 150000},
    "nexus-staging": {"query": "env:staging", "retention_days": 15, "daily_limit": 50000},
}

# data-model.md §4: lo que el escáner tiene que tapar, como prefijo de la clave
# de la regla. Cada familia necesita al menos una regla.
SCANNER_FAMILIES = (
    "phone",
    "email",
    "iban",
    "card_",
    "aws_access_key_id",
    "aws_secret_access_key",
    "openai_",
    "anthropic",
    "stripe_",
    "meta_access_token",
)

# data-model.md §3.2: nombre, consulta y agrupación. La agrupación es exacta:
# un campo de más es una familia de series de más. ``@campo`` es un atributo de
# la línea; sin ``@`` (``env``), una etiqueta. Sin la ``@``, Datadog buscaría
# una etiqueta que no existe y la métrica saldría sin desglose.
LOG_METRICS = {
    "nexus.http.requests": (
        "@event:http.request",
        {"env", "@http.surface", "@http.status_class"},
    ),
    "nexus.cron.failures": ("@event:cron.run_complete @outcome:failed", {"env"}),
    "nexus.inbound.outcomes": ("env:prod @event:inbound.outcome", {"@provider", "@outcome"}),
    "nexus.outbound.outcomes": ("env:prod @event:outbound.outcome", {"@outcome"}),
    "nexus.llm.failures": (
        "env:prod @event:llm.call_complete -@outcome:ok",
        {"@provider", "@outcome"},
    ),
    "nexus.tool.failures": ("env:prod @event:tool.call_complete -@outcome:ok", {"@outcome"}),
    # Spec 101 (data-model §4): las dos series del objetivo «El agente contesta».
    "nexus.turns.good": ("@event:pipeline.run.done -@reason:provider_failure", {"env"}),
    "nexus.turns.bad": (
        "@event:turn.failed OR (@event:pipeline.run.done @reason:provider_failure)",
        {"env"},
    ),
}

# Criterio 8.2: ningún campo de muchos valores.
HIGH_CARDINALITY = {
    "tenant_id",
    "channel_id",
    "http.route",
    "http.status_code",
    "user_id",
    "thread_id",
    "conversation_id",
    "message_id",
    "request_id",
    "turn_id",
    "job_id",
    "customer_ref",
    "version",
    "tool",
    "cron",
    "model",
}

# data-model.md §3.2: la superficie, de la plantilla de ruta; el estado, por clase.
SURFACES = {"webhook_meta", "webhook_billing", "console", "admin", "public_api", "other"}
STATUS_CLASSES = {"2xx", "3xx", "4xx", "5xx"}


def _read(name: str) -> str:
    return (STACK / name).read_text(encoding="utf-8")


def _all_tf() -> str:
    files = sorted(STACK.glob("*.tf"))
    assert files, "no existe infra/terraform/50-datadog"
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _blocks(text: str, header: str) -> list[str]:
    """Los cuerpos de los bloques cuya cabecera casa con ``header`` (regex).

    Cuenta llaves: vale para el HCL de este stack, donde toda llave dentro de
    una cadena (``${…}``, ``{20,}``) está equilibrada.
    """
    bodies: list[str] = []
    for match in re.finditer(header + r"\s*\{", text):
        depth, start = 1, match.end()
        for pos in range(start, len(text)):
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth == 0:
                    bodies.append(text[start:pos])
                    break
    return bodies


def _block(text: str, header: str) -> str:
    found = _blocks(text, header)
    assert len(found) == 1, f"esperaba un bloque {header}, hay {len(found)}"
    return found[0]


def _attr(body: str, name: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(name)}\s*=\s*(.+?)\s*$", body, re.MULTILINE)
    return match.group(1) if match else None


# ── historia 2: workspace, claves, índices, archivo y escáner ────────────────


def test_the_stack_has_a_single_shared_workspace() -> None:
    """R9: un solo workspace, ``shared``. Un ``check`` avisa y una precondición
    impide aplicar desde otro."""
    versions = _read("versions.tf")
    assert 'key = "nexus/50-datadog.tfstate"' in versions
    check = _block(versions, r'check\s+"workspace_is_shared"')
    assert re.search(r'terraform\.workspace\s*==\s*"shared"', check)
    preconditions = [
        body
        for body in _blocks(_all_tf(), r"precondition")
        if re.search(r'terraform\.workspace\s*==\s*"shared"', body)
    ]
    assert preconditions, "falta una precondición que impida aplicar fuera de shared"


def test_the_three_secrets_are_imported_without_their_values() -> None:
    """R10 y criterio 10.3: el secreto entra en Terraform; su versión, nunca."""
    every = _all_tf()
    secrets = _read("secrets.tf")
    names = set(re.findall(r'"(nexus/(?:staging|prod|shared)/datadog[a-z-]*)"', secrets))
    assert names >= SECRETS, names
    assert f'"{FIREHOSE_SECRET}"' in secrets, "falta el secreto propio de Firehose"
    imports = _blocks(secrets, r"\bimport")
    assert imports, "faltan los bloques import"
    assert all(re.search(r"to\s*=\s*aws_secretsmanager_secret\.", b) for b in imports)
    resource = _block(secrets, r'resource\s+"aws_secretsmanager_secret"\s+"datadog"')
    assert re.search(r"prevent_destroy\s*=\s*true", resource), "un destroy borraría las claves"
    assert not re.search(r'resource\s+"aws_secretsmanager_secret_version"', every)
    assert "secret_string =" not in re.sub(r"\.secret_string\b", "", every)


def test_the_provider_reads_its_keys_without_keeping_them_in_the_state() -> None:
    """R10 y T036 (hallazgo de /cso): el proveedor lee las claves de Secrets
    Manager con un recurso efímero, que Terraform no guarda en el plan ni en el
    estado. Un ``data`` las dejaba en el estado en claro."""
    every = _all_tf()
    provider = _block(every, r'provider\s+"datadog"')
    assert re.search(r'api_url\s*=\s*"https://api\.datadoghq\.eu/"', provider)
    for field, attr in (("DD_API_KEY", "api_key"), ("DD_APP_KEY", "app_key")):
        value = _attr(provider, attr)
        assert value, f"falta {attr}"
        match = re.fullmatch(
            r"jsondecode\(ephemeral\.aws_secretsmanager_secret_version\.(\w+)\.secret_string\)"
            rf'\["{field}"\]',
            value,
        )
        assert match, (attr, value)
        ephemeral = _block(
            every, rf'ephemeral\s+"aws_secretsmanager_secret_version"\s+"{match.group(1)}"'
        )
        assert re.search(
            r'secret_id\s*=\s*"nexus/(prod/datadog|shared/datadog-terraform)"', ephemeral
        )
    app = _block(every, r'ephemeral\s+"aws_secretsmanager_secret_version"\s+"datadog_app_key"')
    assert '"nexus/shared/datadog-terraform"' in app


def test_no_secret_value_lands_in_the_state() -> None:
    """T036: ningún ``data`` lee el valor de un secreto (quedaría en el estado),
    y los recursos efímeros piden Terraform 1.10, también en la tubería."""
    every = _all_tf()
    assert not re.search(r'data\s+"aws_secretsmanager_secret_version"', every)
    versions = _read("versions.tf")
    required = re.search(r'required_version\s*=\s*">=\s*(\d+)\.(\d+)"', versions)
    assert required and (int(required.group(1)), int(required.group(2))) >= (1, 10), required
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    pinned = re.findall(r'terraform_version:\s*"(\d+)\.(\d+)\.\d+"', ci)
    assert pinned and all((int(a), int(b)) >= (1, 10) for a, b in pinned), pinned


def test_the_indexes_keep_what_the_data_model_says() -> None:
    """Criterios 3.1 y 3.3: retención y cuota diaria por índice."""
    indexes = _read("indexes.tf")
    found: dict[str, dict[str, object]] = {}
    for body in _blocks(indexes, r'resource\s+"datadog_logs_index"\s+"\w+"'):
        name = _attr(body, "name")
        assert name, body
        query = re.search(r'query\s*=\s*"([^"]+)"', body)
        retention = _attr(body, "retention_days")
        limit = _attr(body, "daily_limit")
        found[name.strip('"')] = {
            "query": query.group(1) if query else None,
            "retention_days": int(retention) if retention else None,
            "daily_limit": int(limit) if limit else None,
        }
    assert found == INDEXES
    # Los nuestros van delante del ``main`` de la org, que lo casa todo.
    order = _block(indexes, r'resource\s+"datadog_logs_index_order"\s+"\w+"')
    assert "datadog_logs_index.prod.name" in order
    assert "datadog_logs_index.staging.name" in order


def test_the_archive_is_encrypted_and_expires_after_a_year() -> None:
    """Criterio 3.2: 12 meses en S3, cifrado, sin acceso público."""
    archive = _read("archive.tf")
    logs_archive = _block(archive, r'resource\s+"datadog_logs_archive"\s+"\w+"')
    assert re.search(r'encryption_type\s*=\s*"SSE_S3"', logs_archive)
    assert re.search(r"for_each\s*=\s*toset\(var\.sending_environments\)", logs_archive)
    lifecycle = _block(archive, r'resource\s+"aws_s3_bucket_lifecycle_configuration"\s+"archive"')
    assert re.search(r"expiration\s*\{\s*days\s*=\s*365\s*\}", lifecycle)
    public = _block(archive, r'resource\s+"aws_s3_bucket_public_access_block"\s+"archive"')
    for flag in (
        "block_public_acls",
        "block_public_policy",
        "ignore_public_acls",
        "restrict_public_buckets",
    ):
        assert re.search(rf"{flag}\s*=\s*true", public), flag
    sse = _block(
        archive, r'resource\s+"aws_s3_bucket_server_side_encryption_configuration"\s+"archive"'
    )
    assert '"AES256"' in sse


def test_the_scanner_covers_every_family_and_redacts_with_the_rule_name() -> None:
    """Criterio 4.3 y data-model.md §4."""
    sds = _read("sds.tf")
    group = _block(sds, r'resource\s+"datadog_sensitive_data_scanner_group"\s+"\w+"')
    assert re.search(r'query\s*=\s*"\*"', group), "el grupo mira todo lo que entra"
    assert re.search(r'product_list\s*=\s*\["logs"\]', group)
    keys = set(re.findall(r"^\s*(\w+)\s*=\s*\"[A-Za-z0-9_-]{22}\"", sds, re.MULTILINE))
    keys |= set(re.findall(r"^\s*(\w+)\s*=\s*\{\s*pattern\s*=", sds, re.MULTILINE))
    for family in SCANNER_FAMILIES:
        assert any(key.startswith(family) for key in keys), family
    # El token de Meta: regla propia (R19).
    assert "EAA[A-Za-z0-9]{20,}" in sds
    rules = _blocks(sds, r'resource\s+"datadog_sensitive_data_scanner_rule"\s+"\w+"')
    assert rules
    for rule in rules:
        assert re.search(r'type\s*=\s*"replacement_string"', rule), rule
        assert re.search(r'replacement_string\s*=\s*"\[redacted:\$\{each\.key\}\]"', rule), rule
        assert re.search(r"should_save_match\s*=\s*false", rule), rule
    library = [r for r in rules if "standard_pattern_id" in r]
    assert library, "las reglas de la biblioteca van por standard_pattern_id"
    for rule in library:
        assert re.search(
            r"standard_pattern_id\s*=\s*data\.datadog_sensitive_data_scanner_standard_pattern\.",
            rule,
        )
    # Por identificador estable: ``filter`` busca por subcadena y falla si casa con dos.
    for data in _blocks(sds, r'data\s+"datadog_sensitive_data_scanner_standard_pattern"\s+"\w+"'):
        assert "standard_pattern_id" in data
        assert not re.search(r"^\s*filter\s*=", data, re.MULTILINE)


def test_no_key_is_written_in_the_stack() -> None:
    """Criterio 10.1: ninguna clave en claro (las de Datadog son 32 o 40
    caracteres hexadecimales)."""
    files = [p for p in sorted(STACK.rglob("*")) if p.is_file() and ".terraform" not in p.parts]
    assert files, "no existe infra/terraform/50-datadog"
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b[0-9a-fA-F]{32}\b", text), path.name
        assert not re.search(r"\b[0-9a-fA-F]{40}\b", text), path.name
        for name in ("DD_API_KEY", "DD_APP_KEY", "api_key", "app_key", "access_key"):
            assert not re.search(rf'\b{name}\s*=\s*"', text), (path.name, name)


def test_the_aurora_stream_reads_its_key_from_its_own_secret() -> None:
    """Criterio 10.1 y T036: Firehose lee la clave de su propio secreto
    (``{"api_key": …}``, la forma que pide) en cada entrega; la clave no pasa
    por Terraform ni queda en el estado."""
    firehose = _read("firehose_aurora.tf")
    stream = _block(firehose, r'resource\s+"aws_kinesis_firehose_delivery_stream"\s+"\w+"')
    assert re.search(r"for_each\s*=\s*toset\(var\.sending_environments\)", stream)
    assert "access_key" not in stream, "la clave quedaría en el estado"
    secrets_manager = _block(stream, r"secrets_manager_configuration")
    assert re.search(r"enabled\s*=\s*true", secrets_manager)
    assert re.search(
        r'secret_arn\s*=\s*aws_secretsmanager_secret\.datadog\["firehose-\$\{each\.key\}"\]\.arn',
        secrets_manager,
    )
    policy = _block(firehose, r'data\s+"aws_iam_policy_document"\s+"firehose_aurora"')
    assert '"secretsmanager:GetSecretValue"' in policy
    assert re.search(
        r'aws_secretsmanager_secret\.datadog\["firehose-\$\{each\.key\}"\]\.arn', policy
    )
    assert "https://aws-kinesis-http-intake.logs.datadoghq.eu/v1/input" in stream
    # CloudWatch ya manda gzip: Firehose no comprime otra vez (R14).
    assert re.search(r'content_encoding\s*=\s*"NONE"', stream)
    # Sin ``env``, las líneas de Aurora no casan con ningún índice ni archivo.
    assert re.search(r'name\s*=\s*"env"\s*\n\s*value\s*=\s*each\.key', stream)


def test_the_integration_reads_four_namespaces_of_one_region_and_one_environment() -> None:
    """Criterios 7.3 y 7.4 (research R13 y R15): eu-south-2, los cuatro espacios,
    nada propio, sin recogida ampliada, y solo lo etiquetado con un entorno que
    manda."""
    integration = _read("integration_aws.tf")
    account = _block(integration, r'resource\s+"datadog_integration_aws_account"\s+"this"')
    regions = _block(account, r"\baws_regions")
    assert re.search(r"include_only\s*=\s*\[var\.region\]", regions)
    region = _block(_read("variables.tf"), r'variable\s+"region"')
    assert re.search(r'default\s*=\s*"eu-south-2"', region)
    namespaces = re.search(r"integration_namespaces\s*=\s*\[([^\]]*)\]", integration)
    assert namespaces
    assert set(re.findall(r'"([^"]+)"', namespaces.group(1))) == {
        "AWS/ECS",
        "AWS/RDS",
        "AWS/ApplicationELB",
        "AWS/ElastiCache",
    }
    metrics = _block(account, r"\bmetrics_config")
    assert re.search(r"include_only\s*=\s*local\.integration_namespaces", metrics)
    assert re.search(r"collect_custom_metrics\s*=\s*false", metrics), "recogería Nexus"
    assert "exclude_only" not in metrics
    resources = _block(account, r"\bresources_config")
    assert re.search(r"extended_collection\s*=\s*false", resources)
    assert re.search(r"cloud_security_posture_management_collection\s*=\s*false", resources)
    # Un filtro por servicio, con la expresión de los entornos que mandan.
    filters = _block(metrics, r'dynamic\s+"resource_type_tag_filters"')
    assert re.search(r"expression\s*=\s*local\.integration_tag_expression", filters)
    expression = _attr(integration, "integration_tag_expression")
    assert expression and "var.sending_environments" in expression
    assert '"environment:${env}"' in expression
    variable = _block(_read("variables.tf"), r'variable\s+"sending_environments"')
    assert re.search(r'default\s*=\s*\["staging"\]', variable)
    # Sin logs por Lambda ni trazas.
    assert re.search(r"logs_config\s*\{\s*lambda_forwarder\s*\{\s*\}\s*\}", account)
    assert re.search(r"traces_config\s*\{\s*xray_services\s*\{\s*\}\s*\}", account)


# ── historia 6: métricas desde logs ──────────────────────────────────────────


def test_the_log_metrics_are_those_of_the_data_models() -> None:
    """Criterios 8.1 y 8.2 (y las dos de la spec 101): consulta y agrupación
    exactas, nada de muchos valores."""
    metrics = _read("log_metrics.tf")
    found: dict[str, tuple[str, set[str]]] = {}
    for body in _blocks(metrics, r'resource\s+"datadog_logs_metric"\s+"\w+"'):
        name = _attr(body, "name")
        assert name, body
        query = re.search(r'filter\s*\{\s*query\s*=\s*"([^"]+)"', body)
        assert query, name
        compute = re.search(r'aggregation_type\s*=\s*"(\w+)"', body)
        assert compute and compute.group(1) == "count", name
        paths = set(re.findall(r'group_by\s*\{\s*path\s*=\s*"([^"]+)"', body))
        found[name.strip('"')] = (query.group(1), paths)
    assert found == LOG_METRICS
    for name, (_, paths) in found.items():
        bare = {path.removeprefix("@") for path in paths}
        assert not bare & HIGH_CARDINALITY, (name, bare & HIGH_CARDINALITY)


def test_the_pipeline_sets_the_surface_and_the_status_class() -> None:
    """Criterio 8.1: ``http.surface`` y ``http.status_class`` los pone el pipeline."""
    pipeline = _read("pipeline.tf")
    targets: dict[str, set[str]] = {}
    for body in _blocks(pipeline, r"category_processor"):
        target = re.search(r'target\s*=\s*"([^"]+)"', body)
        assert target, body
        targets[target.group(1)] = set(re.findall(r'category\s*\{\s*name\s*=\s*"([^"]+)"', body))
    assert targets.get("http.surface") == SURFACES
    assert targets.get("http.status_class") == STATUS_CLASSES
    assert re.search(r'status_remapper\s*\{[^}]*sources\s*=\s*\["level"\]', pipeline)


def test_every_tag_filter_names_its_resource_types() -> None:
    """Datadog rechaza un filtro por etiquetas sin ``resource_types`` (400 en el
    primer ``apply``, 2026-12-09): ``["*"]`` filtra todos los del servicio."""
    body = _block(_read("integration_aws.tf"), 'dynamic "resource_type_tag_filters"')
    assert _attr(body, "resource_types") == '["*"]', body


def test_importing_the_secrets_keeps_their_description_and_environment() -> None:
    """El primer plan real (2026-12-09) borraba la descripción de los tres
    secretos y cambiaba su ``Environment`` a ``shared``: el import no los toca."""
    body = _block(_read("secrets.tf"), 'resource "aws_secretsmanager_secret" "datadog"')
    assert _attr(body, "description") is not None, body
    assert "Environment" in body, body
