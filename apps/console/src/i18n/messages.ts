/**
 * ES/EN messages (CP-30). Flat keys, both languages side by side so a
 * missing translation is visible in the diff. Format with ``t(locale,
 * key, vars)``; every number/date goes through ``@nexus/ui`` Intl helpers,
 * never through a message.
 */
export type Locale = "es" | "en";

import { accountProtoMessages } from "./lanes/account-proto";
import { agendaMessages } from "./lanes/agenda";
import { agentImproveMessages } from "./lanes/agent-improve";
import { amendmentMessages } from "./lanes/amendment";
import { amendment1030Messages } from "./lanes/amendment-1030";
import { attentionMessages } from "./lanes/attention";
import { authAltaMessages } from "./lanes/auth-alta";
import { authEntrarMessages } from "./lanes/auth-entrar";
import { agentProtoMessages } from "./lanes/agent-proto";
import { agentToolsMessages } from "./lanes/agent-tools";
import { agentsMessages } from "./lanes/agents";
import { builderMessages } from "./lanes/builder";
import { builderChannelsMessages } from "./lanes/builder-channels";
import { builderConnectorsMessages } from "./lanes/builder-connectors";
import { builderKnowledgeMessages } from "./lanes/builder-knowledge";
import { builderLifeMessages } from "./lanes/builder-life";
import { builderModelMessages } from "./lanes/builder-model";
import { builderModelQualityMessages } from "./lanes/builder-model-quality";
import { builderQualityMessages } from "./lanes/builder-quality";
import { businessMessages } from "./lanes/business";
import { businessProtoMessages } from "./lanes/business-proto";
import { capabilitiesMessages } from "./lanes/capabilities";
import { channelsMessages } from "./lanes/channels";
import { channelsProtoMessages } from "./lanes/channels-proto";
import { adsMessages } from "./lanes/ads";
import { clientAccessMessages } from "./lanes/client-access";
import { clientsProtoMessages } from "./lanes/clients-proto";
import { companionMessages } from "./lanes/companion";
import { connectCalendarMessages } from "./lanes/connect-calendar";
import { connectorToolsMessages } from "./lanes/connector-tools";
import { homeUsageMessages } from "./lanes/home-usage";
import { inboxMessages } from "./lanes/inbox";
import { inboxCorrectMessages } from "./lanes/inbox-correct";
import { liteMessages } from "./lanes/lite";
import { membershipMessages } from "./lanes/membership";
import { paymentReturnMessages } from "./lanes/payment-return";
import { moneyMessages } from "./lanes/money";
import { noticesMessages } from "./lanes/notices";
import { onboardingMessages } from "./lanes/onboarding";
import { partnerViewsMessages } from "./lanes/partner-views";
import { playgroundMessages } from "./lanes/playground";
import { recordMessages } from "./lanes/record";
import { metricsMessages } from "./lanes/metrics";
import { schedulesMessages } from "./lanes/schedules";
import { reservasMessages } from "./lanes/reservas";
import { reservasTemplatesMessages } from "./lanes/reservas-templates";
import { shellMessages } from "./lanes/shell";
import { summaryMessages } from "./lanes/summary";
import { supportMessages } from "./lanes/support";
import { workstationMessages } from "./lanes/workstation";

const core = {
  // shell
  // ── Words the design system says on its own (UiCopyProvider) ──────
  "ui.confirm": { es: "Confirmar", en: "Confirm" },
  "ui.cancel": { es: "Cancelar", en: "Cancel" },
  "ui.close": { es: "Cerrar", en: "Close" },
  "ui.more": { es: "Más", en: "More" },
  "ui.loading": { es: "Cargando", en: "Loading" },
  "ui.retry": { es: "Reintentar", en: "Retry" },
  "ui.nothingHere": { es: "Todavía no hay nada aquí", en: "Nothing here yet" },
  "ui.toggleSidebar": { es: "Mostrar u ocultar el menú", en: "Toggle sidebar" },
  "ui.notifications": { es: "Avisos", en: "Notifications" },
  "ui.typeToConfirm": { es: "Escribe {word} para confirmar", en: "Type {word} to confirm" },
  "nav.home": { es: "Panel", en: "Dashboard" },
  "nav.clients": { es: "Clientes", en: "Clients" },
  "clients.one": { es: "Cliente", en: "Client" },
  "nav.workstation": { es: "Teammate", en: "Teammate" },
  "nav.usage": { es: "Consumo", en: "Usage" },
  "nav.inbox": { es: "Bandeja de entrada", en: "Inbox" },
  "nav.reservas": { es: "Reservas", en: "Bookings" },
  "nav.audit": { es: "Auditoría", en: "Audit" },
  "nav.knowledge": { es: "Guía del partner", en: "Playbook" },
  "nav.team": { es: "Equipo", en: "Team" },
  "nav.keys": { es: "API", en: "API" },
  "nav.billing": { es: "Facturación", en: "Billing" },
  "nav.group.operate": { es: "Operar", en: "Operate" },
  "nav.group.account": { es: "Cuenta", en: "Account" },
  "shell.signOut": { es: "Cerrar sesión", en: "Sign out" },
  "shell.beta": { es: "Beta", en: "Beta" },
  "shell.beta.hint": {
    es: "La consola está en fase beta: seguimos mejorándola cada semana. Si algo falla, escríbenos desde Soporte.",
    en: "The console is in beta: we keep improving it every week. If something fails, write to us from Support.",
  },
  "shell.theme": { es: "Tema", en: "Theme" },
  "shell.theme.light": { es: "Claro", en: "Light" },
  "shell.theme.dark": { es: "Oscuro", en: "Dark" },
  "shell.theme.system": { es: "Sistema", en: "System" },
  "shell.theme.switch": { es: "Modo oscuro", en: "Dark mode" },
  // Spec 074 (D2): en el teléfono, el tema en el menú del perfil.
  "shell.theme.label": { es: "Tema", en: "Theme" },
  "shell.theme.toDark": { es: "Pasar a modo oscuro", en: "Switch to dark mode" },
  "shell.theme.toLight": { es: "Pasar a modo claro", en: "Switch to light mode" },
  "shell.back": { es: "Volver a {name}", en: "Back to {name}" },
  "shell.language": { es: "Idioma", en: "Language" },
  "shell.skip": { es: "Saltar al contenido", en: "Skip to content" },
  "shell.partner": { es: "Partner", en: "Partner" },
  "shell.business": { es: "Negocio", en: "Business" },
  "nav.unread": { es: "{count} sin leer", en: "{count} unread" },
  "shell.role": { es: "Rol", en: "Role" },

  // common
  "common.retry": { es: "Reintentar", en: "Retry" },
  "common.cancel": { es: "Cancelar", en: "Cancel" },
  "common.save": { es: "Guardar", en: "Save" },
  "common.confirm": { es: "Confirmar", en: "Confirm" },
  "common.close": { es: "Cerrar", en: "Close" },
  "common.loading": { es: "Cargando…", en: "Loading…" },
  "common.error.title": { es: "Algo ha fallado", en: "Something went wrong" },
  "common.error.backend": { es: "No se pudo hablar con el servidor.", en: "Could not reach the server." },
  // What a refused action says when the console has no sentence for its code:
  // by status, never the API's `detail` (bug mensaje-del-servidor-en-pantalla).
  "common.error.invalid": { es: "El servidor no aceptó esos datos. Revísalos y vuelve a intentarlo.", en: "The server did not accept that. Check it and try again." },
  "common.error.gone": { es: "Eso ya no existe. Recarga la página para ver lo último.", en: "That no longer exists. Reload the page to see the latest." },
  "common.error.conflict": { es: "No se puede hacer en el estado en que está ahora. Recarga la página para ver lo último.", en: "It cannot be done in its current state. Reload the page to see the latest." },
  "common.error.stale": { es: "Alguien lo cambió mientras tanto. Recarga la página para ver lo último.", en: "Someone changed it in the meantime. Reload the page to see the latest." },
  "common.error.tooLarge": { es: "Es demasiado grande. Prueba con algo más pequeño.", en: "It is too large. Try something smaller." },
  "common.error.slowDown": { es: "Demasiados intentos seguidos. Espera un momento y vuelve a probar.", en: "Too many attempts in a row. Wait a moment and try again." },
  "common.actions": { es: "Acciones", en: "Actions" },
  "common.name": { es: "Nombre", en: "Name" },
  "common.status": { es: "Estado", en: "Status" },
  "common.role": { es: "Rol", en: "Role" },
  "common.email": { es: "Correo", en: "E-mail" },
  "common.created": { es: "Creado", en: "Created" },
  "common.updated": { es: "Actualizado", en: "Updated" },
  "common.of": { es: "de", en: "of" },
  "common.copy": { es: "Copiar", en: "Copy" },
  "common.copied": { es: "Copiado", en: "Copied" },
  "common.forbidden": { es: "Tu rol no permite esta acción.", en: "Your role does not allow this action." },
  "common.noMatches": { es: "Nada coincide con lo que has escrito.", en: "Nothing matches what you typed." },

  // El patrón de catálogo (spec 018, R4). Viven aquí y no en el carril de
  // cada pantalla **a propósito**: R4.6 pide que los tres catálogos llamen
  // igual a las mismas cosas, y tres copias del mismo texto duran hasta que
  // alguien retoca una.
  "catalog.search": { es: "Buscar en la lista", en: "Search the list" },
  "catalog.search.placeholder": { es: "Buscar por nombre…", en: "Search by name…" },
  "catalog.tabs": { es: "Qué se ve", en: "What you see" },
  "catalog.active": { es: "Activos", en: "Active" },
  "catalog.all": { es: "Todo", en: "All" },
  "catalog.count": { es: "{shown} de {total} · {active} activos", en: "{shown} of {total} · {active} active" },
  // Dónde van los que no traen categoría. Neutro a propósito: la misma
  // palabra tiene que servir para las tres listas.
  "catalog.rest": { es: "El resto", en: "The rest" },
  "catalog.noResults": { es: "Nada coincide con lo que buscas", en: "Nothing matches what you are looking for" },
  "catalog.filters": { es: "Estás viendo {what}.", en: "You are seeing {what}." },
  "catalog.filters.all": { es: "todo", en: "everything" },
  "catalog.filters.active": { es: "solo lo activo", en: "only what is active" },
  "catalog.filters.category": { es: "en «{name}»", en: "in “{name}”" },
  "catalog.filters.query": { es: "buscando «{q}»", en: "searching for “{q}”" },
  "catalog.clear": { es: "Quitar los filtros", en: "Clear the filters" },

  // validation
  "validation.required": { es: "Este campo es obligatorio.", en: "This field is required." },
  "validation.email": { es: "Introduce un correo válido.", en: "Enter a valid e-mail." },
  "validation.password12": { es: "Mínimo 12 caracteres.", en: "At least 12 characters." },
  "validation.refFormat": { es: "Solo letras, números y . _ : -", en: "Only letters, digits and . _ : -" },
  "validation.tooLong": { es: "Demasiado largo.", en: "Too long." },
  "validation.timezone": { es: "Usa una zona IANA (por ejemplo Europe/Madrid).", en: "Use an IANA time zone (for example Europe/Madrid)." },

  // status
  "status.active": { es: "Activo", en: "Active" },
  "status.paused": { es: "Suspendido", en: "Suspended" },
  "status.archived": { es: "Archivado", en: "Archived" },
  // Es el estado **en reposo** de un cliente recién creado —existe y todavía
  // no atiende—, no un proceso en marcha. «Aprovisionando» decía lo contrario
  // y dejaba al partner esperando a que terminara algo que no corría (owner,
  // 2026-09-29). El nombre nuevo nombra además su propia salida: el botón
  // «Activar» que ya está en el menú «Más».
  "status.provisioning": { es: "Sin activar", en: "Not activated" },
  "status.staged": { es: "Borrador", en: "Draft" },
  "status.suspended": { es: "Suspendido", en: "Suspended" },
  "status.pending": { es: "Pendiente", en: "Pending" },
  "status.open": { es: "Abierta", en: "Open" },
  "status.closed": { es: "Cerrada", en: "Closed" },
  "status.escalated": { es: "Escalada", en: "Escalated" },
  "status.connected": { es: "Conectado", en: "Connected" },
  "status.disconnected": { es: "Desconectado", en: "Disconnected" },
  "status.degraded": { es: "Degradado", en: "Degraded" },

  // roles
  "role.owner": { es: "Propietario", en: "Owner" },
  "role.admin": { es: "Administrador", en: "Admin" },
  "role.builder": { es: "Constructor", en: "Builder" },
  "role.analyst": { es: "Analista", en: "Analyst" },
  "role.billing": { es: "Facturación", en: "Billing" },
  "role.owner.desc": { es: "Todo, incluida facturación, equipo y borrar clientes.", en: "Everything, including billing, team and deleting clients." },
  "role.admin.desc": { es: "Todo salvo facturación.", en: "Everything except billing." },
  "role.builder.desc": { es: "Clientes, agentes, canales y playground. Sin equipo ni facturación.", en: "Clients, agents, channels and playground. No team, no billing." },
  "role.analyst.desc": { es: "Solo lectura: consumo, metadatos de conversación y auditoría.", en: "Read-only: usage, conversation metadata and audit." },
  "role.billing.desc": { es: "Facturación, plan y recibos. Nada operativo.", en: "Billing, plan and receipts. Nothing operational." },

  // auth
  "login.noAccount": { es: "¿No tienes cuenta?", en: "No account?" },
  "auth.google": { es: "Continuar con Google", en: "Continue with Google" },
  // Spec 009 — el código que lleva la sesión a la app de escritorio. La frase
  // que importa es la segunda: quien llega aquí no sabe por qué no está ya
  // dentro de la aplicación.
  "desktopCode.what": {
    es: "Ya has entrado. Escribe este código en la aplicación de escritorio para entrar también allí.",
    en: "You are in. Type this code into the desktop app to sign in there too.",
  },
  "desktopCode.aria": { es: "Código para la aplicación de escritorio", en: "Code for the desktop app" },
  "desktopCode.expiry": {
    es: "Caduca en 10 minutos y sirve una sola vez. Si se te pasa, vuelve a entrar y te damos otro.",
    en: "It expires in 10 minutes and works once. If it lapses, sign in again for a new one.",
  },
  "desktopCode.failed": {
    es: "No se pudo generar el código. Vuelve a intentarlo desde la aplicación.",
    en: "The code could not be generated. Try again from the app.",
  },
  "auth.google.unverified": {
    es: "Google no confirma que ese correo sea tuyo. Verifícalo en tu cuenta de Google y vuelve.",
    en: "Google does not confirm that address is yours. Verify it in your Google account and come back.",
  },
  "signup.title": { es: "Crea tu cuenta.", en: "Create your account." },
  "signup.body": {
    es: "Te mandamos un enlace para confirmar que el correo es tuyo.",
    en: "We'll send you a link to confirm the address is yours.",
  },
  "signup.submit": { es: "Continuar", en: "Continue" },
  "signup.sent.title": { es: "Revisa tu correo", en: "Check your inbox" },
  "signup.sent.body": {
    es: "Si esa dirección puede registrarse, ya tiene un enlace esperando. Caduca en 24 horas.",
    en: "If that address can be registered, a link is already waiting. It expires in 24 hours.",
  },
  "signup.haveAccount": { es: "¿Ya tienes cuenta?", en: "Already have an account?" },
  "signup.tooMany": {
    es: "Demasiadas solicitudes. Prueba dentro de un minuto.",
    en: "Too many requests. Try again in a minute.",
  },
  "signup.invalidLink": { es: "Este enlace ya no vale", en: "This link is no longer valid" },
  "signup.invalidLink.body": {
    es: "Puede haber caducado, haberse usado ya, o haber quedado sustituido por otro más reciente. Pide uno nuevo.",
    en: "It may have expired, been used, or been replaced by a newer one. Request a new one.",
  },
  "signup.finish.title": { es: "Ya casi.", en: "Almost there." },
  "signup.finish.meta": { es: "Crea tu cuenta", en: "Create your account" },
  "signup.finish.body": {
    es: "Sólo falta cómo se llama tu empresa y una contraseña.",
    en: "Just your company name and a password.",
  },
  "signup.company": { es: "Nombre de la empresa", en: "Company name" },
  "signup.company.help": {
    es: "El que verán tus clientes. Se puede cambiar después.",
    en: "The one your clients will see. You can change it later.",
  },
  "signup.yourName": { es: "Tu nombre", en: "Your name" },
  "signup.finish.submit": { es: "Crear mi cuenta", en: "Create my account" },
  "signup.alreadyMember": {
    es: "Ese correo ya pertenece a una empresa. Entra con él.",
    en: "That address already belongs to a company. Sign in instead.",
  },
  "login.eyebrow": { es: "Consola de partners", en: "Partner console" },
  "login.title": { es: "Inicia sesión.", en: "Sign in." },
  "login.email": { es: "Correo", en: "E-mail" },
  "login.password": { es: "Contraseña", en: "Password" },
  "login.submit": { es: "Entrar", en: "Sign in" },
  "login.invalid": { es: "Correo o contraseña incorrectos.", en: "Wrong e-mail or password." },
  "login.emailInvalid": { es: "Introduce un correo válido.", en: "Enter a valid e-mail." },
  "login.tooMany": { es: "Demasiados intentos. Espera un minuto y vuelve a probar.", en: "Too many attempts. Wait a minute and try again." },
  "login.passwordRequired": { es: "Introduce tu contraseña.", en: "Enter your password." },
  // Decía «Escríbenos», sin enlace y sin dirección: una salida que no lleva a
  // ninguna parte. Y mientras tanto, quien tiene Google podía entrar con el
  // botón de arriba, porque el vínculo se hace por correo verificado. Hasta que
  // exista el restablecimiento (evaluación `recuperar-la-contrasena`), esto
  // dice las dos verdades: la vía que hay y la que no.
  // Spec 011: esta frase prometía una salida sin destino, y después dijo la
  // verdad incómoda de que no había ninguna. Ahora la hay, así que vuelve a
  // ser un enlace — y el texto no menciona Google: quien llega aquí ya tiene
  // el botón dos centímetros más arriba.
  "login.forgot": { es: "¿Has olvidado la contraseña?", en: "Forgot your password?" },
  "forgot.title": { es: "Recupera tu cuenta.", en: "Recover your account." },
  "forgot.body": {
    es: "Escribe tu dirección y te mandamos un enlace para elegir una contraseña nueva.",
    en: "Type your address and we'll send you a link to pick a new password.",
  },
  "forgot.submit": { es: "Mandarme el enlace", en: "Send me the link" },
  // El botón dice lo que está pasando, no solo se apaga. Los dos gestos tardan
  // de verdad —uno manda un correo, el otro calcula un scrypt y cierra todas
  // las sesiones— y un botón gris sin texto durante un segundo se parece
  // demasiado a un botón roto.
  "forgot.submitting": { es: "Mandando el enlace…", en: "Sending the link…" },
  "forgot.backToLogin": { es: "Volver a la entrada", en: "Back to sign in" },
  // §V — la ausencia se diseña: mientras el enlace no llega, la pantalla no
  // finge que ya está. Dice qué mirar y en cuánto tiempo. Y dice «si esa
  // dirección tiene cuenta» porque es literalmente lo que sabe: la respuesta
  // es la misma exista o no, y prometer más sería mentir por amabilidad.
  "forgot.sent.title": { es: "Mira tu correo", en: "Check your inbox" },
  "forgot.sent.body": {
    es: "Si esa dirección tiene cuenta, ya tiene un enlace esperando. Caduca en una hora y sirve una sola vez.",
    en: "If that address has an account, a link is already waiting. It expires in one hour and works once.",
  },
  "forgot.sent.late": {
    es: "¿No llega? Mira también el correo no deseado. Pasados unos minutos puedes pedir otro: el anterior dejará de valer.",
    en: "Nothing yet? Check your spam folder too. After a few minutes you can ask for another — the previous one stops working.",
  },
  "reset.title": { es: "Elige una contraseña nueva.", en: "Pick a new password." },
  "reset.password": { es: "Contraseña nueva", en: "New password" },
  // Corto a propósito. `Button` lleva `whitespace-nowrap` y `size="lg"` es
  // altura fija, así que una frase entera aquí desborda en horizontal a 320 px
  // (WCAG 1.4.10) y en alemán mucho antes. La consecuencia —que esto te deja
  // fuera de todas partes— la lleva el aviso de arriba, que es donde R3.6 pide
  // que esté: **antes** de pulsar, no dentro del botón.
  "reset.submit": { es: "Cambiar la contraseña", en: "Change the password" },
  "reset.submitting": { es: "Cambiando…", en: "Changing…" },
  // R3.6 — el coste se dice ANTES, no después. Con la 012 entregada, volver a
  // entrar en una máquina es abrir la aplicación, no repetir una ceremonia.
  "reset.warning.title": { es: "Esto te deja fuera de todas partes", en: "This signs you out everywhere" },
  "reset.warning.body": {
    es: "Al cambiarla se cierran todas tus sesiones abiertas y se dan de baja tus máquinas. Tendrás que volver a entrar en cada una: abre la aplicación y entra con la contraseña nueva.",
    en: "Changing it closes every session you have open and unregisters your machines. You will sign in again on each one: open the app and sign in with the new password.",
  },
  "reset.done.title": { es: "Contraseña cambiada", en: "Password changed" },
  "reset.done.body": {
    es: "Ya puedes entrar con la nueva. Tus otras sesiones y tus máquinas han quedado fuera: vuelve a entrar en cada una.",
    en: "You can sign in with it now. Your other sessions and machines are out: sign in again on each one.",
  },
  "reset.deadLink": { es: "Este enlace ya no vale", en: "This link is no longer valid" },
  "reset.deadLink.body": {
    es: "Puede haber caducado, haberse usado ya, o haber quedado sustituido por otro más reciente. Pide uno nuevo.",
    en: "It may have expired, been used, or been replaced by a newer one. Request a new one.",
  },
  "reset.askAnother": { es: "Pedir otro enlace", en: "Request another link" },
  "noAccess.title": { es: "Tu cuenta no tiene acceso a ningún partner", en: "Your account has no partner access" },
  "noAccess.body": { es: "Pide a un propietario o administrador de tu partner que te invite, o vuelve a intentarlo con la cuenta correcta.", en: "Ask an owner or admin of your partner to invite you, or try again with the right account." },
  "noAccess.disabled": { es: "La consola aún no está activada para tu partner. Auphere la enciende partner a partner durante el piloto.", en: "The console is not enabled for your partner yet. Auphere turns it on partner by partner during the pilot." },
  "invite.title": { es: "Te han invitado a la consola", en: "You've been invited to the console" },
  "invite.meta": { es: "Invitación", en: "Invitation" },
  "invite.body": { es: "{partner} te invita a entrar como {role}. Crea tu contraseña para aceptar.", en: "{partner} invites you to join as {role}. Create your password to accept." },
  "invite.expires": { es: "La invitación caduca el {date}.", en: "The invitation expires on {date}." },
  "invite.name": { es: "Tu nombre", en: "Your name" },
  "invite.password": { es: "Contraseña (mínimo 12 caracteres)", en: "Password (12 characters minimum)" },
  "invite.submit": { es: "Aceptar invitación", en: "Accept invitation" },
  "invite.invalid": { es: "Esta invitación no existe o ha caducado.", en: "This invitation does not exist or has expired." },
  "invite.invalid.body": { es: "Pide una nueva a quien te invitó.", en: "Ask the person who invited you for a new one." },
  "invite.emailMismatch": { es: "La invitación fue emitida para otro correo.", en: "The invitation was issued to a different e-mail." },
  "invite.alreadyMember": { es: "Esta cuenta ya pertenece a un partner.", en: "This account already belongs to a partner." },
  "invite.accountExists": { es: "Ya existe una cuenta con este correo: escribe su contraseña para aceptar.", en: "An account already exists for this e-mail: type its password to accept." },
  "invite.signInHint": { es: "Si ya tienes cuenta con este correo, escribe su contraseña actual.", en: "If you already have an account with this e-mail, type its current password." },

  // home
  "home.title": { es: "Resumen", en: "Overview" },
  "home.activeClients": { es: "Clientes activos", en: "Active clients" },
  "home.quota": { es: "Cuota de clientes", en: "Client quota" },
  "home.conversations30": { es: "Conversaciones (30 días)", en: "Conversations (30 days)" },
  "home.pending": { es: "Acciones pendientes", en: "Pending actions" },
  "home.pending.none": { es: "Nada pendiente", en: "Nothing pending" },
  "home.pending.item": { es: "{count} cliente(s) sin agente o sin canal", en: "{count} client(s) without agent or channel" },
  "home.team": { es: "Miembros del equipo", en: "Team members" },
  "home.welcome": { es: "Hola, {name}", en: "Hello, {name}" },

  // clients
  "clients.title": { es: "Clientes", en: "Clients" },
  "clients.description": { es: "Cada cliente tiene su agente, sus canales y su consumo. Aislados entre sí.", en: "Each client has its own agent, channels and usage. Isolated from each other." },
  "clients.new": { es: "Nuevo cliente", en: "New client" },
  "clients.search": { es: "Buscar por nombre o referencia", en: "Search by name or reference" },
  "clients.empty.title": { es: "Todavía no hay clientes", en: "No clients yet" },
  "clients.empty.body": { es: "Crea el primero: en unos minutos tendrás un agente borrador listo para el playground.", en: "Create the first one: in a few minutes you'll have a draft agent ready for the playground." },
  "clients.empty.filtered": { es: "Ningún cliente coincide con el filtro", en: "No client matches the filter" },
  "clients.error": { es: "No se pudieron cargar los clientes", en: "Could not load clients" },
  "clients.ref": { es: "Referencia", en: "Reference" },
  // Spec 019: el crédito, en la lista. Sustituye a la etiqueta «sin cupo»,
  // que decía que faltaba pero no cuánto.
  "clients.col.credit": { es: "Saldo", en: "Balance" },
  "clients.col.credit.value": { es: "{remaining} de {cap}", en: "{remaining} of {cap}" },
  "clients.col.credit.none": { es: "Sin asignar", en: "Not assigned" },
  "clients.col.credit.unlimited": { es: "Ilimitado · Auphere", en: "Unlimited · Auphere" },
  "clients.timezone": { es: "Zona horaria", en: "Time zone" },
  "clients.timezone.placeholder": { es: "Elige una zona horaria", en: "Pick a time zone" },
  "clients.count": { es: "{count} cliente(s)", en: "{count} client(s)" },
  "clients.filter.all": { es: "Todos", en: "All" },
  "clients.create.title": { es: "Nuevo cliente", en: "New client" },
  "clients.create.body": { es: "Datos básicos. El agente borrador y el canal se configuran después, desde la ficha.", en: "Basics. The draft agent and the channel are set up next, from the client page." },
  "clients.create.refHint": { es: "Tu identificador para este cliente (letras, números, guiones). Se usa en la API y no se puede cambiar.", en: "Your identifier for this client (letters, digits, dashes). Used in the API, and cannot be changed." },
  "clients.create.submit": { es: "Crear cliente", en: "Create client" },
  "clients.create.done": { es: "Cliente creado", en: "Client created" },
  "clients.create.duplicate": { es: "Ya existe un cliente con esta referencia.", en: "A client with this reference already exists." },
  "clients.detail.health": { es: "Estado", en: "Health" },
  "clients.detail.ready": { es: "Listo para atender", en: "Ready to serve" },
  "clients.detail.missing": { es: "Falta: {items}", en: "Missing: {items}" },
  "clients.detail.missing.agent": { es: "agente publicado", en: "published agent" },
  "clients.detail.missing.whatsapp": { es: "WhatsApp conectado", en: "WhatsApp connected" },
  "clients.detail.missing.activation": { es: "activación", en: "activation" },
  "clients.detail.missing.quota": { es: "saldo", en: "balance" },
  "clients.health.outOfQuota": { es: "Sin saldo: sus mensajes no se atienden. Asígnale saldo en Consumo.", en: "No balance left: its messages are not answered. Assign it balance in Usage." },
  "clients.health.fix.agent": { es: "Publicar un agente", en: "Publish an agent" },
  "clients.health.fix.whatsapp": { es: "Conectar WhatsApp", en: "Connect WhatsApp" },
  "clients.health.fix.quota": { es: "Asignar saldo", en: "Assign balance" },
  "clients.health.fix.activation": { es: "Activar el cliente", en: "Activate the client" },
  "clients.detail.whatsapp": { es: "WhatsApp", en: "WhatsApp" },
  "clients.detail.agent": { es: "Agente", en: "Agent" },
  "clients.detail.agentVersion": { es: "Versión {v} activa", en: "Version {v} active" },
  "clients.detail.noAgent": { es: "Sin versión publicada", en: "No published version" },
  "clients.tabs.overview": { es: "Resumen", en: "Overview" },
  "clients.tabs.agent": { es: "Agente", en: "Agent" },
  "clients.tabs.channels": { es: "Canales", en: "Channels" },
  "clients.tabs.conversations": { es: "Conversaciones", en: "Conversations" },
  "clients.tabs.settings": { es: "Ajustes", en: "Settings" },
  "clients.action.pause": { es: "Suspender", en: "Suspend" },
  "clients.action.resume": { es: "Reactivar", en: "Reactivate" },
  "clients.action.archive": { es: "Archivar", en: "Archive" },
  "clients.action.unarchive": { es: "Desarchivar", en: "Unarchive" },
  "clients.action.delete": { es: "Eliminar", en: "Delete" },
  "clients.action.activate": { es: "Activar", en: "Activate" },
  "clients.delete.title": { es: "Eliminar {name}", en: "Delete {name}" },
  "clients.delete.body": { es: "Se borran agente, canales, conversaciones y consumo. Es irreversible. La auditoría se conserva anonimizada.", en: "Agent, channels, conversations and usage are erased. Irreversible. The audit trail is kept anonymised." },
  "clients.delete.confirm": { es: "Eliminar definitivamente", en: "Delete permanently" },
  "clients.delete.mustArchive": { es: "Archiva el cliente antes de eliminarlo.", en: "Archive the client before deleting it." },
  "clients.pause.title": { es: "Suspender {name}", en: "Suspend {name}" },
  "clients.pause.body": { es: "El agente deja de atender hasta que lo reactives. No se borra nada.", en: "The agent stops serving until you reactivate it. Nothing is deleted." },
  "clients.pause.confirm": { es: "Suspender", en: "Suspend" },
  "clients.archive.title": { es: "Archivar {name}", en: "Archive {name}" },
  "clients.archive.body": { es: "El cliente deja de atender y sale de la lista. Puedes desarchivarlo después.", en: "The client stops serving and leaves the list. You can unarchive it later." },
  "clients.archive.confirm": { es: "Archivar", en: "Archive" },
  "clients.settings.title": { es: "Ajustes del cliente", en: "Client settings" },
  "clients.settings.saved": { es: "Ajustes guardados", en: "Settings saved" },
  "clients.settings.danger": { es: "Zona de riesgo", en: "Danger zone" },
  "clients.channels.number": { es: "Número", en: "Number" },
  "clients.channels.role": { es: "Rol del canal", en: "Channel role" },

  // agent
  "agent.title": { es: "Agente", en: "Agent" },
  "agent.description": { es: "Versiones del prompt. Publicar crea una versión activa, revertir vuelve a cualquier anterior.", en: "Prompt versions. Publishing makes a version active, rollback returns to any earlier one." },
  "agent.active": { es: "Activa", en: "Active" },
  "agent.versions": { es: "Versiones", en: "Versions" },
  "agent.empty": { es: "Este cliente aún no tiene ninguna versión del agente", en: "This client has no agent version yet" },
  "agent.empty.body": { es: "Escribe el primer prompt y guárdalo como borrador. Publícalo cuando lo hayas probado.", en: "Write the first prompt and save it as a draft. Publish it once tested." },
  "agent.draft.title": { es: "Nuevo borrador", en: "New draft" },
  "agent.draft.from": { es: "A partir de la versión {v}", en: "Based on version {v}" },
  "agent.draft.prompt": { es: "Prompt del sistema", en: "System prompt" },
  "agent.draft.save": { es: "Guardar borrador", en: "Save draft" },
  "agent.draft.saved": { es: "Borrador guardado como versión {v}", en: "Draft saved as version {v}" },
  "agent.publish": { es: "Publicar", en: "Publish" },
  "agent.publish.title": { es: "Publicar la versión {v}", en: "Publish version {v}" },
  "agent.publish.body": { es: "Los próximos mensajes de los clientes finales los atenderá esta versión. Puedes revertir en un clic.", en: "Upcoming end-customer messages will be handled by this version. You can roll back in one click." },
  "agent.published": { es: "Versión {v} publicada", en: "Version {v} published" },
  "agent.rollback": { es: "Revertir a esta", en: "Roll back to this" },
  "agent.rollback.title": { es: "Volver a la versión {v}", en: "Roll back to version {v}" },
  "agent.rollback.body": { es: "Los próximos mensajes los atenderá la versión {v}. La {active} se queda en el historial: puedes volver a ella cuando quieras.", en: "Upcoming messages will be handled by version {v}. Version {active} stays in the history, and you can return to it any time." },
  "agent.rollback.confirm": { es: "Volver a esta versión", en: "Roll back" },
  "agent.rolledBack": { es: "Revertido a la versión {v}", en: "Rolled back to version {v}" },
  "agent.diff": { es: "Diferencias con la activa", en: "Diff against active" },
  "agent.diff.none": { es: "Idéntica a la versión activa.", en: "Identical to the active version." },
  "agent.tools": { es: "Herramientas", en: "Tools" },
  "agent.by": { es: "por {who}", en: "by {who}" },
  "agent.promptTooShort": { es: "El prompt no puede estar vacío.", en: "The prompt cannot be empty." },
  "agent.viewPrompt": { es: "Ver prompt", en: "View prompt" },
  "agent.hidePrompt": { es: "Ocultar prompt", en: "Hide prompt" },
  "agent.actions.aria": { es: "Opciones de la versión {v}", en: "Options for version {v}" },

  // conversations
  "conv.title": { es: "Conversaciones", en: "Conversations" },
  "conv.description": { es: "Metadatos: volumen, estado, errores y latencia. El contenido de los mensajes nunca sale del sistema.", en: "Metadata: volume, state, errors and latency. Message content never leaves the system." },
  "conv.empty": { es: "Sin conversaciones en el periodo", en: "No conversations in the period" },
  "conv.turns": { es: "Turnos", en: "Turns" },
  "conv.failed": { es: "Fallidos", en: "Failed" },
  // Spec 024: entrantes sin respuesta porque el número no está en la lista.
  "conv.unanswered": { es: "Sin responder", en: "Unanswered" },
  "conv.unanswered.reason": { es: "{n} sin responder · número no permitido", en: "{n} unanswered · number not allowed" },
  "conv.stats.unanswered": { es: "Sin responder (número no permitido)", en: "Unanswered (number not allowed)" },
  "conv.latency": { es: "Latencia media", en: "Avg latency" },
  "conv.started": { es: "Inicio", en: "Started" },
  "conv.last": { es: "Última actividad", en: "Last activity" },
  "conv.channel": { es: "Canal", en: "Channel" },
  "conv.duration": { es: "Duración", en: "Duration" },
  "conv.filter.errors": { es: "Solo con errores", en: "Only with errors" },
  "conv.filter.escalated": { es: "Solo escaladas", en: "Only escalated" },
  "conv.stats.total": { es: "Conversaciones", en: "Conversations" },
  "conv.stats.escalated": { es: "Escaladas", en: "Escalated" },
  "conv.stats.failed": { es: "Mensajes fallidos", en: "Failed messages" },
  "conv.privacy": { es: "Por diseño, la consola no muestra el texto de los mensajes (son datos personales de terceros). Para depurar, usa el playground.", en: "By design the console does not show message text (third-party personal data). Use the playground to debug." },

  // usage
  "usage.title": { es: "Consumo", en: "Usage" },
  "usage.description": { es: "Tu saldo, lo que puede gastar cada cliente y lo que se gasta cada día.", en: "Your balance, what each client may spend and what is spent each day." },
  "usage.period": { es: "Últimos {days} días", en: "Last {days} days" },
  "usage.meter": { es: "Medidor", en: "Meter" },
  "usage.source": { es: "Origen", en: "Source" },
  "usage.source.channel": { es: "Canal", en: "Channel" },
  "usage.source.qa": { es: "Pruebas", en: "Tests" },
  "usage.quantity": { es: "Cantidad", en: "Quantity" },
  "usage.billable": { es: "Facturable", en: "Billable" },
  "usage.records": { es: "Registros", en: "Records" },
  "usage.client": { es: "Cliente", en: "Client" },
  "usage.empty": { es: "Sin consumo en el periodo", en: "No usage in the period" },
  "usage.totals": { es: "Totales facturables", en: "Billable totals" },
  "usage.export": { es: "Exportar CSV", en: "Export CSV" },
  "usage.all": { es: "Todos los clientes", en: "All clients" },

  // audit
  "audit.title": { es: "Auditoría", en: "Audit" },
  "audit.description": { es: "Quién hizo qué, sobre qué cliente y cuándo.", en: "Who did what, on which client, and when." },
  "audit.empty": { es: "Sin actividad registrada", en: "No activity recorded" },

  // team
  "team.title": { es: "Equipo", en: "Team" },
  // Spec 003 — el techo de ejecución local del partner (R10.1).
  "team.localExec.title": { es: "Ejecución en las máquinas del equipo", en: "Running on the team's machines" },
  "team.localExec.description": {
    es: "Hasta dónde puede llegar cada persona con su propia máquina. Los programas que un teammate puede ejecutar los sigue fijando la lista de cada cliente. Esto solo acota si se pregunta antes.",
    en: "How far each person may go with their own machine. Which programs a teammate may run is still set by each client's list. This only bounds whether they are asked first.",
  },
  "team.localExec.always": { es: "Cada persona decide", en: "Each person decides" },
  "team.localExec.ask": { es: "Preguntar siempre", en: "Always ask" },
  "team.localExec.never": { es: "Nadie ejecuta", en: "Nobody runs anything" },
  "team.localExec.note": {
    es: "Bajarlo tiene efecto en la siguiente petición. No revoca los permisos de comandos ya concedidos: esos se quitan en el puesto de trabajo del cliente, donde consta quién los dio.",
    en: "Lowering it applies to the next request. It does not revoke command permissions already granted: those are removed in the client's workstation, where it says who granted them.",
  },
  "team.localExec.failed": { es: "No se pudo guardar. El techo sigue como estaba.", en: "Could not save. The ceiling is unchanged." },
  "team.localExec.readOnly": { es: "Solo el propietario y los administradores pueden cambiarlo.", en: "Only the owner and admins can change it." },
  "team.description": { es: "Quién puede entrar en la consola de tu partner y con qué rol.", en: "Who can enter your partner's console and with which role." },
  "team.invite": { es: "Invitar", en: "Invite" },
  "team.invite.title": { es: "Invitar a alguien", en: "Invite someone" },
  "team.invite.body": { es: "Recibirá un enlace que caduca a los 21 días. Elige un rol por su trabajo, no por permisos.", en: "They'll get a link that expires in 21 days. Pick a role by job, not by permission." },
  "team.invite.sent": { es: "Invitación creada", en: "Invitation created" },
  "team.invite.link": { es: "Enlace de aceptación (compártelo si el correo no llega):", en: "Accept link (share it if the e-mail doesn't arrive):" },
  "team.invite.emailSent": { es: "Correo enviado a {email}.", en: "E-mail sent to {email}." },
  "team.invite.emailNotSent": { es: "El correo no está configurado en este entorno, así que comparte el enlace.", en: "E-mail is not configured in this environment, so share the link." },
  "team.invite.alreadyMember": { es: "Ese correo ya es miembro de este partner.", en: "That e-mail is already a member of this partner." },
  "team.members": { es: "Miembros", en: "Members" },
  "team.invitations": { es: "Invitaciones pendientes", en: "Pending invitations" },
  "team.invitations.empty": { es: "No hay invitaciones pendientes.", en: "No pending invitations." },
  "team.you": { es: "tú", en: "you" },
  "team.changeRole": { es: "Cambiar rol", en: "Change role" },
  "team.suspend": { es: "Suspender", en: "Suspend" },
  "team.reactivate": { es: "Reactivar", en: "Reactivate" },
  "team.remove": { es: "Quitar del equipo", en: "Remove from team" },
  "team.remove.title": { es: "Quitar a {email}", en: "Remove {email}" },
  "team.remove.body": { es: "Perderá el acceso de inmediato. Puedes volver a invitarle.", en: "They lose access immediately. You can invite them again." },
  "team.revoke": { es: "Revocar", en: "Revoke" },
  "team.expires": { es: "Caduca", en: "Expires" },
  "team.lastOwner": { es: "Un partner necesita al menos un propietario activo.", en: "A partner needs at least one active owner." },
  "team.selfChange": { es: "No puedes cambiar tu propia membresía, pídeselo a otro propietario o administrador.", en: "You cannot change your own membership, ask another owner or admin." },
  "team.joined": { es: "Se unió", en: "Joined" },
  "team.updated": { es: "Equipo actualizado", en: "Team updated" },

  // keys
  "keys.title": { es: "Claves de API", en: "API keys" },
  "keys.description": { es: "Para integrar tu propio sistema con la API de partners. La clave se muestra una sola vez.", en: "To integrate your own system with the partner API. The key is shown once." },
  "keys.new": { es: "Nueva clave", en: "New key" },
  "keys.empty": { es: "Todavía no hay claves", en: "No keys yet" },
  "keys.empty.body": { es: "Crea una clave para aprovisionar clientes o enviar difusiones desde tu sistema.", en: "Create a key to provision clients or send broadcasts from your system." },
  "keys.type": { es: "Tipo", en: "Type" },
  "keys.scopes": { es: "Permisos", en: "Scopes" },
  "keys.never": { es: "Nunca", en: "Never" },
  "keys.rotate": { es: "Rotar", en: "Rotate" },
  "keys.revoke": { es: "Revocar", en: "Revoke" },
  "keys.revoked": { es: "Revocada", en: "Revoked" },
  "keys.grace": { es: "En gracia hasta {date}", en: "In grace until {date}" },
  "keys.created.title": { es: "Guarda esta clave ahora", en: "Save this key now" },
  "keys.created.body": { es: "No volverá a mostrarse. Si la pierdes, rota la clave.", en: "It will not be shown again. If you lose it, rotate the key." },
  "keys.create.title": { es: "Nueva clave de API", en: "New API key" },
  "keys.create.body": { es: "Elige tipo y permisos.", en: "Choose type and permissions." },
  "keys.rotate.title": { es: "Rotar la clave {prefix}", en: "Rotate key {prefix}" },
  "keys.rotate.body": { es: "Se crea una clave nueva y la actual sigue funcionando 24 h para que despliegues sin corte.", en: "A new key is created, and the current one keeps working for 24 h so you can deploy without downtime." },
  "keys.revoke.title": { es: "Revocar la clave {prefix}", en: "Revoke key {prefix}" },
  "keys.revoke.body": { es: "Deja de funcionar inmediatamente, sin periodo de gracia.", en: "It stops working immediately, with no grace period." },
  "keys.scope.provision": { es: "Aprovisionar clientes", en: "Provision clients" },
  "keys.scope.broadcasts": { es: "Difusiones", en: "Broadcasts" },
  "keys.type.live": { es: "Producción", en: "Live" },
  "keys.type.test": { es: "Pruebas", en: "Test" },

  // billing
  "billing.title": { es: "Facturación", en: "Billing" },
  "billing.description": { es: "Tu plan, tus recibos y tus datos de facturación.", en: "Your plan, your receipts and your billing details." },
  "billing.descriptionFree": { es: "Tu saldo, tus recibos y tus datos de facturación. La consola es gratis: pagas solo el consumo de tus clientes.", en: "Your balance, your receipts and your billing details. The console is free: you only pay for what your clients use." },
  "billing.email": { es: "Correo de facturación", en: "Billing e-mail" },
  "billing.receipts": { es: "Recibos", en: "Receipts" },
  "billing.receipts.empty": { es: "Todavía no hay recibos", en: "No receipts yet" },
  "billing.period": { es: "Periodo", en: "Period" },
  "billing.total": { es: "Total", en: "Total" },
  "billing.due": { es: "Vencimiento", en: "Due" },
  "billing.notSet": { es: "No configurado.", en: "Not set." },
  "billing.email.fallback": { es: "No configurado. Los avisos van a {email}.", en: "Not set. Notices go to {email}." },
  "billing.email.add": { es: "Añadir", en: "Add" },
  "billing.email.change": { es: "Cambiar", en: "Change" },
  "billing.email.cancel": { es: "Cancelar", en: "Cancel" },
  "billing.email.help": {
    es: "Aquí llegan los recibos y los avisos de cobro, como la confirmación de un pago con tarjeta. Déjalo vacío para usar el correo de contacto.",
    en: "Receipts and charge notices go here, such as confirming a card payment. Leave it empty to use the contact e-mail.",
  },
  "billing.email.saved": { es: "Correo de facturación guardado.", en: "Billing e-mail saved." },
  "billing.email.invalid": { es: "Escribe un correo válido.", en: "Enter a valid e-mail." },
} as const;

/** Lane message modules (``i18n/lanes/<lane>.ts``) — each lane owns its file. */
const messages = {
  ...core,
  ...agentToolsMessages,
  ...agentsMessages,
  ...playgroundMessages,
  ...membershipMessages,
  ...workstationMessages,
  ...channelsMessages,
  ...homeUsageMessages,
  ...onboardingMessages,
  ...companionMessages,
  ...recordMessages,
  ...summaryMessages,
  ...capabilitiesMessages,
  ...liteMessages,
  ...inboxMessages,
  ...reservasMessages,
  // Spec 043, requisito 15: las plantillas de WhatsApp de Reservas (Ajustes).
  ...reservasTemplatesMessages,
  ...shellMessages,
  ...businessMessages,
  ...builderMessages,
  ...builderQualityMessages,
  ...builderLifeMessages,
  ...builderKnowledgeMessages,
  ...builderChannelsMessages,
  ...moneyMessages,
  ...noticesMessages,
  ...partnerViewsMessages,
  ...inboxCorrectMessages,
  // Spec 056 (requisito 3): la pestaña «Acceso» de un cliente.
  ...clientAccessMessages,
  ...adsMessages,
  ...agentImproveMessages,
  ...builderConnectorsMessages,
  ...connectorToolsMessages,
  ...builderModelQualityMessages,
  // Spec 065: Agente › Avanzado › Modelo.
  ...builderModelMessages,
  ...clientsProtoMessages,
  ...agentProtoMessages,
  ...accountProtoMessages,
  ...businessProtoMessages,
  ...channelsProtoMessages,
  ...amendmentMessages,
  ...amendment1030Messages,
  // Spec 057: la agenda desde el agente.
  ...agendaMessages,
  // Spec 066: Entrar con el líquido vivo.
  ...authEntrarMessages,
  // Spec 067: crear cuenta.
  ...authAltaMessages,
  // Spec 071: lo que te necesita.
  ...attentionMessages,
  // Spec 077: la página pública a la que vuelve quien paga en Stripe.
  ...paymentReturnMessages,
  // Spec 083: el informe de un cliente.
  ...metricsMessages,
  ...schedulesMessages,
  // Spec 087: los tickets de partners.
  ...supportMessages,
  // Spec 097: la página pública donde un profesional conecta su calendario.
  ...connectCalendarMessages,
} as const;

export type MessageKey = keyof typeof messages;

export function t(locale: Locale, key: MessageKey, vars?: Record<string, string | number>): string {
  const entry = messages[key];
  let out: string = entry[locale] ?? entry.es;
  if (vars) for (const [k, v] of Object.entries(vars)) out = out.replaceAll(`{${k}}`, String(v));
  return out;
}

export function statusKey(status: string): MessageKey {
  const key = `status.${status}` as MessageKey;
  return key in messages ? key : "status.active";
}

export function roleKey(role: string): MessageKey {
  const key = `role.${role}` as MessageKey;
  return key in messages ? key : "role.analyst";
}

export { messages };
