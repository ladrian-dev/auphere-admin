/**
 * The app's own words (spec 031), Spanish. The Consola Lite's vocabulary comes
 * generated from the console (`lite.gen.ts`); these are only what the phone
 * says and the web does not: tabs, signing in, settings, notices.
 */
import { atenderEs } from "./atender.es";
import { avisosEs } from "./avisos.es";
import { fabricaEs } from "./fabrica.es";
import { mejorasEs } from "./mejoras.es";
import { reservasEs } from "./reservas.es";
import { v13ComunEs } from "./v13-comun.es";
import { v13InicioEs } from "./v13-inicio.es";
import { v13BandejaEs } from "./v13-bandeja.es";
import { v13ReservasEs } from "./v13-reservas.es";
import { v13ConsumoEs } from "./v13-consumo.es";
import { v13EntrarEs } from "./v13-entrar.es";
import { demoEs } from "./demo.es";
import { formatosEs } from "./formatos.es";

export const appEs = {
  ...reservasEs,
  ...mejorasEs,
  ...avisosEs,
  ...atenderEs,
  ...fabricaEs,
  ...v13ComunEs,
  ...v13InicioEs,
  ...v13BandejaEs,
  ...demoEs,
  ...formatosEs,
  ...v13ReservasEs,
  ...v13ConsumoEs,
  ...v13EntrarEs,
  // ── tabs (R3) ────────────────────────────────────────────────────
  "app.tab.panel": "Inicio",
  "app.tab.inbox": "Bandeja",
  "app.tab.reservas": "Reservas",
  "app.tab.usage": "Consumo",
  "app.settings": "Ajustes",
  "app.settings.open": "Abrir ajustes",
  // ── sign in (R1) ─────────────────────────────────────────────────
  "app.signIn.title": "Tu negocio, en el bolsillo",
  "app.signIn.body": "Atiende las conversaciones que esperan a una persona y mira cómo va tu consumo, estés donde estés.",
  "app.signIn.cta": "Entrar",
  "app.signIn.busy": "Entrando…",
  "app.signIn.footnote": "Entra con el correo con el que Auphere te dio acceso.",
  "app.signIn.email": "Correo",
  "app.signIn.password": "Contraseña",
  "app.signIn.show": "Mostrar la contraseña",
  "app.signIn.hide": "Ocultar la contraseña",
  "app.signIn.forgot": "¿Olvidaste tu contraseña?",
  "app.signIn.or": "o",
  "app.signIn.google": "Continuar con Google",
  "app.signIn.missing": "Escribe tu correo y tu contraseña.",
  "app.signIn.invalid": "El correo o la contraseña no son correctos.",
  "app.signIn.rateLimited": "Demasiados intentos. Espera un minuto y vuelve a probar.",
  "app.signIn.googleMismatch":
    "Esa cuenta de Google no es la del correo con el que Auphere te dio acceso. Elige esa cuenta, o entra con tu contraseña.",
  "app.signIn.googleUnavailable": "Ahora no se puede entrar con Google. Entra con tu correo y tu contraseña.",
  "app.forgot.title": "Crea una contraseña nueva",
  "app.forgot.body": "Escribe el correo con el que entras y te mandamos un enlace para crear una nueva.",
  "app.forgot.cta": "Enviar el enlace",
  "app.forgot.sent":
    "Si ese correo tiene acceso, te hemos enviado un enlace. Ábrelo, crea la contraseña y vuelve aquí para entrar.",
  "app.forgot.missing": "Escribe tu correo.",
  "app.forgot.failed": "No pudimos enviarlo. Inténtalo de nuevo.",
  "app.forgot.back": "Volver a entrar",
  "app.signIn.cancelled": "No terminaste de entrar. Vuelve a intentarlo cuando quieras.",
  "app.signIn.failed": "No pudimos completar la entrada. Inténtalo de nuevo.",
  "app.signIn.offline": "No hay conexión. Conéctate a internet para entrar.",
  "app.closed.signed_out": "Cerraste la sesión en este teléfono.",
  "app.closed.closed_by_person": "Cerraste la sesión de este teléfono desde la consola.",
  "app.closed.closed_by_auphere": "Auphere cerró la sesión de este teléfono.",
  "app.closed.access_disabled": "Tu negocio ya no tiene acceso a la app.",
  "app.closed.member_removed": "Ya no tienes acceso a este negocio.",
  "app.closed.password_reset": "Cambiaste tu contraseña: vuelve a entrar.",
  "app.closed.abandoned": "Hacía mucho que no usabas la app en este teléfono: vuelve a entrar.",
  "app.closed.refresh_reused": "Cerramos la sesión por seguridad. Vuelve a entrar.",
  "app.closed.unknown": "Tu sesión terminó. Vuelve a entrar.",
  "app.notClient.title": "Esta app es para los negocios que atiende Auphere",
  "app.notClient.body": "Tu cuenta es de un partner, y esta app es para las personas de los negocios que atiende Auphere.",
  "app.other": "Entrar con otra cuenta",
  "app.noAccess.title": "Tu negocio no tiene acceso a la app",
  "app.noAccess.body":
    "Puede que tu negocio aún no tenga la Consola Lite activa o que tu acceso se haya retirado. Pide acceso a la persona que te invitó a la consola.",
  // ── update (R13) ─────────────────────────────────────────────────
  "app.update.title": "Actualiza Auphere Customers",
  "app.update.body": "Esta versión ya no es compatible. Actualiza la app para seguir.",
  "app.update.cta": "Actualizar",
  // ── states (R14) ─────────────────────────────────────────────────
  "app.offline": "Sin conexión. Ves lo último que se cargó.",
  "app.offline.actions": "Sin conexión: conéctate para hacer cambios.",
  "app.stale": "Sin actualizar desde las {time}",
  "app.retry": "Reintentar",
  "app.loading": "Cargando",
  "app.error.title": "No se pudo cargar",
  "app.error.body": "No pudimos hablar con el servidor. Comprueba tu conexión e inténtalo de nuevo.",
  "app.partial": "Una parte no se pudo cargar. Desliza hacia abajo para intentarlo de nuevo.",
  "app.done": "Listo",
  "app.cancel": "Cancelar",
  "app.close": "Cerrar",
  "app.more": "Más acciones",
  "app.web": "Abrir en la consola web",
  // ── inicio / consumo (R4) ────────────────────────────────────────
  "app.home.greeting": "Hola, {name}",
  "app.usage.days": "Periodo",
  "app.usage.days.n": "{days} días",
  "app.usage.web": "El detalle técnico y la exportación",
  "app.usage.empty": "Cuando tus agentes atiendan conversaciones, aquí verás el gasto de cada día.",
  "app.chart.day": "{day}: {value}",
  // ── bandeja (R5, R6) ─────────────────────────────────────────────
  "app.inbox.agentFilter": "Filtrar por agente",
  "app.inbox.agentFilter.value": "Agente: {name}",
  "app.inbox.giveBackTo": "Devolver a {name}",
  "app.inbox.sendFailed": "No se envió. Toca para reintentar.",
  "app.inbox.retry": "Reintentar envío",
  "app.inbox.tookOver": "Atiendes tú esta conversación",
  "app.inbox.attach.photo": "Hacer una foto",
  "app.inbox.attach.library": "Elegir de la galería",
  "app.inbox.attach.document": "Elegir un PDF",
  "app.inbox.replies.pick": "Insertar respuesta guardada",
  "app.inbox.open.failed": "No se pudo abrir el archivo.",
  "app.inbox.contact": "Contacto",
  "app.inbox.readMore": "Leer más",
  // ── avisos (R8, R10) ─────────────────────────────────────────────
  "app.notices.kind.inbox.waiting": "Una conversación espera a una persona",
  "app.notices.kind.inbox.waiting.hint": "Cuando el agente pide ayuda. Es el aviso urgente.",
  "app.notices.kind.inbox.message_for_you": "Mensaje nuevo donde respondes tú",
  "app.notices.kind.inbox.message_for_you.hint": "Solo en las conversaciones que atiendes.",
  "app.notices.kind.client.balance": "Saldo bajo o agotado",
  "app.notices.kind.client.balance.hint": "Para que pidas más saldo a tiempo.",
  "app.notices.privacy":
    "Con el teléfono bloqueado, el aviso solo enseña su contenido si tu teléfono lo permite. Para ocultarlo: Ajustes del teléfono › Notificaciones › Mostrar previsualizaciones › Si está desbloqueado.",
  "app.notices.allow": "Activar avisos",
  "app.notices.later": "Ahora no",
  "app.notices.section": "Avisos en este teléfono",
  "app.notices.denied": "Los avisos están desactivados en los ajustes del teléfono.",
  "app.notices.denied.open": "Abrir los ajustes del teléfono",
  "app.notices.off": "Aún no activaste los avisos en este teléfono.",
  "app.notices.saveFailed": "No se pudo guardar. Inténtalo de nuevo.",
  "app.notices.placeholder.waiting": "Una conversación espera a una persona",
  "app.notices.placeholder.message": "Mensaje nuevo",
  "app.notices.placeholder.balance": "Aviso de saldo",
  "app.notices.channel.waiting": "Esperan a una persona",
  "app.notices.channel.messages": "Mensajes donde respondes tú",
  "app.notices.channel.balance": "Saldo",
  // ── ajustes (R11) ────────────────────────────────────────────────
  "app.account": "Tu cuenta",
  "app.account.business": "Negocio",
  "app.account.role": "Papel",
  "app.account.role.client": "Persona del negocio",
  "app.signOut": "Cerrar sesión",
  "app.signOut.confirm": "¿Cerrar la sesión en este teléfono?",
  "app.signOut.body": "Dejarás de recibir avisos aquí. Tus otros teléfonos siguen como están.",
  "app.deletion": "Solicitar el borrado de la cuenta",
  "app.deletion.confirm": "¿Solicitar el borrado de tu cuenta?",
  "app.deletion.body":
    "Avisamos a Auphere, que te escribirá al correo para confirmarlo. Tu cuenta y tus datos personales se borran dentro del plazo que marca la ley, un mes como máximo. Mientras tanto puedes seguir usando la app.",
  "app.deletion.sent": "Solicitud enviada. Auphere te escribirá al correo.",
  "app.deletion.failed": "No se pudo enviar la solicitud. Inténtalo de nuevo.",
  "app.deletion.footer": "Auphere te escribirá para confirmarlo y cerrará tu acceso.",
  "app.version": "Versión {version}",
} as const;

export type AppKey = keyof typeof appEs;
