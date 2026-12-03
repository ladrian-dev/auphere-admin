"""Spec 017 (R5.1, R5.2, R5.6): cómo se llama cada capacidad para un partner.

Un partner no distingue una herramienta de una habilidad, y `booking.create`
no le dice nada. Aquí el catálogo interno se convierte en algo que se puede
leer sin saber cómo está hecho por dentro: un nombre de negocio, una
descripción, la función a la que pertenece y para qué sectores es.

Tres reglas que este fichero cumple y que sus tests fijan:

- **Nada desaparece por no estar traducido.** Una capacidad que el catálogo
  añada antes que este mapa se enseña con su nombre técnico, en «Otras».
  Esconderla sería peor que enseñarla fea.
- **La función es la pregunta del negocio**, no la del código: «Citas»,
  «Pedidos», «Mensajes», «Escalado», «Conocimiento», «Otras».
- **El sector sale de las etiquetas que nombran un vertical.** `booking`
  dice lo que hace; `barbershop` dice para quién es. Solo las segundas
  filtran.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final, Literal, TypedDict

Kind = Literal["tool", "skill"]
Function = Literal["appointments", "orders", "messages", "escalation", "knowledge", "other"]

FUNCTIONS: tuple[Function, ...] = (
    "appointments",
    "orders",
    "messages",
    "escalation",
    "knowledge",
    "other",
)


class CapabilityName(TypedDict, total=False):
    name: dict[str, str]
    description: dict[str, str]
    function: Function
    #: Solo para habilidades, que no traen etiquetas de catálogo; las
    #: herramientas lo deducen de las suyas.
    sectors: list[str]
    #: La integración que hace falta cuando el catálogo no la enlaza por
    #: `connector_id`: hoy, el catálogo de Meta del canal (``channel_catalog``).
    requires: str


def _t(
    es_name: str,
    en_name: str,
    es_desc: str,
    en_desc: str,
    function: Function,
    sectors: list[str] | None = None,
    requires: str | None = None,
) -> CapabilityName:
    entry: CapabilityName = {
        "name": {"es": es_name, "en": en_name},
        "description": {"es": es_desc, "en": en_desc},
        "function": function,
    }
    if sectors is not None:
        entry["sectors"] = sectors
    if requires is not None:
        entry["requires"] = requires
    return entry


#: Los verticales que el producto reconoce, tomados de las plantillas de
#: siembra. Una etiqueta de catálogo solo nombra un sector si está aquí.
VERTICALS: frozenset[str] = frozenset(
    {
        "barbershop",
        "beauty_salon",
        "clinica",
        "cobranza",
        "dental",
        "inventario",
        "medspa",
        "nail_studio",
        "restaurante",
        "spa",
        "woocommerce_sales",
    }
)

CAPABILITY_NAMES: dict[tuple[Kind, str], CapabilityName] = {
    # ── Catálogo de Meta (spec 022) — solo con catálogo enlazado ─────
    ("tool", "catalog.search_products"): _t(
        "Buscar en el catálogo",
        "Search the catalogue",
        "Encuentra productos del catálogo de Meta por nombre, con precio y disponibilidad.",
        "Finds products in the Meta catalogue by name, with price and availability.",
        "orders",
        requires="channel_catalog",
    ),
    ("tool", "catalog.get_product"): _t(
        "Enviar productos del catálogo",
        "Send catalogue products",
        "Lee la ficha de un producto y la manda como tarjeta de WhatsApp, con foto y precio.",
        "Reads a product's details and sends it as a WhatsApp card, with photo and price.",
        "orders",
        requires="channel_catalog",
    ),
    # ── Citas ──────────────────────────────────────────────────────────
    # Spec 048: ``booking.*`` está retirada (no se ofrece); el nombre se queda
    # para lo que todavía la lleva hasta el borrado final.
    ("tool", "booking.create_appointment"): _t(
        "Reservar una cita",
        "Book an appointment",
        "Deja la cita puesta en la agenda del negocio.",
        "Puts the appointment in the business's calendar.",
        "appointments",
    ),
    ("tool", "booking.check_availability"): _t(
        "Consultar disponibilidad",
        "Check availability",
        "Mira qué huecos quedan antes de proponer nada.",
        "Looks at what slots are free before proposing anything.",
        "appointments",
    ),
    ("tool", "booking.modify_appointment"): _t(
        "Cambiar una cita",
        "Change an appointment",
        "Mueve una cita ya reservada a otro hueco.",
        "Moves an existing appointment to another slot.",
        "appointments",
    ),
    ("tool", "booking.cancel_appointment"): _t(
        "Cancelar una cita",
        "Cancel an appointment",
        "Anula una cita y libera el hueco.",
        "Cancels an appointment and frees the slot.",
        "appointments",
    ),
    # Spec 043 — Reservas: la agenda que el negocio ve en su consola.
    ("tool", "reservas.services"): _t(
        "Ver qué se puede reservar",
        "See what can be booked",
        "Lee los servicios, su duración y quién los hace, o el máximo por grupo.",
        "Reads the services, how long they take and who does them, or the largest group.",
        "appointments",
    ),
    ("tool", "reservas.find_slots"): _t(
        "Buscar huecos libres",
        "Find free times",
        "Mira los huecos reales del día, dentro del horario del negocio.",
        "Looks up the real free times of a day, within the business's hours.",
        "appointments",
    ),
    ("tool", "reservas.create"): _t(
        "Reservar",
        "Book",
        "Deja la reserva en la agenda del negocio, sin pisar otra.",
        "Puts the booking in the business's agenda, never on top of another.",
        "appointments",
    ),
    ("tool", "reservas.list_mine"): _t(
        "Consultar las reservas de quien escribe",
        "Look up the writer's bookings",
        "Dice qué reservas tiene la persona con la que habla, y solo las suyas.",
        "Says which bookings the person it is talking to has, and only theirs.",
        "appointments",
    ),
    ("tool", "reservas.reschedule"): _t(
        "Mover una reserva",
        "Move a booking",
        "Cambia la hora de una reserva de quien escribe a otro hueco libre.",
        "Moves a booking of the writer to another free time.",
        "appointments",
    ),
    ("tool", "reservas.cancel"): _t(
        "Cancelar una reserva",
        "Cancel a booking",
        "Anula una reserva de quien escribe y ofrece el hueco a la lista de espera.",
        "Cancels a booking of the writer and offers the time to the waitlist.",
        "appointments",
    ),
    ("tool", "reservas.confirm_attendance"): _t(
        "Confirmar la asistencia",
        "Confirm attendance",
        "Anota la respuesta al recordatorio: viene o no viene.",
        "Records the answer to the reminder: coming or not.",
        "appointments",
    ),
    ("tool", "reservas.join_waitlist"): _t(
        "Apuntar en la lista de espera",
        "Add to the waitlist",
        "Apunta a quien escribe para avisarle si se libera un hueco.",
        "Adds the writer to be told when a time frees up.",
        "appointments",
    ),
    ("tool", "reservas.answer_offer"): _t(
        "Responder a un hueco ofrecido",
        "Answer an offered time",
        "Reserva el hueco que se le ofreció si lo acepta a tiempo.",
        "Books the offered time if they accept it in time.",
        "appointments",
    ),
    ("tool", "booking.get_appointments"): _t(
        "Consultar las citas de un cliente",
        "Look up a client's appointments",
        "Dice qué citas tiene un cliente y cuándo.",
        "Says which appointments a client has and when.",
        "appointments",
    ),
    ("tool", "queue.join_queue"): _t(
        "Apuntarse a la fila",
        "Join the queue",
        "Mete al cliente en la fila de espera sin cita.",
        "Puts the client in the walk-in queue.",
        "appointments",
    ),
    ("tool", "queue.get_position"): _t(
        "Decir el puesto en la fila",
        "Say the place in the queue",
        "Dice cuántos hay delante.",
        "Says how many people are ahead.",
        "appointments",
    ),
    ("tool", "queue.get_estimated_wait"): _t(
        "Decir cuánto falta",
        "Say how long the wait is",
        "Calcula la espera con la fila de ese momento.",
        "Works out the wait from the queue at that moment.",
        "appointments",
    ),
    ("tool", "queue.check_in"): _t(
        "Registrar la llegada",
        "Check someone in",
        "Marca que el cliente ya está en el local.",
        "Marks that the client has arrived.",
        "appointments",
    ),
    ("tool", "queue.remove_from_queue"): _t(
        "Sacar de la fila",
        "Take out of the queue",
        "Quita al cliente de la espera.",
        "Removes the client from the queue.",
        "appointments",
    ),
    # ── Pedidos y cobros ───────────────────────────────────────────────
    # ── Revisión de pagos (spec 025) ─────────────────────────────────
    ("tool", "payments.request_review"): _t(
        "Pedir revisión de un pago",
        "Ask for a payment review",
        "Manda el comprobante al equipo con botones para confirmar o rechazar el pago.",
        "Sends the receipt to the team with buttons to confirm or reject the payment.",
        "orders",
    ),
    ("tool", "woocommerce.build_checkout_link"): _t(
        "Mandar un enlace de pago",
        "Send a payment link",
        "Crea el pedido en la tienda y manda el enlace para pagarlo.",
        "Creates the order in the store and sends the link to pay it.",
        "orders",
    ),
    ("tool", "inventory.search_products"): _t(
        "Buscar productos",
        "Search products",
        "Busca en el catálogo por lo que pide el cliente.",
        "Searches the catalogue for what the client asks.",
        "orders",
    ),
    ("tool", "inventory.get_product"): _t(
        "Consultar un producto",
        "Look up a product",
        "Dice precio y detalles de un producto.",
        "Says a product's price and details.",
        "orders",
    ),
    ("tool", "inventory.check_stock"): _t(
        "Consultar el stock",
        "Check stock",
        "Dice cuántas unidades quedan.",
        "Says how many units are left.",
        "orders",
    ),
    ("tool", "inventory.low_stock"): _t(
        "Avisar de stock bajo",
        "Flag low stock",
        "Lista lo que está a punto de agotarse.",
        "Lists what is about to run out.",
        "orders",
    ),
    # Spec 061 (enmienda del 2026-11-16): Quédate, sobre su API del agente.
    ("tool", "quedate.list_locations"): _t(
        "Consultar ubicaciones de Quédate",
        "Look up Quédate locations",
        "Lista estados, ciudades y sectores válidos para un anuncio.",
        "Lists the valid states, cities and sectors for a listing.",
        "other",
    ),
    ("tool", "quedate.listing_options"): _t(
        "Ver las opciones de un anuncio",
        "See listing options",
        "Da tipos de alojamiento, comodidades y la tasa BCV del día.",
        "Gives property types, amenities and today's BCV rate.",
        "other",
    ),
    ("tool", "quedate.search_listings"): _t(
        "Buscar alojamientos en Quédate",
        "Search stays on Quédate",
        "Busca alojamientos publicados por zona, fechas y huéspedes.",
        "Searches published stays by area, dates and guests.",
        "other",
    ),
    ("tool", "quedate.get_listing"): _t(
        "Ver un alojamiento de Quédate",
        "View a Quédate stay",
        "Da el detalle de un alojamiento y sus fechas ocupadas.",
        "Gives a stay's details and its taken dates.",
        "other",
    ),
    ("tool", "quedate.quote_stay"): _t(
        "Cotizar una estadía",
        "Price a stay",
        "Calcula el total en dólares y bolívares con la tasa BCV.",
        "Works out the total in dollars and bolívares at the BCV rate.",
        "other",
    ),
    ("tool", "quedate.booking_settings"): _t(
        "Ver cómo se reserva en Quédate",
        "See how Quédate takes bookings",
        "Dice si la reserva es inmediata o por solicitud.",
        "Says whether booking is instant or by request.",
        "other",
    ),
    ("tool", "quedate.recent_photos"): _t(
        "Ver las fotos que mandó quien escribe",
        "See the photos the writer sent",
        "Lista las fotos de las últimas 24 horas para elegir cuáles subir.",
        "Lists the last 24 hours' photos to choose which to upload.",
        "other",
    ),
    ("tool", "quedate.register_me"): _t(
        "Dar de alta como anfitriona a quien escribe",
        "Sign up the writer as a host",
        "Crea su cuenta de anfitriona en Quédate con sus datos y su documento.",
        "Creates their Quédate host account with their details and ID.",
        "other",
    ),
    ("tool", "quedate.my_host"): _t(
        "Ver la cuenta de anfitriona de quien escribe",
        "View the writer's host account",
        "Dice si está vinculada, si verificó su identidad y cuántos anuncios tiene.",
        "Says whether it is linked, verified and how many listings it has.",
        "other",
    ),
    ("tool", "quedate.my_verification_link"): _t(
        "Mandar el enlace de verificación",
        "Send the verification link",
        "Da el enlace para que verifique su identidad en Quédate.",
        "Gives the link to verify their identity on Quédate.",
        "other",
    ),
    ("tool", "quedate.upload_my_identity"): _t(
        "Subir el documento de quien escribe",
        "Upload the writer's ID",
        "Sube la foto de su documento y su selfi, elegidas por la persona.",
        "Uploads their ID photo and selfie, as the person chose.",
        "other",
    ),
    ("tool", "quedate.create_my_listing"): _t(
        "Crear un anuncio de quien escribe",
        "Create the writer's listing",
        "Crea un anuncio en borrador a nombre de la persona que escribe.",
        "Creates a draft listing in the name of the person writing.",
        "other",
    ),
    ("tool", "quedate.add_my_listing_photos"): _t(
        "Subir fotos al anuncio de quien escribe",
        "Add photos to the writer's listing",
        "Sube a su anuncio las fotos que eligió. No se pueden quitar después.",
        "Uploads the photos they chose to their listing. They cannot be removed later.",
        "other",
    ),
    ("tool", "quedate.submit_my_listing"): _t(
        "Mandar a revisión el anuncio de quien escribe",
        "Send the writer's listing for review",
        "Lo manda a revisión de Quédate, que lo publica si lo aprueba.",
        "Sends it to Quédate's review, which publishes it if approved.",
        "other",
    ),
    ("tool", "quedate.hide_my_listing"): _t(
        "Ocultar el anuncio de quien escribe",
        "Hide the writer's listing",
        "Deja de mostrarlo. Quédate no borra anuncios.",
        "Stops showing it. Quédate does not delete listings.",
        "other",
    ),
    ("tool", "quedate.my_listings"): _t(
        "Ver los anuncios de quien escribe",
        "View the writer's listings",
        "Lista sus anuncios de Quédate y en qué estado están.",
        "Lists their Quédate listings and their status.",
        "other",
    ),
    ("tool", "quedate.list_hosts"): _t(
        "Ver todos los anfitriones",
        "View all hosts",
        "Lista los anfitriones que creó la clave del negocio.",
        "Lists the hosts the business's key created.",
        "other",
    ),
    ("tool", "quedate.get_host"): _t(
        "Ver un anfitrión",
        "View a host",
        "Da contacto, verificación y anuncios de un anfitrión del negocio.",
        "Gives a business host's contact, verification and listings.",
        "other",
    ),
    ("tool", "quedate.create_host"): _t(
        "Dar de alta a un anfitrión",
        "Sign up a host",
        "Crea en Quédate la cuenta de anfitrión de otra persona.",
        "Creates someone else's host account on Quédate.",
        "other",
    ),
    ("tool", "quedate.host_verification_link"): _t(
        "Pedir el enlace de verificación de un anfitrión",
        "Get a host's verification link",
        "Da el enlace para que un anfitrión verifique su identidad.",
        "Gives the link for a host to verify their identity.",
        "other",
    ),
    ("tool", "quedate.upload_host_identity"): _t(
        "Subir el documento de un anfitrión",
        "Upload a host's ID",
        "Sube la foto del documento y el selfi de un anfitrión del negocio.",
        "Uploads a business host's ID photo and selfie.",
        "other",
    ),
    ("tool", "quedate.list_listings"): _t(
        "Ver todos los anuncios",
        "View all listings",
        "Lista los anuncios del negocio, de todos o de un anfitrión.",
        "Lists the business's listings, all or one host's.",
        "other",
    ),
    ("tool", "quedate.get_managed_listing"): _t(
        "Ver un anuncio del negocio",
        "View a business listing",
        "Da el estado y el anfitrión de un anuncio.",
        "Gives a listing's status and host.",
        "other",
    ),
    ("tool", "quedate.create_listing"): _t(
        "Crear un anuncio para un anfitrión",
        "Create a listing for a host",
        "Crea un anuncio en borrador para un anfitrión del negocio.",
        "Creates a draft listing for a business host.",
        "other",
    ),
    ("tool", "quedate.add_listing_photos"): _t(
        "Subir fotos a un anuncio",
        "Add photos to a listing",
        "Sube fotos de la conversación a un anuncio. No se pueden quitar después.",
        "Uploads photos from the conversation to a listing. They cannot be removed later.",
        "other",
    ),
    ("tool", "quedate.submit_listing"): _t(
        "Mandar un anuncio a revisión",
        "Send a listing for review",
        "Lo manda a revisión de Quédate, que lo publica si lo aprueba.",
        "Sends it to Quédate's review, which publishes it if approved.",
        "other",
    ),
    ("tool", "quedate.hide_listing"): _t(
        "Ocultar un anuncio",
        "Hide a listing",
        "Deja de mostrarlo. Quédate no borra anuncios.",
        "Stops showing it. Quédate does not delete listings.",
        "other",
    ),
    ("tool", "billing.find_client"): _t(
        "Buscar un cliente",
        "Find a client",
        "Encuentra la ficha de cobro de un cliente.",
        "Finds a client's billing record.",
        "orders",
    ),
    ("tool", "billing.get_account"): _t(
        "Consultar una cuenta",
        "Look up an account",
        "Dice el estado de una cuenta de cobro.",
        "Says the state of a billing account.",
        "orders",
    ),
    ("tool", "billing.get_my_debt"): _t(
        "Decirle al cliente lo que debe",
        "Tell the client what they owe",
        "Responde el saldo pendiente de quien pregunta.",
        "Answers the outstanding balance of whoever asks.",
        "orders",
    ),
    ("tool", "billing.get_debtor_by_phone"): _t(
        "Buscar una deuda por teléfono",
        "Find a debt by phone",
        "Identifica al deudor por su número.",
        "Identifies the debtor by their number.",
        "orders",
    ),
    ("tool", "billing.list_overdue"): _t(
        "Listar los pagos vencidos",
        "List overdue payments",
        "Saca quién debe y desde cuándo.",
        "Lists who owes and since when.",
        "orders",
    ),
    ("tool", "billing.create_account"): _t(
        "Crear una cuenta de cobro",
        "Create a billing account",
        "Abre la ficha de cobro de un cliente nuevo.",
        "Opens the billing record of a new client.",
        "orders",
    ),
    ("tool", "billing.update_account"): _t(
        "Actualizar una cuenta",
        "Update an account",
        "Corrige los datos de una cuenta de cobro.",
        "Corrects the details of a billing account.",
        "orders",
    ),
    ("tool", "billing.add_charge"): _t(
        "Añadir un cargo",
        "Add a charge",
        "Suma un importe a lo que el cliente debe.",
        "Adds an amount to what the client owes.",
        "orders",
    ),
    ("tool", "billing.apply_discount"): _t(
        "Aplicar un descuento",
        "Apply a discount",
        "Rebaja lo que el cliente debe.",
        "Reduces what the client owes.",
        "orders",
    ),
    ("tool", "billing.register_payment"): _t(
        "Registrar un pago",
        "Register a payment",
        "Anota que el cliente ha pagado.",
        "Records that the client has paid.",
        "orders",
    ),
    ("tool", "billing.update_status"): _t(
        "Cambiar el estado de un cobro",
        "Change a charge's status",
        "Marca un cobro como pagado, pendiente o anulado.",
        "Marks a charge as paid, pending or void.",
        "orders",
    ),
    ("tool", "billing.send_reminders"): _t(
        "Mandar recordatorios de pago",
        "Send payment reminders",
        "Avisa a quien tiene un pago pendiente.",
        "Nudges whoever has a payment outstanding.",
        "orders",
    ),
    # Spec 089: the official figures and the global payment.
    ("tool", "billing.portfolio_summary"): _t(
        "Ver el total de la cartera",
        "See the portfolio total",
        "Dice cuánto se debe en total y quién debe más.",
        "Says how much is owed in total and who owes the most.",
        "orders",
    ),
    ("tool", "billing.collection_kpis"): _t(
        "Ver lo facturado y cobrado",
        "See what was billed and collected",
        "Dice lo emitido y lo cobrado en un periodo.",
        "Says what was billed and collected in a period.",
        "orders",
    ),
    ("tool", "billing.client_balance"): _t(
        "Consultar lo que debe un cliente",
        "Look up what a client owes",
        "Busca a un cliente por nombre, teléfono o cédula y dice su saldo.",
        "Finds a client by name, phone or ID and says their balance.",
        "orders",
    ),
    ("tool", "billing.register_global_payment"): _t(
        "Registrar un abono a un cliente",
        "Register a payment from a client",
        "Anota un pago y lo reparte entre sus cuentas pendientes.",
        "Records a payment and spreads it over their pending accounts.",
        "orders",
    ),
    ("tool", "woocommerce.list_products"): _t(
        "Listar productos de la tienda",
        "List the shop's products",
        "Saca el catálogo de la tienda del cliente.",
        "Pulls the client's shop catalogue.",
        "orders",
    ),
    ("tool", "woocommerce.get_product"): _t(
        "Consultar un producto de la tienda",
        "Look up a shop product",
        "Dice precio, stock y detalles de un producto.",
        "Says a product's price, stock and details.",
        "orders",
    ),
    ("tool", "woocommerce.list_product_variations"): _t(
        "Ver tallas y variantes",
        "See sizes and variants",
        "Lista las variantes de un producto: talla, color, formato.",
        "Lists a product's variants: size, colour, format.",
        "orders",
    ),
    ("tool", "woocommerce.list_categories"): _t(
        "Ver las categorías de la tienda",
        "See the shop's categories",
        "Dice cómo está organizado el catálogo.",
        "Says how the catalogue is organised.",
        "orders",
    ),
    ("tool", "woocommerce.list_orders"): _t(
        "Listar pedidos",
        "List orders",
        "Saca los pedidos de la tienda.",
        "Pulls the shop's orders.",
        "orders",
    ),
    ("tool", "woocommerce.get_order"): _t(
        "Consultar un pedido",
        "Look up an order",
        "Dice por dónde va un pedido y qué lleva.",
        "Says where an order stands and what is in it.",
        "orders",
    ),
    ("tool", "woocommerce.list_customers"): _t(
        "Listar clientes de la tienda",
        "List shop customers",
        "Saca los clientes registrados en la tienda.",
        "Pulls the customers registered in the shop.",
        "orders",
    ),
    ("tool", "woocommerce.get_customer"): _t(
        "Consultar un cliente de la tienda",
        "Look up a shop customer",
        "Dice los datos y los pedidos de un cliente.",
        "Says a customer's details and orders.",
        "orders",
    ),
    ("tool", "woocommerce.create_order"): _t(
        "Crear un pedido",
        "Create an order",
        "Deja el pedido hecho en la tienda.",
        "Places the order in the shop.",
        "orders",
    ),
    ("tool", "woocommerce.update_order"): _t(
        "Cambiar un pedido",
        "Change an order",
        "Corrige lo que lleva un pedido antes de enviarlo.",
        "Corrects what an order contains before it ships.",
        "orders",
    ),
    ("tool", "woocommerce.update_order_status"): _t(
        "Cambiar el estado de un pedido",
        "Change an order's status",
        "Marca un pedido como pagado, enviado o cancelado.",
        "Marks an order as paid, shipped or cancelled.",
        "orders",
    ),
    ("tool", "woocommerce.add_order_note"): _t(
        "Añadir una nota a un pedido",
        "Add a note to an order",
        "Deja escrito algo en el pedido para el negocio.",
        "Writes something on the order for the business.",
        "orders",
    ),
    # ── Mensajes ───────────────────────────────────────────────────────
    ("tool", "notification.send_text"): _t(
        "Enviar un mensaje",
        "Send a message",
        "Manda texto al cliente por el canal.",
        "Sends text to the client through the channel.",
        "messages",
    ),
    ("tool", "notification.send_template"): _t(
        "Enviar una plantilla de WhatsApp",
        "Send a WhatsApp template",
        "Manda uno de los mensajes que Meta tiene aprobados.",
        "Sends one of the messages Meta has approved.",
        "messages",
    ),
    ("tool", "notification.send_image"): _t(
        "Enviar una imagen",
        "Send an image",
        "Manda una foto al cliente.",
        "Sends a photo to the client.",
        "messages",
    ),
    ("tool", "notification.send_document"): _t(
        "Enviar un documento",
        "Send a document",
        "Manda un PDF o un fichero.",
        "Sends a PDF or a file.",
        "messages",
    ),
    ("tool", "notification.send_audio"): _t(
        "Enviar un audio",
        "Send audio",
        "Manda una nota de voz.",
        "Sends a voice note.",
        "messages",
    ),
    ("tool", "notification.send_video"): _t(
        "Enviar un vídeo",
        "Send a video",
        "Manda un vídeo al cliente.",
        "Sends a video to the client.",
        "messages",
    ),
    ("tool", "notification.send_location"): _t(
        "Enviar una ubicación",
        "Send a location",
        "Manda el punto del mapa donde está el negocio.",
        "Sends the map point where the business is.",
        "messages",
    ),
    ("tool", "notification.send_reaction"): _t(
        "Reaccionar a un mensaje",
        "React to a message",
        "Pone un emoji sobre lo que el cliente escribió.",
        "Puts an emoji on what the client wrote.",
        "messages",
    ),
    ("tool", "notification.schedule_reminder"): _t(
        "Programar un recordatorio",
        "Schedule a reminder",
        "Deja preparado un aviso para más tarde.",
        "Leaves a reminder ready for later.",
        "messages",
    ),
    ("tool", "notification.cancel_scheduled"): _t(
        "Cancelar un aviso programado",
        "Cancel a scheduled reminder",
        "Retira un recordatorio que aún no ha salido.",
        "Withdraws a reminder that has not gone out yet.",
        "messages",
    ),
    ("tool", "response.send_interactive"): _t(
        "Enviar botones o una lista",
        "Send buttons or a list",
        "Da a elegir sin que el cliente tenga que escribir.",
        "Offers choices so the client need not type.",
        "messages",
    ),
    # ── Escalado ───────────────────────────────────────────────────────
    ("tool", "escalate.escalate_to_human"): _t(
        "Pasar a una persona",
        "Hand over to a human",
        "Avisa al equipo y deja de responder.",
        "Alerts the team and stops answering.",
        "escalation",
    ),
    ("tool", "operator.consult_owner"): _t(
        "Preguntar al responsable",
        "Ask the owner",
        "Consulta una duda al negocio sin cortar la conversación.",
        "Asks the business a question without dropping the conversation.",
        "escalation",
    ),
    # Spec 047 (requisito 53): la pone y la quita la sección «Recepción».
    ("tool", "reception.handoff"): _t(
        "Pasar a otro agente",
        "Hand over to another agent",
        "Recepción pasa la conversación al agente que toca, en el mismo número.",
        "Reception hands the conversation to the right agent, on the same number.",
        "escalation",
    ),
    # ── Otras ──────────────────────────────────────────────────────────
    ("tool", "client.get_history"): _t(
        "Consultar el historial del cliente",
        "Look up a client's history",
        "Recuerda lo que ese cliente ha hecho antes.",
        "Remembers what that client has done before.",
        "other",
    ),
    ("tool", "client.get_preferences"): _t(
        "Consultar las preferencias del cliente",
        "Look up client preferences",
        "Dice lo que ese cliente suele pedir.",
        "Says what that client usually asks for.",
        "other",
    ),
    ("tool", "client.update_preferences"): _t(
        "Guardar las preferencias del cliente",
        "Save client preferences",
        "Anota una preferencia para la próxima vez.",
        "Notes a preference for next time.",
        "other",
    ),
    ("tool", "commission.calculate_commission"): _t(
        "Calcular una comisión",
        "Work out a commission",
        "Saca la comisión de un servicio.",
        "Works out the commission on a service.",
        "other",
    ),
    ("tool", "commission.get_barber_earnings"): _t(
        "Consultar lo que ha ganado un profesional",
        "Look up a professional's earnings",
        "Dice cuánto lleva ganado en el periodo.",
        "Says how much they have earned in the period.",
        "other",
    ),
    ("tool", "commission.get_daily_report"): _t(
        "Ver el informe del día",
        "See the day's report",
        "Resume lo facturado en la jornada.",
        "Sums up what was billed during the day.",
        "other",
    ),
    # ── Stripe, Calendly y HubSpot (spec 023) — la lista cerrada ───────
    # La clave es el slug del proveedor, que es el ``tool_catalog.name`` de
    # un conector dinámico. Toda entrada de ``toolkits.TOOLKIT_ALLOWLISTS``
    # tiene la suya; el test de la lista lo exige.
    ("tool", "STRIPE_SEARCH_CUSTOMERS"): _t(
        "Buscar un cliente en Stripe",
        "Find a customer in Stripe",
        "Encuentra a un cliente por su nombre o su correo.",
        "Finds a customer by name or email.",
        "orders",
    ),
    ("tool", "STRIPE_SEARCH_PAYMENT_INTENTS"): _t(
        "Ver el estado de un cobro",
        "Check a payment's status",
        "Busca los cobros de un cliente y dice si cada uno está pagado, pendiente o fallido.",
        "Looks up a customer's payments and says whether each one is paid, pending or failed.",
        "orders",
    ),
    ("tool", "STRIPE_RETRIEVE_PAYMENT_INTENT"): _t(
        "Ver el detalle de un cobro",
        "See a payment's details",
        "Lee un cobro concreto: importe, fecha y estado.",
        "Reads one payment: amount, date and status.",
        "orders",
    ),
    ("tool", "STRIPE_LIST_INVOICES"): _t(
        "Ver las facturas de un cliente",
        "See a customer's invoices",
        "Lista las facturas de un cliente y cuáles siguen sin pagar.",
        "Lists a customer's invoices and which ones are still unpaid.",
        "orders",
    ),
    ("tool", "STRIPE_LIST_PAYMENT_LINKS"): _t(
        "Ver los enlaces de pago",
        "See the payment links",
        "Lista los enlaces de pago que el negocio ya tiene, para mandar el que toca.",
        "Lists the payment links the business already has, to send the right one.",
        "orders",
    ),
    ("tool", "STRIPE_LIST_PRODUCTS"): _t(
        "Consultar productos",
        "Look up products",
        "Lista los productos que el negocio vende en Stripe.",
        "Lists the products the business sells in Stripe.",
        "orders",
    ),
    ("tool", "STRIPE_LIST_PRICES"): _t(
        "Consultar precios",
        "Look up prices",
        "Dice cuánto cuesta cada producto.",
        "Says what each product costs.",
        "orders",
    ),
    ("tool", "STRIPE_LIST_REFUNDS"): _t(
        "Ver reembolsos",
        "See refunds",
        "Lista los reembolsos hechos y en qué estado están.",
        "Lists the refunds made and their state.",
        "orders",
    ),
    ("tool", "STRIPE_CREATE_CUSTOMER"): _t(
        "Dar de alta un cliente en Stripe",
        "Add a customer in Stripe",
        "Crea la ficha de un cliente nuevo para poder cobrarle.",
        "Creates a new customer so they can be charged.",
        "orders",
    ),
    ("tool", "STRIPE_CREATE_PAYMENT_LINK"): _t(
        "Crear un enlace de pago",
        "Create a payment link",
        "Genera un enlace de pago nuevo para un producto o un importe.",
        "Generates a new payment link for a product or an amount.",
        "orders",
    ),
    ("tool", "STRIPE_CREATE_REFUND"): _t(
        "Reembolsar un cobro",
        "Refund a payment",
        "Devuelve el dinero de un cobro, entero o en parte.",
        "Returns the money of a payment, in full or in part.",
        "orders",
    ),
    ("tool", "STRIPE_SEND_INVOICE"): _t(
        "Enviar una factura",
        "Send an invoice",
        "Manda una factura al cliente por correo para que la pague.",
        "Emails an invoice to the customer so they can pay it.",
        "orders",
    ),
    ("tool", "CALENDLY_WHO_AM_I"): _t(
        "Identificar la agenda conectada",
        "Identify the connected calendar",
        "Sabe de quién es la agenda de Calendly conectada; hace falta para consultar lo demás.",
        "Knows whose Calendly calendar is connected; needed before anything else can be looked up.",
        "appointments",
    ),
    ("tool", "CALENDLY_LIST_EVENT_TYPES"): _t(
        "Ver los tipos de cita",
        "See the appointment types",
        "Lista los servicios que se pueden reservar y cuánto dura cada uno.",
        "Lists the services that can be booked and how long each one takes.",
        "appointments",
    ),
    ("tool", "CALENDLY_LIST_EVENT_TYPE_AVAILABLE_TIMES"): _t(
        "Consultar huecos en Calendly",
        "Check free slots in Calendly",
        "Dice qué horas quedan libres para un tipo de cita en unos días.",
        "Says which times are free for an appointment type over a few days.",
        "appointments",
    ),
    ("tool", "CALENDLY_LIST_SCHEDULED_EVENTS"): _t(
        "Ver las citas reservadas",
        "See booked appointments",
        "Lista las citas que ya están reservadas en un periodo.",
        "Lists the appointments already booked in a period.",
        "appointments",
    ),
    ("tool", "CALENDLY_GET_EVENT"): _t(
        "Ver una cita",
        "See an appointment",
        "Lee una cita concreta: cuándo es, dónde y con quién.",
        "Reads one appointment: when, where and with whom.",
        "appointments",
    ),
    ("tool", "CALENDLY_LIST_EVENT_INVITEES"): _t(
        "Ver quién tiene la cita",
        "See who holds the appointment",
        "Dice quién reservó una cita y con qué contacto.",
        "Says who booked an appointment and their contact details.",
        "appointments",
    ),
    ("tool", "CALENDLY_LIST_USER_BUSY_TIMES"): _t(
        "Ver cuándo está ocupado",
        "See when the calendar is busy",
        "Lista las horas ocupadas de la agenda en los próximos días.",
        "Lists the calendar's busy hours over the next few days.",
        "appointments",
    ),
    ("tool", "CALENDLY_POST_INVITEE"): _t(
        "Reservar una cita en Calendly",
        "Book an appointment in Calendly",
        "Reserva una cita a nombre del cliente en un hueco libre.",
        "Books an appointment for the client in a free slot.",
        "appointments",
    ),
    ("tool", "CALENDLY_CREATE_SINGLE_USE_SCHEDULING_LINK"): _t(
        "Crear un enlace de reserva",
        "Create a booking link",
        "Genera un enlace de un solo uso para que el cliente elija su hora.",
        "Generates a single-use link so the client can pick their time.",
        "appointments",
    ),
    ("tool", "CALENDLY_CANCEL_SCHEDULED_EVENT"): _t(
        "Cancelar una cita en Calendly",
        "Cancel an appointment in Calendly",
        "Cancela una cita reservada y avisa a quien la tenía.",
        "Cancels a booked appointment and notifies whoever had it.",
        "appointments",
    ),
    ("tool", "GOOGLECALENDAR_FIND_FREE_SLOTS"): _t(
        "Ver huecos libres en Google Calendar",
        "See free slots in Google Calendar",
        "Consulta qué horas están libres en el calendario del negocio.",
        "Checks which times are free in the business's calendar.",
        "appointments",
    ),
    ("tool", "GOOGLECALENDAR_CREATE_EVENT"): _t(
        "Crear una cita en Google Calendar",
        "Create an appointment in Google Calendar",
        "Añade la cita como un evento en el calendario del negocio.",
        "Adds the appointment as an event in the business's calendar.",
        "appointments",
    ),
    ("tool", "GOOGLECALENDAR_QUICK_ADD"): _t(
        "Apuntar una cita en Google Calendar",
        "Note an appointment in Google Calendar",
        "Añade la cita al calendario del negocio a partir de una frase con el día y la hora.",
        "Adds the appointment to the business's calendar from a sentence with the day and time.",
        "appointments",
    ),
    ("tool", "GOOGLECALENDAR_UPDATE_EVENT"): _t(
        "Cambiar una cita en Google Calendar",
        "Change an appointment in Google Calendar",
        "Mueve o corrige una cita que ya está en el calendario del negocio.",
        "Moves or corrects an appointment already in the business's calendar.",
        "appointments",
    ),
    ("tool", "HUBSPOT_SEARCH_CONTACTS"): _t(
        "Buscar un contacto",
        "Find a contact",
        "Encuentra a quien escribe por su teléfono, su correo o su nombre.",
        "Finds whoever is writing by phone, email or name.",
        "other",
    ),
    ("tool", "HUBSPOT_LIST_CONTACT_NOTES"): _t(
        "Ver las notas de un contacto",
        "See a contact's notes",
        "Lee lo que el negocio ha anotado sobre ese contacto.",
        "Reads what the business has noted about that contact.",
        "other",
    ),
    ("tool", "HUBSPOT_SEARCH_DEALS"): _t(
        "Buscar una oportunidad",
        "Find a deal",
        "Encuentra las oportunidades de venta abiertas con un contacto.",
        "Finds the open sales opportunities with a contact.",
        "other",
    ),
    ("tool", "HUBSPOT_GET_DEAL"): _t(
        "Ver una oportunidad",
        "See a deal",
        "Lee una oportunidad de venta: importe, fase y fecha prevista.",
        "Reads one sales opportunity: amount, stage and expected date.",
        "other",
    ),
    ("tool", "HUBSPOT_SEARCH_TICKETS"): _t(
        "Buscar una incidencia",
        "Find a support case",
        "Encuentra las incidencias abiertas de un contacto.",
        "Finds a contact's open support cases.",
        "other",
    ),
    ("tool", "HUBSPOT_GET_TICKET"): _t(
        "Ver una incidencia",
        "See a support case",
        "Lee una incidencia: qué pasó, en qué estado está y quién la lleva.",
        "Reads one support case: what happened, its state and who handles it.",
        "other",
    ),
    ("tool", "HUBSPOT_CREATE_CONTACT"): _t(
        "Dar de alta un contacto",
        "Add a contact",
        "Crea la ficha de alguien nuevo con su teléfono y su nombre.",
        "Creates a record for someone new with their phone and name.",
        "other",
    ),
    ("tool", "HUBSPOT_UPDATE_CONTACT"): _t(
        "Cambiar los datos de un contacto",
        "Update a contact's details",
        "Corrige el teléfono, el correo o el nombre de un contacto.",
        "Corrects a contact's phone, email or name.",
        "other",
    ),
    ("tool", "HUBSPOT_CREATE_NOTE"): _t(
        "Anotar en la ficha",
        "Add a note to the record",
        "Deja una nota en la ficha del contacto con lo que se habló.",
        "Leaves a note on the contact's record with what was discussed.",
        "other",
    ),
    ("tool", "HUBSPOT_CREATE_DEAL"): _t(
        "Abrir una oportunidad",
        "Open a deal",
        "Abre una oportunidad de venta para un contacto.",
        "Opens a sales opportunity for a contact.",
        "other",
    ),
    ("tool", "HUBSPOT_CREATE_TICKET"): _t(
        "Abrir una incidencia",
        "Open a support case",
        "Registra una incidencia para que alguien del negocio la atienda.",
        "Logs a support case for someone at the business to handle.",
        "other",
    ),
    # ── Habilidades ────────────────────────────────────────────────────
    ("skill", "escalation-policy"): _t(
        "Cuándo pasar a una persona",
        "When to hand over to a human",
        "Fija en qué casos el agente deja de responder y avisa al equipo.",
        "Sets when the agent stops answering and alerts the team.",
        "escalation",
        [],
    ),
    ("skill", "whatsapp-24h-window"): _t(
        "Respetar la ventana de 24 horas",
        "Respect the 24-hour window",
        "Evita escribir fuera del plazo que Meta permite sin plantilla.",
        "Avoids writing outside the window Meta allows without a template.",
        "messages",
        [],
    ),
    ("skill", "whatsapp-native-components"): _t(
        "Usar botones y listas de WhatsApp",
        "Use WhatsApp buttons and lists",
        "Elige el componente adecuado en vez de pedir que escriban.",
        "Picks the right component instead of asking people to type.",
        "messages",
        [],
    ),
    ("skill", "anti-hallucination-booking"): _t(
        "No confirmar una cita sin comprobarla",
        "Never confirm a booking without checking",
        "Prohíbe dar por hecha una reserva que el sistema no ha devuelto.",
        "Forbids treating a booking as done when the system has not returned it.",
        "appointments",
        [],
    ),
    ("skill", "pre-op-screening"): _t(
        "Preguntas antes de un tratamiento",
        "Questions before a treatment",
        "Cuestionario obligatorio antes de reservar un procedimiento.",
        "Mandatory questionnaire before booking a procedure.",
        "appointments",
        ["medspa", "clinica", "dental"],
    ),
    ("skill", "post-op-symptom-triage"): _t(
        "Triaje de síntomas tras un tratamiento",
        "Symptom triage after a treatment",
        "Clasifica en tres niveles y escala lo urgente.",
        "Sorts into three levels and escalates what is urgent.",
        "escalation",
        ["medspa", "clinica", "dental"],
    ),
    ("skill", "medical-claims-discipline"): _t(
        "No prometer resultados médicos",
        "Never promise medical outcomes",
        "Prohíbe afirmar lo que un tratamiento va a conseguir.",
        "Forbids claiming what a treatment will achieve.",
        "knowledge",
        ["medspa", "clinica", "dental"],
    ),
    ("skill", "phi-redaction"): _t(
        "No repetir datos clínicos",
        "Never repeat clinical data",
        "Impide que el agente escriba información clínica del paciente.",
        "Stops the agent writing a patient's clinical information.",
        "knowledge",
        ["medspa", "clinica", "dental"],
    ),
    ("skill", "aesthetic-procedures-kb"): _t(
        "Responder sobre los tratamientos",
        "Answer about the treatments",
        "Responde con el catálogo de procedimientos del negocio.",
        "Answers from the business's catalogue of procedures.",
        "knowledge",
        ["medspa", "beauty_salon", "spa"],
    ),
    ("skill", "before-after-photos"): _t(
        "Cómo tratar las fotos de antes y después",
        "How to handle before-and-after photos",
        "Fija qué hace el agente cuando le mandan o le piden fotos.",
        "Sets what the agent does when photos are sent or asked for.",
        "messages",
        ["medspa", "beauty_salon", "spa"],
    ),
}


# ── what each tool does (spec 047, amendment of 2026-10-30, requirement 65.5) ──

#: The actions an agent's text can promise. A promise is kept only by a tool that
#: does that action (:data:`TOOL_ACTIONS`), never by a tool that merely shares its
#: prefix: ``payments.request_review`` reviews a receipt, it neither charges nor
#: invoices; ``reservas.services`` lists services, it does not book.
Action = Literal[
    "book",
    "modify_booking",
    "charge",
    "collect",
    "invoice",
    "order",
    "modify_order",
    "send_media",
    "remind",
    "catalog",
]

#: What the console says after «No tenemos herramienta para: ».
ACTION_LABELS: Final[dict[Action, str]] = {
    "book": "reservar citas",
    "modify_booking": "cambiar o cancelar citas",
    "charge": "cobrar con tarjeta o con enlace de pago",
    "collect": "cobrar",
    "invoice": "emitir facturas",
    "order": "tomar pedidos",
    "modify_order": "cambiar o cancelar pedidos",
    "send_media": "enviar documentos, fotos o ubicaciones",
    "remind": "programar recordatorios",
    "catalog": "enseñar el catálogo",
}

#: The tools that do each action, read from their description above. A tool that
#: is not here does none of them. Every key is a ``("tool", name)`` of
#: :data:`CAPABILITY_NAMES` (``tests/unit/test_only_what_we_have.py``).
TOOL_ACTIONS: Final[dict[str, frozenset[Action]]] = {
    # The agenda. ``booking.*`` is retired (spec 048) but still keeps the promise
    # for the versions that book with it until they pass to Reservas.
    "reservas.create": frozenset({"book"}),
    "reservas.answer_offer": frozenset({"book"}),
    "booking.create_appointment": frozenset({"book"}),
    # Calendly keeps the promise too (owner, 2026-11-03), where Reservas is off. Google
    # Calendar does not: it is a mirror of Reservas, never where an agent books (043, R11.9).
    "CALENDLY_POST_INVITEE": frozenset({"book"}),
    "CALENDLY_CREATE_SINGLE_USE_SCHEDULING_LINK": frozenset({"book"}),
    "reservas.reschedule": frozenset({"modify_booking"}),
    "reservas.cancel": frozenset({"modify_booking"}),
    "booking.modify_appointment": frozenset({"modify_booking"}),
    "booking.cancel_appointment": frozenset({"modify_booking"}),
    # Reservas sends the reminder of each booking itself; the tool notes the answer.
    "reservas.confirm_attendance": frozenset({"remind"}),
    "notification.schedule_reminder": frozenset({"remind"}),
    # Collections (cobranza): what is owed, reminding it and noting the payment.
    "billing.get_my_debt": frozenset({"collect"}),
    "billing.add_charge": frozenset({"collect"}),
    "billing.register_payment": frozenset({"collect"}),
    "billing.register_global_payment": frozenset({"collect"}),
    "billing.send_reminders": frozenset({"collect", "remind"}),
    # A payment link: the only tool that takes a payment.
    "woocommerce.build_checkout_link": frozenset({"charge", "order"}),
    "woocommerce.create_order": frozenset({"order"}),
    "woocommerce.update_order": frozenset({"modify_order"}),
    "woocommerce.update_order_status": frozenset({"modify_order"}),
    "notification.send_document": frozenset({"send_media"}),
    "notification.send_image": frozenset({"send_media"}),
    "notification.send_location": frozenset({"send_media"}),
    "notification.send_audio": frozenset({"send_media"}),
    "notification.send_video": frozenset({"send_media"}),
    "catalog.search_products": frozenset({"catalog"}),
    "catalog.get_product": frozenset({"catalog"}),
    "woocommerce.list_products": frozenset({"catalog"}),
    "woocommerce.get_product": frozenset({"catalog"}),
    "inventory.search_products": frozenset({"catalog"}),
    "inventory.get_product": frozenset({"catalog"}),
}


def actions_of(names: Iterable[str]) -> frozenset[Action]:
    """Every action that at least one of ``names`` does."""
    out: set[Action] = set()
    for name in names:
        out |= TOOL_ACTIONS.get(name, frozenset())
    return frozenset(out)


#: Spec 047, enmienda del 2026-10-29 (D67): la agenda (``reservas.*``) solo funciona
#: con el módulo Reservas encendido para el cliente. No es un conector: lo
#: enciende Auphere (Acceso, o el paso automático de la spec 048), y el validador
#: la da por conectada solo entonces (``agent_spec.validator.load_context``).
RESERVAS_MODULE: Final = "reservas"


def requires_module(key: str) -> str | None:
    """El módulo del cliente que necesita una herramienta (hoy, la agenda), o
    ``None``. Distinto de :func:`requires_connector`: un módulo no se conecta
    desde la pantalla de capacidades, lo enciende Auphere."""
    return RESERVAS_MODULE if key.startswith("reservas.") else None


def business_name(key: str, kind: Kind, lang: str) -> str:
    """El nombre para el partner; el técnico si aún no tiene uno."""
    entry = CAPABILITY_NAMES.get((kind, key))
    if entry is None:
        return key
    return entry["name"].get(lang) or entry["name"]["es"]


def description_of(key: str, kind: Kind, lang: str) -> str:
    entry = CAPABILITY_NAMES.get((kind, key))
    if entry is None:
        return ""
    return entry["description"].get(lang) or entry["description"]["es"]


def function_of(key: str, kind: Kind) -> Function:
    """A qué grupo de la pantalla pertenece. Lo que no esté en el mapa cae en
    «Otras»: se ve, que es lo que importa."""
    entry = CAPABILITY_NAMES.get((kind, key))
    return entry["function"] if entry else "other"


def sectors_of(key: str, kind: Kind, tags: list[str] | None) -> list[str]:
    """Para qué sectores es. Vacío = común a todos.

    Las herramientas lo deducen de sus etiquetas de catálogo —solo las que
    nombran un vertical, no las que describen lo que hacen—; las habilidades
    no traen etiquetas, así que lo dice el mapa.
    """
    entry = CAPABILITY_NAMES.get((kind, key))
    if entry is not None and "sectors" in entry:
        return list(entry["sectors"])
    return [t for t in (tags or []) if t in VERTICALS]


def requires_connector(key: str, kind: Kind) -> str | None:
    """Qué integración hace falta cuando el catálogo no la enlaza.

    Una herramienta nativa en `tool_catalog` (sin `connector_id`) que solo
    funciona con algo del cliente —hoy, el catálogo de Meta del canal— lo dice
    aquí. Sin esto la pantalla la daría por utilizable y mentiría.
    """
    entry = CAPABILITY_NAMES.get((kind, key))
    return entry.get("requires") if entry else None
