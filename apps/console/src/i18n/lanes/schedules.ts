/** ES/EN del carril `schedules` — Rutinas (spec 082).
 *
 *  Una rutina es una instrucción que un agente ejecuta a su hora. En pantalla
 *  se dice «rutina» y «ejecución», nunca «schedule» ni «run», y las
 *  herramientas son herramientas: ni «capacidades» ni «integraciones».
 *  Sin punto y coma (`words.test.ts`). */
export const schedulesMessages = {
  "nav.schedules": { es: "Rutinas", en: "Routines" },
  "schedules.title": { es: "Rutinas", en: "Routines" },
  "schedules.description": {
    es: "Una instrucción que un agente ejecuta a su hora. Tú lees la respuesta.",
    en: "An instruction an agent runs at its hour. You read the answer.",
  },

  "schedules.pick.title": { es: "Elige un cliente", en: "Pick a client" },
  "schedules.pick.lead": {
    es: "Una rutina es de un agente, y un agente es de un cliente. Aquí ves las de uno cada vez.",
    en: "A routine belongs to an agent, and an agent to a client. You see one client at a time.",
  },
  "schedules.pick.active": { es: "{count} activas", en: "{count} active" },
  "schedules.pick.none": { es: "Sin rutinas", en: "No routines" },

  "schedules.filter.all": { es: "Todas", en: "All" },
  "schedules.filter.active": { es: "Activas", en: "Active" },
  "schedules.filter.paused": { es: "En pausa", en: "Paused" },
  "schedules.filter.archived": { es: "Archivadas", en: "Archived" },
  "schedules.filter.agent": { es: "Todos los agentes", en: "Every agent" },
  "schedules.filter.none": {
    es: "Ninguna rutina coincide con ese filtro.",
    en: "No routine matches that filter.",
  },

  "schedules.col.routine": { es: "Rutina", en: "Routine" },
  "schedules.col.agent": { es: "Agente", en: "Agent" },
  "schedules.col.when": { es: "Cuándo", en: "When" },
  "schedules.col.next": { es: "Próxima", en: "Next" },
  "schedules.col.runs": { es: "Ejecuciones del mes", en: "Runs this month" },
  "schedules.col.state": { es: "Estado", en: "State" },

  "schedules.state.active": { es: "Activa", en: "Active" },
  "schedules.state.paused": { es: "En pausa", en: "Paused" },
  "schedules.state.archived": { es: "Archivada", en: "Archived" },
  "schedules.reason.manual": { es: "La pausaste tú", en: "You paused it" },
  "schedules.reason.agent_unavailable": {
    es: "Su agente no está atendiendo",
    en: "Its agent is not attending",
  },
  "schedules.reason.no_balance": { es: "El cliente se quedó sin saldo", en: "The client ran out of balance" },
  "schedules.reason.failures": { es: "Falló tres veces seguidas", en: "It failed three times in a row" },

  "schedules.when.daily": { es: "Cada día, {time}", en: "Every day, {time}" },
  "schedules.when.weekly": { es: "{days}, {time}", en: "{days}, {time}" },
  "schedules.when.monthly": { es: "Día {day} de cada mes, {time}", en: "Day {day} every month, {time}" },
  "schedules.when.once": { es: "Una vez, {date}, {time}", en: "Once, {date}, {time}" },
  "schedules.when.never": { es: "Sin próxima", en: "No next run" },

  "schedules.empty.title": {
    es: "{client} todavía no tiene ninguna rutina",
    en: "{client} has no routines yet",
  },
  "schedules.empty.body": {
    es: "Lo que le dirías a su agente por chat, pero puesto a una hora y repetido solo.",
    en: "What you would tell its agent in a chat, but set to an hour and repeated on its own.",
  },

  "schedules.noclients.title": {
    es: "Todavía no tienes clientes",
    en: "You have no clients yet",
  },
  "schedules.noclients.body": {
    es: "Una rutina es de un agente, y un agente es de un cliente. Crea tu primer cliente y su agente, y vuelve.",
    en: "A routine belongs to an agent, and an agent to a client. Create your first client and its agent, then come back.",
  },
  "schedules.noclients.action": { es: "Ir a Clientes", en: "Go to Clients" },
  "schedules.noagents.title": {
    es: "{client} todavía no tiene ningún agente",
    en: "{client} has no agent yet",
  },
  "schedules.noagents.body": {
    es: "No hay a quién vincular la rutina. Crea el agente de este cliente y vuelve.",
    en: "There is nobody to attach the routine to. Create this client's agent and come back.",
  },
  "schedules.noagents.action": { es: "Ver este cliente", en: "Open this client" },

  "schedules.tools.note": {
    es: "Una rutina no añade herramientas: reparte en el tiempo las que el agente ya tiene.",
    en: "A routine adds no tools: it spreads over time the ones the agent already has.",
  },
  "schedules.cadence.daily": { es: "Cada día", en: "Every day" },
  "schedules.cadence.weekly": { es: "Días de la semana", en: "Days of the week" },
  "schedules.cadence.monthly": { es: "Una vez al mes", en: "Once a month" },
  "schedules.cadence.once": { es: "Una sola vez", en: "Just once" },

  "schedules.day.mon": { es: "Lun", en: "Mon" },
  "schedules.day.tue": { es: "Mar", en: "Tue" },
  "schedules.day.wed": { es: "Mié", en: "Wed" },
  "schedules.day.thu": { es: "Jue", en: "Thu" },
  "schedules.day.fri": { es: "Vie", en: "Fri" },
  "schedules.day.sat": { es: "Sáb", en: "Sat" },
  "schedules.day.sun": { es: "Dom", en: "Sun" },

  "schedules.new.open": { es: "Nueva rutina", en: "New routine" },
  "schedules.new.title": { es: "Nueva rutina", en: "New routine" },
  "schedules.new.lead": {
    es: "Lo que le dirías a su agente por chat, puesto a una hora. La hora es la del negocio.",
    en: "What you would tell its agent in a chat, set to an hour. The hour is the business's.",
  },
  "schedules.new.agent": { es: "Agente", en: "Agent" },
  "schedules.new.agentPaused": {
    es: "Este agente no está atendiendo, así que la rutina nacerá en pausa y volverá sola cuando él vuelva",
    en: "This agent is not attending, so the routine will start paused and come back on its own when it does",
  },
  "schedules.new.name": { es: "Nombre", en: "Name" },
  "schedules.new.namePlaceholder": { es: "Altas de ayer en Notion", en: "Yesterday's sign-ups in Notion" },
  "schedules.new.instruction": { es: "Instrucción", en: "Instruction" },
  "schedules.new.instructionPlaceholder": {
    es: "Revisa la vista «Usuarios» y dime quién se dio de alta ayer.",
    en: "Check the «Users» view and tell me who signed up yesterday.",
  },
  "schedules.new.counter": { es: "{count} de {max}", en: "{count} of {max}" },
  "schedules.new.cadence": { es: "Cada cuánto", en: "How often" },
  "schedules.new.weekdays": { es: "Qué días", en: "Which days" },
  "schedules.new.dayOfMonth": { es: "Día del mes", en: "Day of the month" },
  "schedules.new.dayNote": {
    es: "Hasta el 28, para que ningún mes se quede sin ella",
    en: "Up to the 28th, so no month is left without it",
  },
  "schedules.new.runDate": { es: "Fecha", en: "Date" },
  "schedules.new.time": { es: "Hora", en: "Hour" },
  "schedules.new.email": { es: "Avísame por correo con la respuesta", en: "Email me the answer" },
  "schedules.new.next": { es: "Próximas ejecuciones", en: "Next runs" },
  "schedules.new.nextIncomplete": {
    es: "Elige los días para ver cuándo se ejecutaría",
    en: "Pick the days to see when it would run",
  },
  "schedules.new.nextLoading": { es: "Calculando…", en: "Working it out…" },
  "schedules.new.try": { es: "Probar ahora", en: "Try now" },
  "schedules.new.save": { es: "Crear rutina", en: "Create routine" },
  "schedules.new.saving": { es: "Creando…", en: "Creating…" },

  "schedules.error.limit_reached": {
    es: "Este cliente ya tiene 20 rutinas activas. Pausa o archiva alguna para crear otra.",
    en: "This client already has 20 active routines. Pause or archive one to create another.",
  },
  "schedules.error.weekdays_required": { es: "Elige al menos un día.", en: "Pick at least one day." },
  "schedules.error.day_of_month_out_of_range": {
    es: "El día del mes va del 1 al 28.",
    en: "The day of the month runs from 1 to 28.",
  },
  "schedules.error.run_date_required": { es: "Elige una fecha.", en: "Pick a date." },
  "schedules.error.name_required": { es: "Ponle un nombre.", en: "Give it a name." },
  "schedules.error.instruction_required": {
    es: "Escribe la instrucción.",
    en: "Write the instruction.",
  },
  "schedules.error.unknown": {
    es: "No pudimos crear la rutina. Vuelve a intentarlo.",
    en: "We could not create the routine. Try again.",
  },

  "schedules.detail.of": { es: "La ejecuta {agent}", en: "Run by {agent}" },
  "schedules.detail.back": { es: "Volver a Rutinas", en: "Back to Routines" },
  "schedules.detail.thread": { es: "Ejecuciones", en: "Runs" },
  "schedules.detail.more": { es: "Ver más", en: "Show more" },
  "schedules.detail.runNow": { es: "Ejecutar ahora", en: "Run now" },
  "schedules.detail.running": { es: "Ejecutando…", en: "Running…" },
  "schedules.detail.queued": {
    es: "En marcha. La respuesta aparecerá aquí en cuanto termine.",
    en: "On its way. The answer will show up here as soon as it finishes.",
  },
  "schedules.detail.pause": { es: "Pausar", en: "Pause" },
  "schedules.detail.resume": { es: "Reanudar", en: "Resume" },
  "schedules.detail.archive": { es: "Archivar", en: "Archive" },
  "schedules.detail.restore": { es: "Restaurar", en: "Restore" },
  "schedules.detail.empty": {
    es: "Todavía no se ha ejecutado ninguna vez.",
    en: "It has not run even once yet.",
  },
  "schedules.detail.emptyBody": {
    es: "La primera respuesta aparecerá aquí a su hora, o antes si la ejecutas tú.",
    en: "The first answer will show up here at its hour, or sooner if you run it yourself.",
  },

  "schedules.run.trigger.schedule": { es: "A su hora", en: "At its hour" },
  "schedules.run.trigger.manual": { es: "Ejecutada por ti", en: "Run by you" },
  "schedules.run.status.running": { es: "Ejecutándose", en: "Running" },
  "schedules.run.status.done": { es: "Hecha", en: "Done" },
  "schedules.run.status.partial": { es: "A medias", en: "Partial" },
  "schedules.run.status.failed": { es: "Falló", en: "Failed" },
  "schedules.run.tools": { es: "Usó", en: "Used" },
  "schedules.run.withheld": {
    es: "No pudo usar, y por eso la respuesta va a medias",
    en: "Could not use, which is why the answer is partial",
  },
  "schedules.run.withheld.needs_a_conversation": {
    es: "{tool}: necesita una conversación con alguien",
    en: "{tool}: it needs a conversation with somebody",
  },
  "schedules.run.withheld.picks_an_end_customer": {
    es: "{tool}: elegiría a un cliente final por su cuenta",
    en: "{tool}: it would pick an end customer on its own",
  },
  "schedules.run.withheld.needs_approval": {
    es: "{tool}: hay que aprobarla antes, y aquí no hay a quién preguntar",
    en: "{tool}: it needs approval first, and there is nobody here to ask",
  },
  "schedules.run.withheld.not_activated": {
    es: "{tool}: no está activada para este agente",
    en: "{tool}: it is not switched on for this agent",
  },
  "schedules.run.spend": { es: "Costó {amount}", en: "Cost {amount}" },
  "schedules.run.spendPending": { es: "Sin cobrar todavía", en: "Not charged yet" },
  "schedules.run.attempts": { es: "{count} intentos", en: "{count} attempts" },
  "schedules.run.error.model_failed": {
    es: "El agente no pudo contestar.",
    en: "The agent could not answer.",
  },
  "schedules.run.error.unknown": { es: "No se pudo ejecutar.", en: "It could not run." },

  "schedules.timezone": { es: "Hora de {zone}, la del negocio", en: "Time in {zone}, the business's" },
} as const;
