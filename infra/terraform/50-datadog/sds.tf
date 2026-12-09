# Sensitive Data Scanner (data-model.md §4, research R19; criterio 4.3).
#
# La segunda red: la cadena de la 096 ya seudonimiza teléfonos, `user_id` y
# `thread_id`, y la 099 quita las URL firmadas. Lo que se cuele (un error de un
# proveedor que cita un correo, una clave en un mensaje de excepción) se tapa
# aquí antes de indexar, también lo que va al archivo. Cada coincidencia se
# sustituye por `[redacted:<regla>]`, sin guardar el original.
#
# Los seudónimos de la 096 (`p_` + 16 hexadecimales, `*_hash`) no casan con
# ninguna de estas reglas: no hace falta excluirlos.
#
# Se cobra por bytes escaneados; con ~1 GB al mes es despreciable (R19).

resource "datadog_sensitive_data_scanner_group" "nexus" {
  name         = "nexus-logs"
  description  = "Todo log de Nexus (spec 099): datos personales y claves que se cuelen."
  is_enabled   = true
  product_list = ["logs"]

  filter {
    query = "*"
  }
}

locals {
  # Reglas de la biblioteca de Datadog, por su identificador estable (el «Rule
  # ID» de docs.datadoghq.com/security/sensitive_data_scanner/scanning_rules/
  # library_rules, leído el 2026-12-09). Datadog puede renombrar una regla,
  # pero no cambia su identificador; buscar por nombre (`filter`) es por
  # subcadena y falla si casa con más de una: «Phone Number Scanner» casa
  # también con «China Phone Number Scanner».
  sds_library_rules = {
    # Teléfono: la regla genérica, que en la biblioteca es solo de logs. Que
    # tape el formato español (`+34 6xx…` y `6xx…`) se comprueba en staging
    # con la línea de prueba de la historia 2; si no lo tapa, se añade una
    # regla propia en `sds_custom_rules`.
    phone = "gr8djMkVmPfoEJliucO9Sg" # Phone Number Scanner
    email = "PuXiVTCkTHOtj0Yad1ppsw" # Standard Email Address Scanner
    iban  = "8VS2RKxzR8a_95L5fuwaXQ" # Standard IBAN Code Scanner

    # Tarjetas, por marca y agrupación de dígitos.
    card_visa_16_19     = "QrHD6AfgQm6z-j0wStxTvA" # Visa Card Scanner (1x16 & 1x19 digits)
    card_visa_2x8       = "wJIgOygRQhKkR69b_9XbRQ" # Visa Card Scanner (2x8 digits)
    card_visa_4x4       = "0o71SJxXQNK7Q6gMbBesFQ" # Visa Card Scanner (4x4 digits)
    card_mastercard_16  = "76EhmoK3TPqJcpM-fK0pLw" # MasterCard Scanner (1x16 digits)
    card_mastercard_2x8 = "NwhIYNS4STqZys37WlaIKA" # MasterCard Scanner (2x8 digits)
    card_mastercard_4x4 = "axxJkyjhRTOuhjwlsA35Vw" # MasterCard Scanner (4x4 digits)
    card_maestro_16     = "d1Q9D3YMRxuVKf6CZInJPw" # Maestro Card Scanner (1x16 digits)
    card_maestro_2x8    = "M3YIQKKjRVmoeQuM3pjzrw" # Maestro Card Scanner (2x8 digits)
    card_maestro_4x4    = "hRxiQBlSSVKcjh5U7LZYLA" # Maestro Card Scanner (4x4 digits)
    card_amex_15        = "K2rZflWzRhGM9HiTc6whyQ" # American Express Card Scanner (1x15 digits)
    card_amex_4_4_4_3   = "JU1sRk3mSzqSUJn6GrVn7g" # American Express Card Scanner (4+4+4+3 digits)
    card_amex_4_6_5     = "edmH513UTQWcRiQ9UnzHlw" # American Express Card Scanner (4+6+5 digits)
    card_amex_8_7       = "e6K4h_7qTLaMiAbaNXoSZA" # American Express Card Scanner (8+7 digits)
    card_discover_16    = "12cpbjtVTMaMutFhh9sojQ" # Discover Card Scanner (1x16 digits)
    card_discover_2x8   = "9cs4qCfEQBeX17U7AepOvQ" # Discover Card Scanner (2x8 digits)
    card_discover_4x4   = "YBIDWJIvQWW_TFOyU0CGJg" # Discover Card Scanner (4x4 digits)
    card_jcb_16         = "h6WJcecQTwqvN9KeEtwDvg" # JCB Card Scanner (1x16 digits)
    card_jcb_2x8        = "gcEaMu_VSJ2-bGCEkgyC0w" # JCB Card Scanner (2x8 digits)
    card_jcb_4x4        = "imTliuhXT5GAeRNhqChXQQ" # JCB Card Scanner (4x4 digits)
    card_diners_14      = "qWumeP1GQUa_E4ffAnT-Yg" # Diners Card Scanner (1x14 digits)
    card_diners_4_4_4_2 = "NlTWWM5LS6W0GSqBLuvtRw" # Diners Card Scanner (4+4+4+2 digits)
    card_diners_4_6_4   = "Xr5VdbQSTXitYGGiTfxBpw" # Diners Card Scanner (4+6+4 digits)
    card_diners_8_6     = "gAbunN_WQNytxu54DjcbAA" # Diners Card Scanner (8+6 digits)

    # Claves de los proveedores que usa Nexus.
    aws_access_key_id         = "OfGqX8R9TRqAcorxenl2fQ" # AWS Access Key ID Scanner
    aws_secret_access_key     = "iZeqWOvYThWJ7DWMwIQoRg" # AWS Secret Access Key Scanner
    openai_project_key        = "ZCLQTaVohFGeZXXmsnKwnu" # OpenAI Project API Key Scanner
    openai_named_project_key  = "HHSUDukno2PanQ3oq825Os" # OpenAI Named Project API Key Scanner
    openai_user_key           = "SKnoler13CPaqwVlO0Emfm" # OpenAI User API Key Scanner
    openai_legacy_user_key    = "rvKsLBef1RFIf8h7purDSh" # OpenAI Legacy User API Key Scanner
    openai_admin_key          = "tS3K93C0dI0KswtL2SxChW" # OpenAI Admin API Key Scanner
    openai_service_account    = "RlTHiOj5ZIYGS9VWgoWX0P" # OpenAI Service Account API Key Scanner
    anthropic_key             = "8cNQIUw5klcCOILjt4JWe0" # Anthropic's Claude API Key Scanner
    stripe_secret_key         = "S0j4p-aLSMmV2Qd6q53_jA" # Stripe Secret API Key Scanner
    stripe_restricted_key     = "0Ir-CDzMQQ2i9BfsFkW9Mg" # Stripe Restricted API Key Scanner
    stripe_webhook_secret     = "8jW4O4hsMDVeNxF8umncO8" # Stripe Webhook Signing Secret Scanner
    spain_identity_number     = "lUJtev50Z6VLq6fnU8asne" # Spain Personal Identification Number Scanner (DNI, NIE, NIF)
    spain_social_security_num = "YpOGUIsQTb0wFcQKnARJ9O" # Spain Social Security Number Scanner
  }

  # Reglas propias, para lo que la biblioteca no cubre como queremos.
  sds_custom_rules = {
    # El token de acceso de Meta (Graph API, WhatsApp, Instagram): empieza por
    # `EAA`. R19 no lo encontró en la biblioteca; la biblioteca tiene un
    # «Facebook Access Token Scanner», con palabras clave de contexto. La regla
    # propia no las exige: un token citado en un error, sin la palabra
    # «token» cerca, también se tapa.
    meta_access_token = {
      pattern     = "EAA[A-Za-z0-9]{20,}"
      description = "Token de acceso de Meta (Graph API, WhatsApp, Instagram)."
    }
  }
}

data "datadog_sensitive_data_scanner_standard_pattern" "library" {
  for_each = local.sds_library_rules

  standard_pattern_id = each.value
}

resource "datadog_sensitive_data_scanner_rule" "library" {
  for_each = local.sds_library_rules

  # El nombre y la descripción, los del patrón: la API rechaza otros (400,
  # 2026-12-09). La clave de cada regla va en el texto de sustitución.
  name                = data.datadog_sensitive_data_scanner_standard_pattern.library[each.key].name
  description         = data.datadog_sensitive_data_scanner_standard_pattern.library[each.key].description
  group_id            = datadog_sensitive_data_scanner_group.nexus.id
  standard_pattern_id = data.datadog_sensitive_data_scanner_standard_pattern.library[each.key].id
  is_enabled          = true

  text_replacement {
    type               = "replacement_string"
    replacement_string = "[redacted:${each.key}]"
    should_save_match  = false
  }
}

resource "datadog_sensitive_data_scanner_rule" "custom" {
  for_each = local.sds_custom_rules

  name        = each.key
  description = each.value.description
  group_id    = datadog_sensitive_data_scanner_group.nexus.id
  pattern     = each.value.pattern
  is_enabled  = true

  text_replacement {
    type               = "replacement_string"
    replacement_string = "[redacted:${each.key}]"
    should_save_match  = false
  }
}
