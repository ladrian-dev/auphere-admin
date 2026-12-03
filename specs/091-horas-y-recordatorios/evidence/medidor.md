# Medidor — spec 091, T011 (requisito 5.3)

## 1. Coste en tokens de decir las horas en 12 h

**Las cifras de tokens son una aproximación, no una medida.** El tokenizador del
modelo por defecto no está en el repo (no hay `count_tokens`, `tiktoken` ni script
de recuento) y contarlo con él exige llamar a la API con una clave que esta
sesión no lee. Lo que sí es exacto son los **caracteres**: salen de ejecutar el
código real (`now_note` de `turn_clock.py` y la forma de `find_slots` con `said`,
JSON compacto, 8 huecos de 30 min a 90 min). La conversión a tokens usa una
razón de 3 a 3,5 caracteres por token (español y JSON), así que léela con un
margen de ±30 %.

| Salida | 24 h (hoy) | 12 h | Diferencia (exacta, caracteres) | Tokens aprox. |
|---|---|---|---|---|
| `now_note` (Madrid 24 h frente a Caracas 12 h, mismo instante) | 382 | 599 | +217 | +60 a +70 |
| `find_slots`, 8 huecos, sin `said` frente a con `said` y `first_fit_said` | 327 | 520 | +193 | +55 a +65 |

- La nota de la hora crece porque en 12 h lleva la frase de formato dentro de sí
  misma (research D4) y se escribe en cada turno: ~65 tokens por turno de un
  negocio en 12 h.
- `find_slots` solo paga `said` si el negocio es de 12 h; en 24 h la salida es
  byte a byte la de antes (sin claves de más). Coste proporcional a los huecos
  devueltos: ~7 tokens por hueco.
- Pendiente si se quiere la cifra exacta: pasar los mismos textos por el
  tokenizador del modelo por defecto y sustituir la última columna.

## 2. El segundo aviso entra en el medidor

`apps/api/tests/integration/reservas/test_091_notices.py`
(`test_the_second_notice_creates_its_outgoing_message_like_the_first`): una
reserva con sus dos avisos (24 h y 6 h antes) crea **dos `Message` salientes**
iguales en forma (`direction=OUTBOUND`, `actor_kind=system`, misma conversación,
fila del outbox enlazada por `message_id`), y el despachador de salida
(`outbound._drain_tenant`) llama al medidor (`record_channel_message`) **dos
veces**, una por mensaje. El segundo aviso no tiene camino propio.

## 3. Dónde lo ve el partner

En **Consumo del cliente**, en los **mensajes salientes**: es el contador de
`channel.message` del cliente, el mismo en el que ya entra el primer aviso y cada
mensaje del agente. Con dos avisos por reserva, los mensajes salientes de un
cliente suben en uno por reserva respecto a antes de la 091.
