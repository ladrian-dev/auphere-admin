"use client";

import { CircleCheck, ExternalLink, MoreHorizontal, Search } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";

import {
  Button,
  Callout,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Input,
  SegmentedControl,
  Skeleton,
  StatusBadge,
  buttonVariants,
  formatDateTime,
} from "@nexus/ui";

import {
  agentConnectorsAction,
  connectConnectorAction,
  connectorToolsAction,
  reconnectConnectionAction,
  removeActivationAction,
  setActivationAction,
  setConnectorToolAction,
} from "@/app/(console)/clients/[ref]/agents/connector-actions";
import { connectApiKeyAction } from "@/app/(console)/clients/[ref]/integrations/actions";
import { connectorStatusKey, splitCredentials } from "@/components/agent-tools/lib";
import { useLocale, useT } from "@/i18n/client";
import type {
  Activation,
  AffectedSkills,
  AgentConnector,
  ConnectConsent,
  ConnectFormField,
  ConnectResult,
  ConnectorPermission,
  ConnectorSettings,
  ConnectorTools,
} from "@/lib/backend/agent-connectors-types";
import type { ConnectorOut } from "@/lib/backend/agent-tools-types";
import type { AgentAgenda } from "@/lib/backend/agenda-types";
import type { AgentSpec } from "@/lib/backend/builder-types";
import type { CapabilityUpdated } from "@/lib/backend/capabilities";
import { settleAction } from "@/lib/settle-action";

import { AgendaRow, type AgendaActions } from "./agenda-row";
import { skillName, type Result } from "./builder-model";
import { ConnectorLogo, CredentialsForm, PermissionRadios, SettingsDialog } from "./connector-parts";
import { ConnectorToolsDialog } from "./connector-tools-dialog";
import {
  CONNECTED_FILTER,
  authKindLabel,
  categoriesOf,
  categoryLabel,
  categoryOf,
  connectionHref,
  descriptionKey,
  filterConnectors,
  filterCounts,
  isBroken,
  orderConnectors,
  permissionLabel,
  rowLayout,
  rowState,
  skillsUsing,
} from "./connector-model";

type Ids = { ref: string; agent: string };
export type AgentConnectorsActions = {
  load?: (body: Ids) => Promise<Result<AgentConnector[]>>;
  connect?: (body: Ids & { slug: string; permission: ConnectorPermission }) => Promise<Result<ConnectResult>>;
  activate?: (body: Ids & { slug: string; permission: ConnectorPermission; settings: ConnectorSettings }) => Promise<Result<Activation>>;
  remove?: (body: Ids & { slug: string }) => Promise<Result<AffectedSkills>>;
  reconnect?: (body: { ref: string; connection: string }) => Promise<Result<ConnectConsent>>;
  saveKey?: (body: { ref: string; slug: string; secrets: Record<string, string>; endpoint_meta: Record<string, unknown> }) => Promise<Result<ConnectorOut>>;
  tools?: (body: Ids & { slug: string; lang: "es" | "en" }) => Promise<Result<ConnectorTools>>;
  setTool?: (body: Ids & { key: string; enabled: boolean }) => Promise<Result<CapabilityUpdated>>;
  /** Abrir la autorización del proveedor (los tests no abren ventanas). */
  open?: (url: string) => void;
  /** Spec 057: la fila «Agenda (Reservas)»; lo que no se pase, el de servidor. */
  agenda?: Partial<AgendaActions>;
};

const SERVER_ACTIONS: Required<AgentConnectorsActions> = {
  load: (body) => settleAction(agentConnectorsAction(body)),
  connect: (body) => settleAction(connectConnectorAction(body)),
  activate: (body) => settleAction(setActivationAction(body)),
  remove: (body) => settleAction(removeActivationAction(body)),
  reconnect: (body) => settleAction(reconnectConnectionAction(body)),
  saveKey: (body) => settleAction(connectApiKeyAction(body)),
  tools: (body) => settleAction(connectorToolsAction(body)),
  setTool: (body) => settleAction(setConnectorToolAction(body)),
  open: (url) => void window.open(url, "_blank", "noopener,noreferrer"),
  agenda: {},
};

const NO_ACTIONS: AgentConnectorsActions = {};
/** «Todos» en el filtro segmentado. */
const ALL = "all";

/** Una autorización abierta en otra ventana: el enlace por si el navegador la bloqueó. */
type Pending = { slug: string; name: string; consent: ConnectConsent };
/** `inPlace`: se abrió desde fuera de la pestaña (una habilidad, un hallazgo), y el aviso va en un toast. */
type ConnectTarget = { connector: AgentConnector; form: ConnectFormField[] | null; mode: "connect" | "reconnect"; inPlace?: boolean };

/**
 * Spec 047 (62.3; H11): «Conectar {X}» desde una habilidad o el fallo de una
 * prueba abre aquí mismo el diálogo de conectar, sin salir de la pantalla.
 * `connect` devuelve `false` si el conector no está en el catálogo del agente
 * (o ya lo usa): quien llama decide adónde ir.
 */
export type AgentConnectorsHandle = { connect: (slug: string) => boolean };

/**
 * La sección Conectores de un agente (spec 047, historia 21; T129; requisitos
 * 35.2, 35.3, 35.5 y 35.7): el catálogo que el partner puede usar, con lo que
 * piden las habilidades primero (el orden de la API), un buscador y la
 * categoría. Cada fila dice si el cliente lo tiene conectado y si este agente
 * lo usa.
 *
 * - **Sin conectar**: «Conectar» pide el permiso y autoriza. Si el cliente ya
 *   lo tenía autorizado, solo lo activa (35.4). Si es OAuth, se abre su
 *   autorización y la API lo activa al terminarla. Si pide una clave, se pide
 *   aquí y después se activa.
 * - **Conectado**: el permiso se elige en la fila, con «Sin usar en este
 *   agente» para quitarlo. Quitarlo pide confirmación y dice qué habilidades
 *   se quedan sin él (35.7).
 * - **Roto**: «Reconectar». Cada conexión tiene su página (36.1).
 * - **Herramientas**: lo que deja hacer ese conector, de una en una
 *   (`connector-tools-dialog.tsx`). También para quien solo puede leer.
 *
 * Cada fila tiene una acción principal y el resto en su «⋯» (`rowLayout`): lo que
 * arregla el conector o, con él en marcha, sus herramientas. Quitar va al final del menú.
 *
 * `connectors` en `undefined` se lee al montar (la lectura llama al catálogo
 * del proveedor y no frena el resto de la pantalla); en `null`, no se pudo leer.
 *
 * Spec 057 (historia 3; requisito 2.1): con `agenda`, la primera fila es «Agenda
 * (Reservas)» (`agenda-row.tsx`), que no es un conector: no cuenta en los filtros,
 * se va al filtrar por categoría y se queda si lo que se busca es su nombre. Sin
 * `agenda` (`undefined`), quien monta la sección no sabe de ella y no hay fila.
 */
export function AgentConnectorsPanel({
  ref,
  refId,
  agentId,
  connectors: initial,
  canWrite,
  spec = null,
  onList,
  onConnected,
  agenda,
  onAgenda,
  onAgendaText,
  clientName = null,
  actions: given = NO_ACTIONS,
}: {
  ref?: React.Ref<AgentConnectorsHandle>;
  refId: string;
  agentId: string;
  connectors?: AgentConnector[] | null;
  canWrite: boolean;
  /** El borrador, para decir qué habilidades lo piden antes de quitarlo. */
  spec?: AgentSpec | null;
  /** El catálogo cada vez que cambia: la pantalla sabe qué está conectado (H11). */
  onList?: (list: AgentConnector[]) => void;
  /** Un conector se conectó o se activó: las pruebas que lo usan quedan desactualizadas (62.3). */
  onConnected?: () => void;
  /** Spec 057: la agenda del agente (`null`, no se pudo leer); su fila va primera. */
  agenda?: AgentAgenda | null;
  /** Cada lectura o escritura de la agenda, para que la ficha diga lo mismo. */
  onAgenda?: (agenda: AgentAgenda) => void;
  /** «Ver la propuesta» de la fila de la agenda. */
  onAgendaText?: () => void;
  /** El cliente: «¿Encender Reservas para Flor y Encanto?». */
  clientName?: string | null;
  actions?: AgentConnectorsActions;
}) {
  const t = useT();
  const locale = useLocale();
  const actions = React.useMemo(() => ({ ...SERVER_ACTIONS, ...given }), [given]);
  const ids = React.useMemo(() => ({ ref: refId, agent: agentId }), [refId, agentId]);
  const [list, setList] = React.useState<AgentConnector[] | null | undefined>(initial);
  const [loading, setLoading] = React.useState(initial === undefined);
  const [query, setQuery] = React.useState("");
  // `null`: «Todos»; `CONNECTED_FILTER`: «Conectados»; si no, una categoría.
  const [category, setCategory] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [pending, setPending] = React.useState<Pending[]>([]);
  const [target, setTarget] = React.useState<ConnectTarget | null>(null);
  const [settingsOf, setSettingsOf] = React.useState<AgentConnector | null>(null);
  const [toolsOf, setToolsOf] = React.useState<AgentConnector | null>(null);
  const [removing, setRemoving] = React.useState<AgentConnector | null>(null);
  const [rowError, setRowError] = React.useState<{ slug: string; text: string } | null>(null);
  const root = React.useRef<HTMLDivElement>(null);
  const removedSlug = React.useRef<string | null>(null);
  const alive = React.useRef(true);
  React.useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );
  // La pantalla sabe qué conectores usa este agente (la línea de cada habilidad, H11).
  const onListRef = React.useRef(onList);
  React.useEffect(() => {
    onListRef.current = onList;
  });
  React.useEffect(() => {
    if (list) onListRef.current?.(list);
  }, [list]);

  React.useImperativeHandle(
    ref,
    () => ({
      connect: (slug: string) => {
        const c = list?.find((x) => x.slug === slug);
        if (!c || !canWrite || rowState(c) === "on") return false;
        setRowError(null);
        setTarget({ connector: c, form: null, mode: "connect", inPlace: true });
        return true;
      },
    }),
    [list, canWrite],
  );

  const load = React.useCallback(async () => {
    setLoading(true);
    const res = await actions.load(ids);
    if (!alive.current) return;
    setLoading(false);
    setList(res.ok ? res.data : null);
  }, [actions, ids]);

  // Sin datos del servidor: se leen al montar.
  const asked = React.useRef(initial !== undefined);
  React.useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    void load();
  }, [load]);

  function patch(slug: string, next: Partial<AgentConnector>) {
    setList((prev) => (prev ? prev.map((c) => (c.slug === slug ? { ...c, ...next } : c)) : prev));
  }

  function errorText(res: { status: number; code?: string | null }): string {
    if (res.status === 401 || res.status === 403) return t("common.forbidden");
    if (res.code === "connection_not_authorized" || res.code === "unknown_integration" || res.code === "invalid_settings") return t(`agentConn.error.${res.code}`);
    return t("agentConn.error.unknown");
  }

  /** El menú desde el que se quitó ya no está: el foco se queda en la fila, no se pierde. */
  function rowAfterRemoving(): HTMLElement | null {
    const slug = removedSlug.current;
    removedSlug.current = null;
    if (!slug || !root.current) return null;
    const rows = root.current.querySelectorAll<HTMLElement>("[data-slot='agent-connector']");
    const row = Array.from(rows).find((el) => el.dataset.slug === slug);
    return row?.querySelector<HTMLElement>("button:not(:disabled), a[href]") ?? null;
  }

  async function remove(c: AgentConnector) {
    setBusy(c.slug);
    const res = await actions.remove({ ...ids, slug: c.slug });
    if (!alive.current) return;
    setBusy(null);
    setRemoving(null);
    if (!res.ok) return setRowError({ slug: c.slug, text: errorText(res) });
    patch(c.slug, { activation: null });
    removedSlug.current = c.slug;
    const lost = [...res.data.skills.map(skillName), ...res.data.procedures];
    toast.success(lost.length ? t("agentConn.remove.affected", { name: c.name, list: lost.join(", ") }) : t("agentConn.remove.done", { name: c.name }));
  }

  /** «Reconectar» una conexión rota: la autorización de nuevo. Las activaciones se quedan. */
  async function reconnect(c: AgentConnector) {
    if (!c.connection) return;
    setRowError(null);
    setBusy(c.slug);
    const res = await actions.reconnect({ ref: refId, connection: c.connection.id });
    if (!alive.current) return;
    setBusy(null);
    if (res.ok) return void opened(c, res.data);
    // Una clave: se pide otra vez aquí.
    if (res.code === "authorize_with_form") return setTarget({ connector: c, form: null, mode: "reconnect" });
    setRowError({ slug: c.slug, text: errorText(res) });
  }

  function opened(c: AgentConnector, consent: ConnectConsent, inPlace = false) {
    actions.open(consent.signed_consent_url);
    setPending((prev) => [...prev.filter((p) => p.slug !== c.slug), { slug: c.slug, name: c.name, consent }]);
    // Desde fuera de la pestaña, el aviso con «Ya la terminé» va donde está la persona.
    if (inPlace) {
      toast(t("agentConn.connect.consent", { name: c.name }), {
        duration: Infinity,
        action: { label: t("agentConn.connect.finished"), onClick: () => void finished(c.slug) },
      });
    }
  }

  async function finished(slug: string) {
    setPending((prev) => prev.filter((p) => p.slug !== slug));
    await load();
    onConnected?.();
  }

  /** «Ajustes»: el permiso y los ajustes del catálogo, en una sola escritura (63.3). */
  async function saveSettings(c: AgentConnector, settings: ConnectorSettings, permission: ConnectorPermission | undefined) {
    return actions.activate({ ...ids, slug: c.slug, permission: permission ?? c.activation!.permission, settings });
  }

  if (list === undefined || (loading && list === null)) {
    return (
      // Con la forma de lo que llega (T218): el aviso donde va la introducción, el buscador y la tarjeta de filas.
      <div className="grid min-w-0 gap-4" aria-busy="true" data-slot="agent-connectors-loading">
        <p role="status" className="max-w-prose text-sm text-muted-foreground">
          {t("agentConn.loading")}
        </p>
        <Skeleton className="h-9 w-full sm:max-w-sm" />
        <div className="min-w-0 divide-y divide-border rounded-lg border border-border bg-card">
          {Array.from({ length: 3 }, (_, i) => (
            <div key={i} className="flex min-w-0 items-center gap-3 px-4 py-4 sm:px-5">
              <Skeleton className="size-10 shrink-0" />
              <div className="grid min-w-0 flex-1 gap-2">
                <Skeleton className="h-4 w-32" />
                <Skeleton className="h-4 w-3/4" />
              </div>
              <Skeleton className="h-8 w-24 shrink-0" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  // Spec 057: la fila de la agenda, primera de la tarjeta (no depende del catálogo).
  // Sin ofrecerse no hay fila (§V), ni tarjeta vacía que la contenga.
  const agendaOffered = agenda !== undefined && (agenda === null || agenda.offered);
  const agendaItem = agendaOffered ? (
    <AgendaRow
      refId={refId}
      agentId={agentId}
      canWrite={canWrite}
      agenda={agenda}
      clientName={clientName}
      onAgenda={onAgenda}
      onChanged={onConnected}
      onProposal={onAgendaText}
      actions={actions.agenda}
    />
  ) : null;
  const agendaCard = (
    <div className="min-w-0 rounded-lg border border-border bg-card">
      <ul aria-label={t("agentConn.list")} className="grid min-w-0 divide-y divide-border" data-slot="agent-connector-list">
        {agendaItem}
      </ul>
    </div>
  );

  if (list === null) {
    const failed = (
      <Callout
        tone="danger"
        action={
          <Button size="sm" variant="outline" onClick={() => void load()}>
            {t("agentConn.retry")}
          </Button>
        }
      >
        {t("agentConn.error")}
      </Callout>
    );
    return agendaOffered ? (
      <div className="grid min-w-0 gap-4">
        {agendaCard}
        {failed}
      </div>
    ) : (
      failed
    );
  }

  const ordered = orderConnectors(list);
  const categories = categoriesOf(ordered);
  const counts = filterCounts(ordered);
  const visible = filterConnectors(ordered, { q: query, category });
  // La agenda no es una categoría: sale con «Todos», y al buscar, si es su nombre.
  const typed = query.trim().toLocaleLowerCase();
  const agendaVisible = agendaOffered && category === null && (!typed || t("agenda.row.name").toLocaleLowerCase().includes(typed));
  const filters: { key: string | null; label: string; count: number }[] = [
    { key: null, label: t("agentConn.filter.all"), count: counts.all },
    { key: CONNECTED_FILTER, label: t("agentConn.filter.connected"), count: counts.connected },
    ...categories.map((key) => ({ key, label: categoryLabel(t, key), count: counts.categories[key] ?? 0 })),
  ];

  return (
    <div ref={root} className="grid min-w-0 gap-4" data-slot="agent-connectors">
      <p className="max-w-prose text-sm text-pretty text-muted-foreground">{t("agentConn.intro")}</p>
      {!canWrite ? <p className="text-sm text-muted-foreground">{t("agentConn.readonly")}</p> : null}

      {list.length ? (
        // Como el prototipo (§9): el buscador sin etiqueta a la vista y el filtro segmentado de vidrio.
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
          <div role="search" className="relative w-full min-w-0 sm:max-w-sm">
            <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              type="search"
              className="pl-8"
              aria-label={t("agentConn.searchLabel")}
              placeholder={t("agentConn.searchLabel")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              autoComplete="off"
            />
          </div>
          <SegmentedControl
            type="pressed"
            aria-label={t("agentConn.category")}
            options={filters.map((f) => ({ value: f.key ?? ALL, label: f.label, count: f.count }))}
            value={category ?? ALL}
            onValueChange={(v) => setCategory(v === ALL ? null : v)}
          />
        </div>
      ) : null}

      {pending.map((p) => (
        <Callout
          key={p.slug}
          tone="info"
          action={
            <Button size="sm" variant="outline" onClick={() => void finished(p.slug)}>
              {t("agentConn.connect.finished")}
            </Button>
          }
        >
          <span className="grid gap-1">
            <span>{t("agentConn.connect.consent", { name: p.name })}</span>
            <a href={p.consent.signed_consent_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 underline underline-offset-4">
              {t("agentConn.connect.link", { when: formatDateTime(p.consent.expires_at, locale) })}
              <ExternalLink aria-hidden="true" className="size-3" />
            </a>
          </span>
        </Callout>
      ))}

      {!list.length ? (
        <>
          {agendaOffered ? agendaCard : null}
          <p className="text-sm text-muted-foreground" data-slot="agent-connectors-empty">
            {t("agentConn.empty")}
          </p>
        </>
      ) : !visible.length && !agendaVisible ? (
        <div className="flex min-w-0 flex-wrap items-center gap-3 rounded-lg border border-border bg-card px-4 py-4 text-sm">
          <p role="status" className="min-w-0 text-pretty text-muted-foreground">
            {query.trim() ? t("agentConn.noMatch", { q: query.trim() }) : t("agentConn.noResults")}
          </p>
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setQuery("");
              setCategory(null);
            }}
          >
            {t("agentConn.clear")}
          </Button>
        </div>
      ) : (
        // Una sola tarjeta con filas divididas (prototipo §9; 63.3).
        <div className="min-w-0 rounded-lg border border-border bg-card">
          <ul aria-label={t("agentConn.list")} className="grid min-w-0 divide-y divide-border" data-slot="agent-connector-list">
            {agendaVisible ? agendaItem : null}
            {visible.map((c) => (
              <ConnectorRow
                key={c.slug}
                connector={c}
                refId={refId}
                agentId={agentId}
                canWrite={canWrite}
                busy={busy === c.slug}
                error={rowError?.slug === c.slug ? rowError.text : null}
                onConnect={() => {
                  setRowError(null);
                  setTarget({ connector: c, form: null, mode: "connect" });
                }}
                onReconnect={() => void reconnect(c)}
                onSettings={() => setSettingsOf(c)}
                onTools={() => setToolsOf(c)}
                onRemove={() => setRemoving(c)}
              />
            ))}
          </ul>
        </div>
      )}

      {target ? (
        <ConnectDialog
          key={`${target.connector.slug}:${target.mode}`}
          refId={refId}
          target={target}
          onClose={() => setTarget(null)}
          actions={actions}
          ids={ids}
          onConsent={(consent) => opened(target.connector, consent, target.inPlace)}
          onDone={() => {
            void load();
            onConnected?.();
          }}
        />
      ) : null}

      {toolsOf ? (
        <ConnectorToolsDialog
          key={toolsOf.slug}
          connector={toolsOf}
          canWrite={canWrite}
          load={(lang) => actions.tools({ ...ids, slug: toolsOf.slug, lang })}
          save={(key, enabled) => actions.setTool({ ...ids, key, enabled })}
          onClose={() => setToolsOf(null)}
          onChanged={() => onConnected?.()}
          onOpenSettings={() => {
            setToolsOf(null);
            setSettingsOf(toolsOf);
          }}
        />
      ) : null}

      {settingsOf?.activation ? (
        <SettingsDialog
          open
          onOpenChange={(o) => !o && setSettingsOf(null)}
          slug={settingsOf.slug}
          name={settingsOf.name}
          schema={settingsOf.settings_schema}
          settings={settingsOf.activation.settings}
          permission={settingsOf.activation.permission}
          pageHref={settingsOf.connection ? connectionHref(refId, settingsOf.connection.id, agentId) : null}
          save={(settings, permission) => saveSettings(settingsOf, settings, permission)}
          onSaved={(activation) => {
            const before = settingsOf.activation!.permission;
            patch(settingsOf.slug, { activation });
            toast.success(
              activation.permission !== before
                ? t("agentConn.permission.saved", { name: settingsOf.name, permission: permissionLabel(t, activation.permission) })
                : t("agentConn.settings.saved", { name: settingsOf.name }),
            );
          }}
        />
      ) : null}

      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={removing ? t("agentConn.remove.title", { name: removing.name }) : ""}
        description={removing ? <RemoveBody spec={spec} slug={removing.slug} /> : null}
        confirmLabel={t("agentConn.remove")}
        cancelLabel={t("common.cancel")}
        destructive
        onConfirm={() => (removing ? remove(removing) : undefined)}
        returnFocus={rowAfterRemoving}
      />
    </div>
  );
}

/**
 * Una fila como el prototipo (§9; 63.3): el logo, el nombre con su categoría,
 * la nota —qué hace, si lo pide una habilidad y cómo se autoriza— y su acción:
 * «Conectar» (el principal si lo pide una habilidad), «Conectado» con
 * «Herramientas», «Ajustes» y «Quitar», o «Reconectar» y su página si la conexión
 * no está bien.
 */
function ConnectorRow({
  connector: c,
  refId,
  agentId,
  canWrite,
  busy,
  error,
  onConnect,
  onReconnect,
  onSettings,
  onTools,
  onRemove,
}: {
  connector: AgentConnector;
  refId: string;
  agentId: string;
  canWrite: boolean;
  busy: boolean;
  error: string | null;
  onConnect: () => void;
  onReconnect: () => void;
  onSettings: () => void;
  onTools: () => void;
  onRemove: () => void;
}) {
  const t = useT();
  const state = rowState(c);
  const desc = descriptionKey(c.slug);
  const { primary, menu } = rowLayout(c, canWrite);
  const status = c.connection?.status ?? null;
  const note = [
    desc ? t(desc) : null,
    c.needed ? t("agentConn.note.needed") : null,
    state === "not_connected" ? authKindLabel(t, c.auth_kind) : null,
    state === "off" ? t("agentConn.state.off") : null,
    // Quien no puede abrir «Ajustes» ve el permiso como texto.
    state === "on" && !canWrite && c.activation ? permissionLabel(t, c.activation.permission) : null,
  ].filter(Boolean);
  return (
    <li className="flex min-w-0 flex-wrap items-center gap-3 px-4 py-4 sm:px-5" data-slot="agent-connector" data-slug={c.slug} data-state={state} aria-busy={busy || undefined}>
      <ConnectorLogo refId={refId} slug={c.slug} name={c.name} logo={c.logo} />
      <div className="grid min-w-0 flex-1 basis-56 gap-1">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h3 className="min-w-0 font-medium break-words">{c.name}</h3>
          <StatusBadge tone="muted" dot={false} className="h-5 text-xs">
            {categoryLabel(t, categoryOf(c))}
          </StatusBadge>
          {state === "other" ? (
            <StatusBadge tone={isBroken(status) ? "danger" : "warn"} data-slot="connector-state">
              {t(connectorStatusKey(status))}
            </StatusBadge>
          ) : null}
        </div>
        {note.length ? <p className="text-sm text-pretty text-muted-foreground">{note.join(" · ")}</p> : null}
      </div>
      {/* `max-w-full`: en un móvil, envuelve en vez de salirse. */}
      <div className="flex max-w-full shrink-0 flex-wrap items-center gap-2">
        {state === "on" ? (
          <StatusBadge tone="positive" dot={false} data-slot="connector-state">
            <span className="inline-flex items-center gap-1">
              <CircleCheck aria-hidden="true" className="size-3 text-status-positive-text" />
              {t("agentConn.connected")}
            </span>
          </StatusBadge>
        ) : null}
        {primary === "tools" ? (
          <Button size="sm" variant="outline" disabled={busy} onClick={onTools} aria-label={t("connTools.named", { name: c.name })} aria-haspopup="dialog">
            {t("connTools.open")}
          </Button>
        ) : primary === "connect" ? (
          <Button size="sm" variant={c.needed ? "default" : "outline"} disabled={busy} onClick={onConnect} aria-label={t("agentConn.connect.named", { name: c.name })}>
            {t("agentConn.connect")}
          </Button>
        ) : primary === "reconnect" ? (
          <Button size="sm" disabled={busy} loading={busy} onClick={onReconnect} aria-label={t("agentConn.reconnect.named", { name: c.name })}>
            {t("agentConn.reconnect")}
          </Button>
        ) : primary === "page" && c.connection ? (
          <Link href={connectionHref(refId, c.connection.id, agentId)} aria-label={t("agentConn.page.named", { name: c.name })} className={buttonVariants({ size: "sm", variant: "outline" })}>
            {t("agentConn.page")}
          </Link>
        ) : null}
        {/* Un solo elemento no necesita un menú: su enlace, a la vista. */}
        {menu.length === 1 && menu[0] === "page" && c.connection ? (
          <Link
            href={connectionHref(refId, c.connection.id, agentId)}
            aria-label={t("agentConn.page.named", { name: c.name })}
            className={buttonVariants({ size: "sm", variant: "ghost" })}
          >
            {t("agentConn.page")}
          </Link>
        ) : menu.length ? (
          <DropdownMenu>
            <DropdownMenuTrigger
              aria-label={t("agentConn.more.named", { name: c.name })}
              disabled={busy}
              className="inline-flex size-8 shrink-0 items-center justify-center rounded-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50"
              data-slot="connector-more"
            >
              <MoreHorizontal aria-hidden="true" className="size-4" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              {menu.map((kind) => {
                switch (kind) {
                  case "settings":
                    return (
                      <DropdownMenuItem key={kind} onClick={onSettings}>
                        {t("agentConn.settings")}
                      </DropdownMenuItem>
                    );
                  case "page":
                    return c.connection ? (
                      <DropdownMenuItem key={kind} render={<Link href={connectionHref(refId, c.connection.id, agentId)} />}>
                        {t("agentConn.page")}
                      </DropdownMenuItem>
                    ) : null;
                  case "remove":
                    return (
                      <React.Fragment key={kind}>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem variant="destructive" onClick={onRemove}>
                          {t("agentConn.remove.short")}
                        </DropdownMenuItem>
                      </React.Fragment>
                    );
                  default:
                    return null;
                }
              })}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="basis-full text-sm text-pretty text-destructive">
          {error}
        </p>
      ) : null}
    </li>
  );
}

/** Lo que dice el diálogo de quitar: qué deja de poder hacer este agente (35.7). */
function RemoveBody({ spec, slug }: { spec: AgentSpec | null; slug: string }) {
  const t = useT();
  const skills = skillsUsing(spec, slug).map((s) => skillName(s.key));
  return (
    <span className="grid gap-2">
      <span>{t("agentConn.remove.body")}</span>
      <span>{skills.length ? t("agentConn.remove.skills", { list: skills.join(", ") }) : t("agentConn.remove.none")}</span>
    </span>
  );
}

/**
 * «Conectar» (35.3): el permiso primero; después, lo que pida el servicio. Si
 * ya está autorizado para el cliente, la API lo activa sin más (35.4). Si es
 * OAuth, se abre su ventana y la API lo activa al terminar. Si pide una clave,
 * se pide aquí, se guarda con el alta de siempre y después se activa.
 */
function ConnectDialog({
  refId,
  target,
  onClose,
  actions,
  ids,
  onConsent,
  onDone,
}: {
  refId: string;
  target: ConnectTarget;
  onClose: () => void;
  actions: Required<AgentConnectorsActions>;
  ids: Ids;
  onConsent: (consent: ConnectConsent) => void;
  onDone: () => void;
}) {
  const t = useT();
  const c = target.connector;
  const [permission, setPermission] = React.useState<ConnectorPermission>(c.activation?.permission ?? "read");
  const [form, setForm] = React.useState<ConnectFormField[] | null>(target.form);
  const [needsForm, setNeedsForm] = React.useState(target.mode === "reconnect");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  async function connect(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    const res = await actions.connect({ ...ids, slug: c.slug, permission });
    setBusy(false);
    if (res.ok) {
      if ("signed_consent_url" in res.data) {
        onConsent(res.data);
      } else {
        toast.success(t("agentConn.connect.done", { name: c.name }));
        onDone();
      }
      return onClose();
    }
    if (res.code === "authorize_with_form") {
      const fields = Array.isArray(res.info?.form) ? (res.info.form as ConnectFormField[]) : null;
      setForm(fields);
      setNeedsForm(true);
      return;
    }
    setError(res.status === 401 || res.status === 403 ? t("common.forbidden") : t("agentConn.error.unknown"));
  }

  async function saveKey(values: Record<string, string>) {
    if (!form?.length) return;
    setError(null);
    setBusy(true);
    const saved = await actions.saveKey({ ref: refId, slug: c.slug, ...splitCredentials(form, values) });
    if (!saved.ok) {
      setBusy(false);
      return setError(saved.status === 401 || saved.status === 403 ? t("common.forbidden") : t("agentConn.error.unknown"));
    }
    if (saved.data.last_sync?.status === "error" && saved.data.last_sync.reason === "auth_rejected") {
      setBusy(false);
      return setError(t("agentConn.connect.rejected", { name: c.name }));
    }
    // Conectar activa con el permiso elegido; reconectar deja las activaciones como estaban.
    if (target.mode === "connect") {
      const res = await actions.activate({ ...ids, slug: c.slug, permission, settings: c.activation?.settings ?? {} });
      if (!res.ok) {
        setBusy(false);
        return setError(t("agentConn.error.unknown"));
      }
    }
    setBusy(false);
    toast.success(t("agentConn.connect.done", { name: c.name }));
    onDone();
    onClose();
  }

  const permissionField = <PermissionRadios legend={t("agentConn.connect.permission")} value={permission} onChange={setPermission} disabled={busy} />;

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("agentConn.connect.title", { name: c.name })}</DialogTitle>
          <DialogDescription>
            {!needsForm ? t("agentConn.connect.body") : form?.length ? t("agentConn.connect.form", { name: c.name }) : t("agentConn.connect.noForm", { name: c.name })}
          </DialogDescription>
        </DialogHeader>
        {!needsForm ? (
          <form className="grid min-w-0 gap-4" onSubmit={(e) => void connect(e)} aria-busy={busy}>
            {permissionField}
            {error ? (
              <p role="alert" className="text-sm text-destructive text-pretty">
                {error}
              </p>
            ) : null}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
                {t("common.cancel")}
              </Button>
              <Button type="submit" loading={busy}>
                {t("agentConn.connect.submit")}
              </Button>
            </DialogFooter>
          </form>
        ) : form?.length ? (
          <CredentialsForm
            slug={c.slug}
            fields={form}
            busy={busy}
            error={error}
            submitLabel={t("agentConn.connect.form.submit")}
            onSubmit={(values) => void saveKey(values)}
            onCancel={onClose}
          />
        ) : (
          <div className="grid min-w-0 gap-4">
            <DialogFooter>
              <Button type="button" variant="outline" onClick={onClose}>
                {t("common.close")}
              </Button>
              <Button nativeButton={false} render={<Link href={`/clients/${encodeURIComponent(refId)}/integrations`} />}>
                {t("agentConn.connect.goClient")}
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
