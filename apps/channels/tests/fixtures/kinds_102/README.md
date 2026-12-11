# Ejemplos de la spec 102

Un ejemplo por tipo de mensaje entrante, para las pruebas de tipos (`test_102_*_kinds.py`) y la foto del texto que lee el modelo (`test_102_render_content_golden.py`).

- `whatsapp.json`: el objeto `message` de WhatsApp Cloud; la prueba lo envuelve en el sobre.
- `meta_social.json`: el elemento de `messaging` de Instagram y Messenger.

Las formas de `ig_reel`, `story_mention`, la respuesta a una historia, `fallback` y `message_edit` salen de la documentación de Meta y **se comprueban en staging** (quickstart de la 102). El borrado de WhatsApp no está: no se conoce su forma (T001).
