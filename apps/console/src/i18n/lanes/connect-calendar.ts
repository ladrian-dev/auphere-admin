/**
 * ES/EN of the public page where a professional connects their own Google
 * Calendar from a link (spec 097, requisito 8). Spread in `i18n/messages.ts`.
 * The dead-link words are spec 040's (`connect.dead.*`, `connect.error.generic`).
 */
export const connectCalendarMessages = {
  "connect.calendar.meta": { es: "Conectar tu calendario", en: "Connect your calendar" },
  // ── vigente, sin conectar ─────────────────────────────────────────
  "connect.calendar.title": { es: "Conecta tu calendario de Google", en: "Connect your Google Calendar" },
  "connect.calendar.for": {
    es: "Este enlace es para {staff}, del equipo de {business}.",
    en: "This link is for {staff}, on the {business} team.",
  },
  "connect.calendar.for.staff": { es: "Este enlace es para {staff}.", en: "This link is for {staff}." },
  "connect.calendar.for.business": {
    es: "Este enlace es para alguien del equipo de {business}.",
    en: "This link is for someone on the {business} team.",
  },
  "connect.calendar.personal": {
    es: "Entra con tu cuenta personal de Google, la de tu agenda, no con la del negocio: tus citas irán a ese calendario.",
    en: "Sign in with your own Google account, the one with your schedule, not the business's: your appointments will go to that calendar.",
  },
  "connect.calendar.reads": {
    es: "Vemos tus horas ocupadas, sin títulos ni invitados, y no se ofrecen para reservar.",
    en: "We see your busy hours, with no titles or guests, and they are not offered for booking.",
  },
  "connect.calendar.writes": {
    es: "Tus citas aparecen allí como «Ocupado», sin cliente ni servicio.",
    en: "Your appointments show up there as «Busy», with no client or service.",
  },
  "connect.calendar.expires": { es: "El enlace caduca el {date}.", en: "The link expires on {date}." },
  "connect.calendar.start": { es: "Conectar con Google", en: "Connect with Google" },
  "connect.calendar.starting": { es: "Abriendo Google…", en: "Opening Google…" },
  "connect.calendar.unfinished": {
    es: "La conexión con Google no se completó. Vuelve a intentarlo.",
    en: "Connecting with Google didn't finish. Try again.",
  },
  "connect.calendar.noCalendars": {
    es: "Esa cuenta no tiene calendarios en los que se pueda escribir. Conecta otra.",
    en: "That account has no calendars that can be written to. Connect another one.",
  },
  // ── ?vuelta=1 ─────────────────────────────────────────────────────
  "connect.calendar.checking": { es: "Comprobando…", en: "Checking…" },
  "connect.calendar.checking.body": {
    es: "Estamos mirando tu cuenta de Google. Tarda unos segundos.",
    en: "We're looking at your Google account. It takes a few seconds.",
  },
  "connect.calendar.checkFailed": { es: "No pudimos comprobar tu cuenta", en: "We couldn't check your account" },
  // ── elegir ────────────────────────────────────────────────────────
  "connect.calendar.choose.title": { es: "Elige tu calendario", en: "Choose your calendar" },
  "connect.calendar.choose.body": {
    es: "Tus citas se apuntarán en el que elijas. Solo salen los de tu cuenta en los que se puede escribir.",
    en: "Your appointments will be written to the one you choose. Only the calendars of your account that can be written to are listed.",
  },
  "connect.calendar.choose.list": { es: "Calendarios de tu cuenta", en: "Calendars of your account" },
  "connect.calendar.primary": { es: "Principal", en: "Primary" },
  "connect.calendar.usedBy": { es: "Lo usa {name}", en: "Used by {name}" },
  "connect.calendar.use": { es: "Usar este", en: "Use this one" },
  "connect.calendar.use.aria": { es: "Usar este calendario: {name}", en: "Use this one: {name}" },
  "connect.calendar.otherAccount": { es: "Conectar otra cuenta", en: "Connect another account" },
  // ── listo ─────────────────────────────────────────────────────────
  "connect.calendar.done.title": { es: "¡Listo! Tu calendario está conectado", en: "Done! Your calendar is connected" },
  "connect.calendar.done.account": { es: "Cuenta", en: "Account" },
  "connect.calendar.done.calendar": { es: "Calendario", en: "Calendar" },
  "connect.calendar.done.body": {
    es: "Tus citas se apuntarán allí. Puedes cerrar esta página.",
    en: "Your appointments will be written there. You can close this page.",
  },
  // ── ya conectado (409) ────────────────────────────────────────────
  "connect.calendar.already.title": { es: "Ya hay un calendario conectado", en: "A calendar is already connected" },
  "connect.calendar.already.title.named": {
    es: "{name} ya tiene un calendario conectado",
    en: "{name} already has a calendar connected",
  },
  "connect.calendar.already.body": {
    es: "Si hay que cambiarlo, habla con quien te envió el enlace.",
    en: "If it needs changing, talk to whoever sent you the link.",
  },
  // ── no disponible (409) ───────────────────────────────────────────
  "connect.calendar.unavailable.title": {
    es: "Conectar Google no está disponible ahora",
    en: "Connecting Google isn't available right now",
  },
  "connect.calendar.unavailable.body": {
    es: "El enlace sigue valiendo: vuelve a intentarlo en un rato.",
    en: "The link still works: try again in a while.",
  },
  "connect.calendar.disconnecting.title": {
    es: "Se está desconectando el calendario anterior",
    en: "The previous calendar is being disconnected",
  },
  "connect.calendar.disconnecting.body": {
    es: "Tarda unos minutos. El enlace sigue valiendo: vuelve a intentarlo en un rato.",
    en: "It takes a few minutes. The link still works: try again in a while.",
  },
  "connect.calendar.retry": { es: "Volver a intentarlo", en: "Try again" },
  // ── errores ───────────────────────────────────────────────────────
  "connect.calendar.error.inUse": {
    es: "Ese calendario ya lo usa {name}. Elige otro.",
    en: "{name} already uses that calendar. Choose another one.",
  },
  "connect.calendar.error.inUse.anon": {
    es: "Ese calendario ya lo usa otra persona del equipo. Elige otro.",
    en: "Someone else on the team already uses that calendar. Choose another one.",
  },
  "connect.calendar.error.unknownCalendar": {
    es: "Ese calendario ya no está en tu cuenta. Elige otro de la lista.",
    en: "That calendar is no longer in your account. Choose another one from the list.",
  },
  // Spec 100 (6.1): el calendario del centro no puede ser el de un profesional.
  "connect.calendar.usedBy.center": { es: "Lo usa el calendario del centro", en: "Used by the all-bookings calendar" },
  "connect.calendar.error.inUse.center": {
    es: "Ese calendario lo usa el calendario del centro. Elige otro.",
    en: "The all-bookings calendar uses that calendar. Choose another one.",
  },
  "connect.calendar.error.slow": {
    es: "Demasiados intentos seguidos. Espera un minuto y vuelve a intentarlo.",
    en: "Too many attempts in a row. Wait a minute and try again.",
  },
  // ── Spec 100 (requisito 5): el enlace del calendario del centro, que abre el dueño ──
  "connect.calendar.center.title": { es: "Conecta el calendario del centro", en: "Connect the all-bookings calendar" },
  "connect.calendar.center.for": {
    es: "Este enlace es para conectar el calendario del centro de {business}.",
    en: "This link is for connecting the all-bookings calendar of {business}.",
  },
  "connect.calendar.center.account": {
    es: "Entra con la cuenta de Google del negocio, no con una personal.",
    en: "Sign in with the business's Google account, not a personal one.",
  },
  "connect.calendar.center.shows": {
    es: "En ese calendario se verán todas las reservas, con el nombre de cada cliente.",
    en: "Every booking will show up in that calendar, with each client's name.",
  },
  "connect.calendar.center.mirror": {
    es: "Solo escribimos en él. Lo que se ponga allí no cambia las reservas.",
    en: "We only write to it. What is put there doesn't change the bookings.",
  },
  "connect.calendar.center.choose.title": { es: "Elige el calendario del centro", en: "Choose the all-bookings calendar" },
  "connect.calendar.center.choose.body": {
    es: "Ahí se apuntarán todas las reservas. Solo salen los de la cuenta en los que se puede escribir.",
    en: "Every booking will be written there. Only the calendars of the account that can be written to are listed.",
  },
  "connect.calendar.center.choose.notice": {
    es: "Mejor uno solo para las reservas, no el que usas para otras cosas: se llenará con todas las citas del negocio.",
    en: "Better one just for bookings, not the one you use for other things: it will fill up with every appointment of the business.",
  },
  "connect.calendar.center.done.title": {
    es: "¡Listo! El calendario del centro está conectado",
    en: "Done! The all-bookings calendar is connected",
  },
  "connect.calendar.center.done.body": {
    es: "Todas las reservas se apuntarán allí. Puedes cerrar esta página.",
    en: "Every booking will be written there. You can close this page.",
  },
  "connect.calendar.center.already.title": {
    es: "El calendario del centro ya está conectado",
    en: "The all-bookings calendar is already connected",
  },
} as const;
