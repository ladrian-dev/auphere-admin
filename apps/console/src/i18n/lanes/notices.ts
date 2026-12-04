/** ES/EN del carril `notices` — lo que dice la campana de los avisos de la
 *  spec 047 (`contracts/events.md` §3, requisito 49.6). Cada aviso lleva su
 *  enlace (`href`) a donde se arregla: el texto dice qué pasó, no adónde ir.
 *
 *  `{client}` es el nombre del cliente (o su referencia). Los avisos que traen
 *  el nombre del agente (`agent`) usan la variante `.agent`. Nunca importes:
 *  el aviso no los formatea (los ve Consumo). Sin punto y coma. «Conector»,
 *  nunca «integración». */
export const noticesMessages = {
  "notif.by.someone": { es: "Alguien del negocio", en: "Someone at the business" },

  // ── la bolsa de cada cliente (45) ──
  "notif.kind.client.wallet.low": { es: "{client}: queda poco saldo en su bolsa.", en: "{client}: its bag is running low." },
  "notif.kind.client.wallet.not_enough": {
    es: "{client}: el saldo de su bolsa no llega a fin de mes.",
    en: "{client}: its bag will not last until the end of the month.",
  },
  "notif.kind.client.wallet.empty": {
    es: "{client}: su bolsa se quedó sin saldo. Sus agentes no responden.",
    en: "{client}: its bag is empty. Its agents are not answering.",
  },
  "notif.kind.client.wallet.refill_short": {
    es: "{client}: el relleno de este mes no se completó, no había saldo suficiente en tu cuenta.",
    en: "{client}: this month’s refill was not completed, your account did not have enough balance.",
  },

  // ── el tope de cada agente (44) ──
  "notif.kind.agent.cap.warning": {
    es: "{client}: un agente va por el 80 % de su tope del mes.",
    en: "{client}: an agent has used 80% of its monthly cap.",
  },
  "notif.kind.agent.cap.reached": {
    es: "{client}: un agente llegó a su tope del mes y está en pausa.",
    en: "{client}: an agent reached its monthly cap and is paused.",
  },

  // ── el paso a Reservas (spec 043, R11.4) ──
  "notif.kind.reservas.pass_not_ready": {
    es: "{client}: su agente sigue reservando en Google. Para pasar a Reservas falta: {missing}.",
    en: "{client}: its agent still books in Google. To move to Reservas it needs: {missing}.",
  },
  "notif.kind.reservas.pass_not_ready.failed": {
    es: "{client}: no se pudo pasar su agente a Reservas y sigue reservando en Google. Se reintenta en el siguiente despliegue.",
    en: "{client}: its agent could not move to Reservas and still books in Google. The next deploy tries again.",
  },
  "notif.reservas.reason.reservas_off": { es: "encender Reservas", en: "Reservas switched on" },
  "notif.reservas.reason.hours_missing": { es: "el horario del negocio", en: "the business hours" },
  "notif.reservas.reason.no_staff": { es: "alguien en el equipo", en: "someone on the team" },
  "notif.reservas.reason.no_services": { es: "algún servicio", en: "a service" },
  "notif.reservas.reason.no_bookable_service": {
    es: "un servicio con alguien que lo haga",
    en: "a service with someone to do it",
  },
  "notif.reservas.reason.no_capacity": { es: "el aforo y sus turnos", en: "the capacity and its shifts" },

  // ── pausas y canales (27, 29, 31) ──
  "notif.kind.agent.paused": { es: "{client}: pausaron un agente.", en: "{client}: an agent was paused." },
  "notif.kind.agent.paused.agent": { es: "{by} pausó {agent} ({client}).", en: "{by} paused {agent} ({client})." },
  "notif.kind.agent.resumed": { es: "{client}: un agente vuelve a atender.", en: "{client}: an agent is answering again." },
  "notif.kind.agent.resumed.agent": { es: "{by} reanudó {agent} ({client}).", en: "{by} resumed {agent} ({client})." },
  "notif.kind.channel.paused": { es: "{client}: pausaron un número.", en: "{client}: a number was paused." },
  "notif.kind.channel.resumed": { es: "{client}: un número vuelve a atender.", en: "{client}: a number is answering again." },
  "notif.kind.channel.problem": {
    es: "{client}: un número tiene un problema y no atiende.",
    en: "{client}: a number has a problem and is not answering.",
  },
  "notif.kind.channel.connected": { es: "{client}: conectaron un número nuevo.", en: "{client}: a new number was connected." },

  // ── conectores (36) ──
  "notif.kind.integration.reauth_required": {
    es: "{client}: un conector necesita que vuelvan a dar permiso.",
    en: "{client}: a connector needs permission again.",
  },

  // ── pruebas, sugerencias y correcciones (13.7, 51, 52) ──
  "notif.kind.agent.tests.failing": {
    es: "{client}: tras un cambio en Negocio fallan pruebas de un agente.",
    en: "{client}: after a change in Business, an agent’s tests are failing.",
  },
  // ── rutinas (spec 082, requisito 10) ──
  "notif.kind.schedule.run.done": {
    es: "{client}: «{schedule}» ya tiene respuesta.",
    en: "{client}: «{schedule}» has an answer.",
  },
  "notif.kind.schedule.run.partial": {
    es: "{client}: «{schedule}» contestó a medias, le faltó alguna herramienta.",
    en: "{client}: «{schedule}» answered partially, a tool was missing.",
  },
  "notif.kind.schedule.run.failed": {
    es: "{client}: «{schedule}» no pudo ejecutarse.",
    en: "{client}: «{schedule}» could not run.",
  },
  "notif.kind.schedule.paused": {
    es: "{client}: «{schedule}» se ha parado sola.",
    en: "{client}: «{schedule}» stopped on its own.",
  },

  "notif.kind.agent.suggestions.ready": {
    es: "{client}: hay sugerencias nuevas para un agente.",
    en: "{client}: there are new suggestions for an agent.",
  },
  "notif.kind.agent.correction.proposed": {
    es: "{client}: corrigieron una respuesta de un agente. Revisa la mejora.",
    en: "{client}: someone corrected an agent’s reply. Review the improvement.",
  },

  // ── la partida «Construcción y pruebas» (46.5) ──
  "notif.kind.build.budget.warning": {
    es: "Construcción y pruebas va por el 80 % de su tope del mes.",
    en: "Building and testing has used 80% of its monthly cap.",
  },
  "notif.kind.build.budget.exhausted": {
    es: "Construcción y pruebas llegó a su tope del mes. La creación de agentes se detiene, la edición a mano sigue.",
    en: "Building and testing reached its monthly cap. Creating agents stops, editing by hand still works.",
  },

  // ── los modelos (41.7, 41.8) ──
  "notif.kind.model.retirement": {
    es: "El modelo {deployment} se retira en {days_left} días. Revisa los agentes que lo usan.",
    en: "The model {deployment} retires in {days_left} days. Check the agents that use it.",
  },
  "notif.kind.model.price_change": {
    es: "El precio del modelo {deployment} sube un {increase_pct} % desde el {valid_from}.",
    en: "The price of the model {deployment} goes up {increase_pct}% from {valid_from}.",
  },
  // Spec 065 (8.2): el modelo elegido de un agente salió de la lista de la cuenta.
  "notif.kind.agent.model_reset": {
    es: "{client}: un agente responde ahora con {to_model}: {from_model} ya no está en tu cuenta.",
    en: "{client}: an agent now answers with {to_model}: {from_model} is no longer in your account.",
  },
  "notif.kind.agent.model_reset.agent": {
    es: "{agent} ({client}) responde ahora con {to_model}: {from_model} ya no está en tu cuenta.",
    en: "{agent} ({client}) now answers with {to_model}: {from_model} is no longer in your account.",
  },
  // ── tickets (spec 087, requisito 10): solo la campana, nunca un correo ──
  "notif.kind.support.reply": {
    es: "{by_name} ha respondido en {ticket_ref} · {title}",
    en: "{by_name} replied on {ticket_ref} · {title}",
  },
  "notif.kind.support.waiting": {
    es: "Esperamos tu respuesta en {ticket_ref} · {title}",
    en: "We are waiting for your reply on {ticket_ref} · {title}",
  },
  "notif.kind.support.resolved": {
    es: "Hemos resuelto {ticket_ref}. ¿Se ha arreglado? · {title}",
    en: "We resolved {ticket_ref}. Is it fixed? · {title}",
  },
  "notif.kind.support.closed": {
    es: "{ticket_ref} está cerrado · {title}",
    en: "{ticket_ref} is closed · {title}",
  },
  "notif.kind.support.idea_status": {
    es: "Tu idea {ticket_ref} está ahora «{status_word}» · {title}",
    en: "Your idea {ticket_ref} is now “{status_word}” · {title}",
  },
  "notif.kind.support.reminder": {
    es: "{ticket_ref} sigue esperando tu respuesta · {title}",
    en: "{ticket_ref} is still waiting for your reply · {title}",
  },
  "notif.kind.support.opened_by_auphere": {
    es: "Auphere ha abierto {ticket_ref} para tu equipo · {title}",
    en: "Auphere opened {ticket_ref} for your team · {title}",
  },
  // Los dos de F4: sus filas siguen en las campanas de hoy.
  "notif.kind.support.ticket_opened": {
    es: "Has abierto el ticket {ticket_ref}",
    en: "You opened ticket {ticket_ref}",
  },
  "notif.kind.support.capability_requested": {
    es: "Has pedido algo que no existe todavía: {ticket_ref}",
    en: "You asked for something that does not exist yet: {ticket_ref}",
  },
} as const;
