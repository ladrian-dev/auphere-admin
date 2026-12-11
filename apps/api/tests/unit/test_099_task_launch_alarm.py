"""Revisión de seguridad de la 099 (2026-12-09), hallazgo 2: un secreto de
Datadog que falte o no sea JSON impide arrancar las tareas, ``migrate``
incluida. Una tarea que no arranca avisa por el tema de alertas.

Prueba estática sobre ``infra/terraform/30-observability/task_launch.tf``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TF = ROOT / "infra" / "terraform" / "30-observability" / "task_launch.tf"


def _text() -> str:
    assert TF.exists(), TF
    return TF.read_text()


def test_a_task_that_fails_to_start_matches_the_rule() -> None:
    text = _text()
    pattern = re.search(r"event_pattern\s*=\s*jsonencode\((\{.*?\n  \})\)", text, re.S)
    assert pattern, "falta el event_pattern"
    body = pattern.group(1)
    assert '"aws.ecs"' in body
    assert '"ECS Task State Change"' in body
    assert '"STOPPED"' in body
    assert '"TaskFailedToStart"' in body
    assert "cluster/${local.name}" in body


def test_the_rule_publishes_to_the_alerts_topic() -> None:
    text = _text()
    target = re.search(r'resource "aws_cloudwatch_event_target" "\w+" \{(.*?)\n\}', text, re.S)
    assert target and "aws_sns_topic.alerts.arn" in target.group(1)


def test_the_topic_policy_keeps_the_owner_and_only_adds_this_rule() -> None:
    """Una política de tema sustituye a la de por defecto: sin la sentencia del
    dueño, las alarmas de CloudWatch dejarían de poder publicar."""
    text = _text()
    assert 'resource "aws_sns_topic_policy"' in text
    assert "AWS:SourceOwner" in text
    assert "events.amazonaws.com" in text
    assert "aws:SourceArn" in text
    assert json.dumps("SNS:Publish") in text
