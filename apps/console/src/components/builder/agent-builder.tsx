"use client";

import { ChevronDown } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { Button, Callout, StatusBadge, Tabs, TabsContent, TabsList, TabsTrigger, type ZonedFormat } from "@nexus/ui";

import { SlidingLens } from "@/components/shell/sliding-lens";
import { agentAgendaAction } from "@/app/(console)/clients/[ref]/agents/agenda-actions";
import { builderDraftAction, decideProposalAction, saveAgentSpecAction } from "@/app/(console)/clients/[ref]/agents/builder-actions";
import { agentHeaderAction } from "@/app/(console)/clients/[ref]/agents/life-actions";
import { DraftConflictNotice } from "@/components/agent-draft/conflict-notice";
import { AgentCapForm } from "@/components/money/agent-cap";
import type { MetaSignupConfig } from "@/components/channels/whatsapp-connect";
import { CrumbName } from "@/components/shell/crumb-names";
import { useT } from "@/i18n/client";
import type { DraftChange } from "@/lib/backend/agent-draft-types";
import type { ClientAgent } from "@/lib/backend";
import type { AgentConversationPage, AgentPerformance, Improvements } from "@/lib/backend/agent-improve-types";
import type { AgentKnowledge } from "@/lib/backend/agent-knowledge-types";
import type { AgentHeader } from "@/lib/backend/agent-life-types";
import type { HistoryEntry, PlaygroundSession, PublishPreview, TestSuite } from "@/lib/backend/agent-quality-types";
import type { AgentSpec, BuilderDraft, EditableBlock, Proposal, SpecProblem } from "@/lib/backend/builder-types";
import type { AgentConnector } from "@/lib/backend/agent-connectors-types";
import type { AgentAgenda } from "@/lib/backend/agenda-types";
import type { AgentChannels, ChannelChange, ChannelPage } from "@/lib/backend/channel-config-types";
import type { AgentModel } from "@/lib/backend/models";
import type { Currency, Money } from "@/lib/backend/money-types";
import { agentHref } from "@/components/shell/routes-v2";
import { ShellBackButton } from "@/components/shell/shell-back-button";
import { settleAction } from "@/lib/settle-action";

import { headerNotices } from "./agenda-model";
import { AgendaNotReady } from "./agenda-row";
import { AgentChannelsPanel, type AgentChannelsActions } from "./agent-channels";
import { AgentConnectorsPanel, type AgentConnectorsActions, type AgentConnectorsHandle } from "./agent-connectors";
import { AgentHistory, type HistoryActions } from "./agent-history";
import { AgentImprovementsPanel, type ImprovementsActions } from "./agent-improvements";
import { AgentKnowledgePanel, KNOWLEDGE_ACTIONS, type AgentKnowledgeActions } from "./agent-knowledge";
import { AgentMenu, type AgentLifeActions } from "./agent-menu";
import { AgentModelSelect, type AgentModelActions } from "./agent-model-select";
import { AgentPerformancePanel, type PerformanceActions } from "./agent-performance";
import { AgentPlayground, type PlaygroundActions } from "./agent-playground";
import { inMore, rowOfBlock, rowOfSection, type AgentRow } from "./agent-proto-model";
import { AgentRows, type BusinessSummary, type OpenRow } from "./agent-rows";
import { BlockEditor } from "./block-editor";
import { PendingQuestions, answerQuestion, type AnswerQuestion, type PendingQuestionsView } from "./builder-questions";
import { blockTitleKey } from "./block-view";
import { AGENT_BLOCKS, blockOfPointer, isEditable, queryOfTab, tabOfQuery, tabOfSection, withBlock, type AgentBlockKey, type AgentTab, type Result } from "./builder-model";
import { rowState } from "./connector-model";
import { ChannelConfigPage, type ChannelBalance, type ChannelPageActions } from "./channel-page";
import { CopilotPanel, type CopilotActions, type CopilotHandle } from "./copilot-panel";
import { receptionOf, type Reception } from "./improve-model";
import { visibleText, visibleTone } from "./life-model";
import { useAgentKnowledge } from "./use-agent-knowledge";
import { MissingCapabilities, type MissingState } from "./missing-capabilities";
import { missingCapabilities, notOfferedKeys, specProblemText } from "./missing-model";
import { modelNamesOf } from "./quality-model";
import { ProposalList, type DecideProposal } from "./proposals";
import { PublishBar, type PublishActions } from "./publish-bar";
import { ReceptionBadge, ReceptionSection } from "./reception-section";
import { ReviewPanel, useAgentReview, type ReviewActions } from "./review-panel";
import { TestList, type TestListActions } from "./test-list";
import { TestsBox, useTestRun } from "./tests-box";

/** Lo que la pantalla lee además del borrador (historias 8 y 9); `null` lo que no se pudo leer. */
export type AgentQuality = {
  tests: TestSuite | null;
  preview: PublishPreview | null;
  history: HistoryEntry[] | null;
  sessions: PlaygroundSession[] | null;
};

/** Las acciones de cada parte, para los tests; sin ellas, las de servidor. */
export type AgentQualityActions = {
  playground?: PlaygroundActions;
  tests?: TestListActions;
  review?: ReviewActions;
  publish?: PublishActions;
  history?: HistoryActions;
  life?: AgentLifeActions;
  copilot?: CopilotActions;
  knowledge?: AgentKnowledgeActions;
  channels?: AgentChannelsActions;
  performance?: PerformanceActions;
  improvements?: ImprovementsActions;
  connectors?: AgentConnectorsActions;
  channelPage?: ChannelPageActions;
  /** Spec 065: el modelo del agente, en Avanzado. */
  model?: AgentModelActions;
  wait?: (ms: number) => Promise<void>;
};

/** La sección Conocimiento (historia 22): `data` nulo si no se pudo leer. Sin ella, no se pinta. */
export type AgentKnowledgeView = { data: AgentKnowledge | null; canWrite: boolean };
/** La sección Canales (historias 10 y 11): los números, la página de cada uno para su ⋯ y el enlace del dueño. */
export type AgentChannelsView = {
  data: AgentChannels | null;
  pages: Record<string, ChannelPage | null>;
  canWrite: boolean;
  /** Spec 047 (31.3): «desde su teléfono», solo con la bandera. */
  fromPhone: boolean;
  /** El alta de Meta de este entorno, para «Conectar WhatsApp» desde la pestaña (`agente.md` §10.1). */
  meta?: MetaSignupConfig | null;
};
/**
 * Spec 047 (63.1; H5): la configuración de un canal abierta dentro del agente
 * (`?canal=`): su página, su historial (`null` si no llegó), si se puede
 * cambiar y cómo se pide o se asigna saldo desde sus comprobaciones.
 */
export type AgentChannelConfigView = { page: ChannelPage; history: ChannelChange[] | null; canWrite: boolean; balance: ChannelBalance | null };
/**
 * Spec 047 (historia 31): Rendimiento —las cifras de 30 días, nulas si no se
 * pudieron leer— y las conversaciones con solo metadatos (`undefined` si esta
 * persona no puede leerlas; `null` si no llegaron).
 */
export type AgentPerformanceView = {
  performance: AgentPerformance | null;
  conversations?: AgentConversationPage | null;
  /** Spec 091 (6.2): the business's zone and clock, for the conversations' hours. */
  zone?: ZonedFormat;
};
/** Spec 047 (historias 31 y 32): las sugerencias y las correcciones de comportamiento; `null` si no llegaron. */
export type AgentImprovementsView = { data: Improvements | null };
/**
 * Spec 047 (historia 21): la sección Conectores. `data` en `undefined` se lee al
 * montar (llama al catálogo del proveedor y no frena la pantalla); `null`, no llegó.
 */
export type AgentConnectorsView = { data?: AgentConnector[] | null; canWrite: boolean };
/**
 * Spec 047 (44.1): Agente › Avanzado, con el tope mensual del agente en la
 * moneda de la bolsa de su cliente, y lo gastado este mes. `cap` en `undefined`
 * es que no se sabe el de hoy (la cabecera del agente no llegó).
 */
export type AgentAdvancedView = { cap: Money | null | undefined; spent?: Money | null; currency: Currency; canWrite: boolean };

export type AgentBuilderActions = {
  save: (body: { ref: string; agent: string; revision: number; spec: AgentSpec }) => Promise<Result<BuilderDraft>>;
  reload: (body: { ref: string; agent: string }) => Promise<Result<{ draft: BuilderDraft; proposals: Proposal[] | null }>>;
  decide: DecideProposal;
  /** La cabecera (estado visible, por defecto…), que cambia al guardar. */
  header?: (body: { ref: string; agent: string }) => Promise<Result<AgentHeader>>;
  /** Responder una pregunta que dejó el borrador de «Nuevo agente». */
  answer?: AnswerQuestion;
  /** Spec 057: la agenda del agente, que cambia al guardar y al publicar. */
  agenda?: (body: { ref: string; agent: string }) => Promise<Result<AgentAgenda>>;
};

const SERVER_ACTIONS: AgentBuilderActions = {
  save: (body) => settleAction(saveAgentSpecAction(body)),
  reload: (body) => settleAction(builderDraftAction(body)),
  decide: (body) => settleAction(decideProposalAction(body)),
  header: (body) => settleAction(agentHeaderAction(body)),
  answer: answerQuestion,
  agenda: (body) => settleAction(agentAgendaAction(body)),
};

/** Lo que la API registra al escribir el AgentSpec: compila el prompt del borrador. */
const SPEC_FIELDS = ["system_prompt"] as const;

type Conflict = { current: BuilderDraft; changes: DraftChange[]; block: EditableBlock; value: unknown };

/**
 * La pantalla del agente con la consola nueva (spec 047, historia 7; requisito
 * 17.7): el borrador por bloques —qué hace, cómo habla, instrucciones,
 * procedimientos, qué sabe, qué puede hacer, cuándo pasa a una persona y
 * reglas— cada uno editable en línea, sin pantalla «Revisar» aparte.
 *
 * Guardar un bloque escribe el AgentSpec entero en el único borrador del
 * agente con la revisión que leyó la pantalla (`If-Match`). Si otra persona
 * guardó antes, el aviso de conflicto de siempre enseña los dos cambios y nada
 * se pierde. Si el validador lo rechaza (`spec_invalid`), se dice qué y el
 * bloque sigue abierto con lo escrito. Cada edición deja las pruebas sin
 * ejecutar, y la cabecera lo cuenta. Al lado, las propuestas abiertas.
 *
 * Spec 047, historias 8 y 9 (T089, T094): arriba, la barra de «Guardar» (que
 * prueba, revisa y decide); a la derecha, el probador con hora y agenda de
 * mentira; debajo de los bloques, las pruebas, la revisión y el historial.
 * Cuando el borrador cambia (un bloque, una propuesta, una restauración, una
 * publicación) cada parte se vuelve a leer.
 *
 * Quien solo lee lo ve todo, sin «Editar» ni «Aplicar» (§V).
 *
 * «Configuración» es la pantalla del prototipo aprobado
 * (`specs/047-…/evidence/prototipo/agente.md` §4 y §5): a la izquierda la
 * tabla de cinco filas —cada una con los editores de sus bloques— y, plegado
 * debajo, «Más ajustes» con todo lo que el prototipo no enseña (Recepción, cada
 * prueba, la revisión entera, el historial, Avanzado, el copiloto y las
 * propuestas); a la derecha, pegada al bajar, la tarjeta de pruebas y el chat
 * de prueba; abajo, la barra flotante de vidrio.
 *
 * Enmienda del 2026-10-30 «Solo lo que tenemos» (T228; 65.3, 65.4, 65.8 y
 * 65.9): encima de la tabla, «No tenemos herramienta para: …» con el
 * `missing_capabilities` del borrador (se vuelve a leer con él, y si no se
 * puede, lo dice); una promesa sin herramienta lleva a su bloque. Nada de eso
 * lleva «Conectar {X}», ni en «Qué puede hacer» ni en los arreglos de la
 * revisión. La puerta sin pruebas que le apliquen abre «Añadir una prueba».
 *
 * Spec 057 (4.4, 5.3 y 6.3): con `agenda`, la cabecera dice «La agenda aún no está
 * lista» (y qué falta) si el agente la lleva o la va a llevar, y «Tiene la agenda
 * preparada: publica para que reserve», con la acción que lleva a la propuesta o,
 * sin ella, a publicar. «Agenda (Reservas)» es la primera fila de Conectores, y
 * «Gestionar citas» y «Pedir la propuesta» llevan a ella (`#agenda`). La agenda
 * se vuelve a leer con el borrador.
 */
export function AgentBuilder({
  refId,
  draft: initial,
  proposals: initialProposals,
  canWrite,
  quality,
  header: initialHeader,
  agents = [],
  knowledge,
  channels,
  advanced,
  model,
  performance,
  improvements,
  connectors,
  channelConfig = null,
  channelUnavailable = false,
  initialSection = null,
  clientName = null,
  business = null,
  questions = null,
  agenda: initialAgenda,
  actions = SERVER_ACTIONS,
  qualityActions = {},
}: {
  refId: string;
  draft: BuilderDraft;
  proposals: Proposal[] | null;
  canWrite: boolean;
  quality?: AgentQuality;
  /** La cabecera con la vida del agente (historias 19 y 20); sin ella, la de T081. */
  header?: AgentHeader | null;
  /** Los agentes del cliente: los números de este y a quién pueden ir al archivarlo. */
  agents?: ClientAgent[];
  /** Spec 047 (historia 22): el conocimiento propio del agente, si esta persona puede leerlo. */
  knowledge?: AgentKnowledgeView;
  /** Spec 047 (historias 10 y 11): los números del agente, si esta persona puede leerlos. */
  channels?: AgentChannelsView;
  /** Spec 047 (44.1): «Avanzado», con el tope mensual del agente. */
  advanced?: AgentAdvancedView;
  /**
   * Spec 065 (9.2): el modelo del agente y lo que el partner puede elegir, en
   * Avanzado. `null`: no se pudo leer (lo dice, con «Reintentar»). Sin él, no se pinta.
   */
  model?: AgentModel | null;
  /** Spec 047 (historia 31): la pestaña Rendimiento. Sin ella, no se pinta. */
  performance?: AgentPerformanceView;
  /** Spec 047 (historias 31 y 32): las Mejoras. Sin ellas, no se pintan. */
  improvements?: AgentImprovementsView;
  /** Spec 047 (historia 21): los Conectores del agente. Sin ellos, no se pintan. */
  connectors?: AgentConnectorsView;
  /** Spec 047 (63.1; H5): el canal que se configura dentro de la pestaña Canales (`?canal=`). */
  channelConfig?: AgentChannelConfigView | null;
  /** T218: se pidió un canal (`?canal=`) que no se pudo leer; la pestaña Canales lo dice sobre la lista. */
  channelUnavailable?: boolean;
  /** Spec 047 (49.6): la sección a la que llega un aviso (`?tab=`), ya traducida a su id. */
  initialSection?: string | null;
  /** El cliente del agente: «de Flor y Encanto» bajo el título. */
  clientName?: string | null;
  /** Lo que dice la ficha del negocio para «Qué sabe» (servicios, sedes, horario). */
  business?: BusinessSummary | null;
  /**
   * Las preguntas que dejó el borrador de «Nuevo agente» (`?job=`), encima de la
   * tabla mientras falten (prototipo §3.3). Sin ellas, no se pintan.
   */
  questions?: PendingQuestionsView | null;
  /** Spec 057: la agenda del agente (`null`, no se pudo leer). Sin ella, la pantalla no sabe de la agenda. */
  agenda?: AgentAgenda | null;
  actions?: AgentBuilderActions;
  qualityActions?: AgentQualityActions;
}) {
  const t = useT();
  const [draft, setDraft] = React.useState(initial);
  // Spec 082 (R2.2): «Qué sabe» counts the live sources of the same query the Knowledge list reads.
  const known = useAgentKnowledge(
    { ref: refId, agent: draft.agent_id },
    knowledge?.data ?? null,
    (qualityActions.knowledge ?? KNOWLEDGE_ACTIONS).reload,
    { enabled: knowledge !== undefined },
  );
  const [proposals, setProposals] = React.useState(initialProposals);
  const [proposalsVersion, setProposalsVersion] = React.useState(0);
  // La fila abierta de la tabla y el bloque que se edita dentro (uno a la vez).
  const [openRow, setOpenRow] = React.useState<OpenRow | null>(null);
  // «Más ajustes»: plegado, salvo que un enlace lleve a algo de dentro.
  const [moreOpen, setMoreOpen] = React.useState(() => inMore(initialSection));
  const [saving, setSaving] = React.useState(false);
  const [problems, setProblems] = React.useState<SpecProblem[]>([]);
  const [saveError, setSaveError] = React.useState<string | null>(null);
  const [conflict, setConflict] = React.useState<Conflict | null>(null);
  // Sube cada vez que el borrador cambia: pruebas, revisión, «Guardar» e
  // historial se vuelven a leer.
  const [refreshKey, setRefreshKey] = React.useState(0);
  const bump = () => setRefreshKey((k) => k + 1);
  // Spec 047 (65.3, 65.4): lo que no tenemos sale del borrador; mientras se
  // vuelve a leer, un esqueleto, y si no se puede, se dice.
  const [missingState, setMissingState] = React.useState<MissingState>("ready");
  // «Añadir una prueba» desde la puerta (65.9): abre el formulario de la lista.
  const [addTest, setAddTest] = React.useState(0);
  const router = useRouter();
  const [header, setHeader] = React.useState(initialHeader ?? null);
  // Las preguntas sin responder, para la barra flotante.
  const [pendingQuestions, setPendingQuestions] = React.useState(questions?.questions.length ?? 0);
  // Spec 057: la agenda, la de la página o la última que leyó su fila.
  const [agenda, setAgenda] = React.useState(initialAgenda);
  const [seenAgenda, setSeenAgenda] = React.useState(initialAgenda);
  if (seenAgenda !== initialAgenda) {
    setSeenAgenda(initialAgenda);
    setAgenda(initialAgenda);
  }
  const agendaNotices = headerNotices(agenda);
  // «Editar» una propuesta (3.3): el bloque se abre cuando el borrador ya la lleva.
  const editAfterReload = React.useRef<string | null>(null);
  const writable = canWrite && draft.allowed.includes("edit");
  const spec = draft.spec;
  const missing = React.useMemo(() => missingCapabilities(draft.missing_capabilities), [draft.missing_capabilities]);
  // Nada de lo que la API dice que no ofrecemos lleva «Conectar {X}» (65.3).
  const notOffered = React.useMemo(() => notOfferedKeys(missing), [missing]);
  // Spec 065 (T062): el nombre de los modelos que respondieron en las pruebas.
  const modelNames = React.useMemo(() => modelNamesOf(model), [model]);

  // Spec 047 (63.2; H9): Rendimiento solo existe con una versión guardada.
  const hasPerf = draft.active_number != null && Boolean(performance || improvements);
  // Un agente «Listo · sin canal» abre en Canales; uno que ya atiende, en
  // Rendimiento; uno sin guardar, en «Configuración». Un aviso
  // (`?tab=advanced`…) o un enlace (`#agente-pruebas`) abre la pestaña de su
  // sección y la lleva a la vista. La pestaña elegida vale mientras el ancla
  // no cambie: un enlace nuevo manda.
  const hash = React.useSyncExternalStore(subscribeHash, readHash, () => "");
  const [chosen, setChosen] = React.useState<{ tab: AgentTab; hash: string } | null>(null);
  // AU-8: la pestaña de la dirección (`?tab=`), la que se eligió antes de irse.
  const search = useSearchParams();
  const urlTab = tabOfQuery(search.get("tab"));
  // Un `?tab=` nuevo (un aviso sobre este mismo agente) manda sobre la pestaña pulsada antes.
  const [seenUrlTab, setSeenUrlTab] = React.useState(urlTab);
  if (seenUrlTab !== urlTab) {
    setSeenUrlTab(urlTab);
    setChosen(null);
  }
  // Spec 047 (63.1; H5): un canal abierto (`?canal=`) se configura dentro de
  // la pestaña Canales. Llega uno nuevo: se abre y la pestaña va a Canales.
  // Cambiar de pestaña o «Decidir luego» lo cierra y quita `?canal=`.
  const canalId = channelConfig?.page.id ?? null;
  const [openCanal, setOpenCanal] = React.useState(canalId);
  const [seenCanal, setSeenCanal] = React.useState(canalId);
  if (seenCanal !== canalId) {
    setSeenCanal(canalId);
    setOpenCanal(canalId);
    if (canalId) setChosen({ tab: "channels", hash });
  }
  const showingChannel = openCanal && channelConfig && channelConfig.page.id === openCanal ? channelConfig : null;
  // T218: el canal pedido no se pudo leer. Se abre la lista y se dice, hasta cambiar de pestaña.
  const [canalMissing, setCanalMissing] = React.useState(channelUnavailable && !channelConfig && Boolean(channels));
  // Lo último que guardó la configuración del canal: la lista lo refleja sin volver a leer.
  const [channelUpdate, setChannelUpdate] = React.useState<ChannelPage | null>(null);
  const tab: AgentTab =
    (chosen && chosen.hash === hash ? chosen.tab : null) ??
    (showingChannel || canalMissing ? "channels" : null) ??
    tabOfSection(hash) ??
    urlTab ??
    tabOfSection(initialSection) ??
    (header?.visible_state.code === "ready_no_channel" && channels ? "channels" : hasPerf ? "perf" : "build");
  /** La dirección del agente con su pestaña: sin `?canal=` ni ancla, con lo demás que traiga. */
  function hrefWithTab(next: AgentTab): string {
    const params = new URLSearchParams(search.toString());
    params.delete("canal");
    params.set("tab", queryOfTab(next));
    return `${agentHref(refId, draft.agent_id)}?${params.toString()}`;
  }
  function setTab(next: AgentTab) {
    const href = hrefWithTab(next);
    if (showingChannel || canalMissing) {
      // Quitar `?canal=` cambia lo que lee la página: va por el router.
      setOpenCanal(null);
      setCanalMissing(false);
      router.replace(href, { scroll: false });
    } else {
      // AU-8: reemplaza la entrada, no añade otra: «volver» no recorre pestañas.
      window.history.replaceState(null, "", href);
    }
    setChosen({ tab: next, hash: "" });
  }
  /** Cierra la configuración del canal: vuelve la lista y la dirección pierde `?canal=`. */
  function closeChannel() {
    setOpenCanal(null);
    router.replace(hrefWithTab("channels"), { scroll: false });
  }
  // La sección a la que hay que ir cuando su pestaña ya esté a la vista.
  const scrollTo = React.useRef<string | null>(initialSection);
  const followed = React.useRef("");
  // Pintar otra vez para que el efecto lleve la vista a `id` (aunque nada más cambie).
  const [tick, nudge] = React.useReducer((n: number) => n + 1, 0);
  // Spec 057 (WCAG 2.4.3): lo que lleva a la agenda, a la propuesta o a publicar lleva
  // también el foco, no solo la vista.
  const focusOnArrive = React.useRef<string | null>(null);
  function go(id: string, focus = false) {
    scrollTo.current = id;
    focusOnArrive.current = focus ? id : null;
    nudge();
  }
  React.useEffect(() => {
    if (hash && hash !== followed.current && tabOfSection(hash)) {
      followed.current = hash;
      scrollTo.current = hash;
    }
    const id = scrollTo.current;
    if (!id) return;
    // Lo plegado se abre primero; se baja hasta ello en la pintura siguiente.
    if (inMore(id) && !moreOpen) return setMoreOpen(true);
    const row = rowOfSection(id);
    if (row && openRow?.row !== row) {
      const block = id.startsWith("bloque-") ? id.slice("bloque-".length) : null;
      return setOpenRow({ row, block: block && writable && isEditable(block) ? block : null });
    }
    scrollTo.current = null;
    const el = document.getElementById(id) ?? (row ? document.getElementById(`fila-${row}`) : null);
    // Sus secciones van plegadas: lo enlazado se abre, sea la sección o algo de dentro.
    const folded = el?.querySelector(":scope > details") ?? el?.closest("details");
    if (folded instanceof HTMLDetailsElement) folded.open = true;
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "start" });
    if (el && focusOnArrive.current === id) {
      focusOnArrive.current = null;
      // En la barra de «Guardar», su botón principal (el último que se puede pulsar).
      const buttons = id === "agente-guardar" ? el.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") : null;
      const target = buttons?.length ? buttons[buttons.length - 1]! : el;
      target.focus({ preventScroll: true });
    }
  }, [hash, moreOpen, openRow, writable, tick, tab]);
  const copilot = React.useRef<CopilotHandle>(null);

  /** La vida del agente cambió (pausa, nombre, por defecto…); archivado, la página es otra. */
  function onHeader(next: AgentHeader) {
    setHeader(next);
    bump();
    if (next.lifecycle === "archived") router.refresh();
  }

  /** «¿Por qué dijo esto?»: lo pregunta el copiloto, que vive en «Más ajustes», y la vista va a él. */
  function askWhy(context: { answer?: string; actions?: { tool: string; phrase: string }[]; test_id?: string }, about: string) {
    copilot.current?.ask(t("builder.copilot.why"), context, about);
    setMoreOpen(true);
    go("agente-copiloto");
  }

  /** Abrir una fila (con el editor de uno de sus bloques) o cerrarla. */
  function open(row: AgentRow | null, block: EditableBlock | null = null) {
    setOpenRow(row ? { row, block } : null);
    setProblems([]);
    setSaveError(null);
    setConflict(null);
  }

  async function save(block: EditableBlock, value: unknown, base: BuilderDraft = draft) {
    if (!base.spec) return;
    setSaving(true);
    setProblems([]);
    setSaveError(null);
    const next = withBlock(base.spec, block, value as AgentSpec[EditableBlock]);
    const res = await actions.save({ ref: refId, agent: base.agent_id, revision: base.revision, spec: next });
    setSaving(false);
    if (res.ok) {
      setDraft(res.data);
      setConflict(null);
      // Como el prototipo: guardar cierra la fila.
      setOpenRow(null);
      bump();
      toast.success(t("builder.edit.saved"));
      return;
    }
    if (res.status === 412 && res.code === "revision_conflict" && res.info?.current) {
      setConflict({ current: res.info.current as BuilderDraft, changes: (res.info.changes as DraftChange[] | undefined) ?? [], block, value });
      return;
    }
    if (res.code === "spec_invalid") {
      const list = res.info?.problems;
      setProblems(Array.isArray(list) ? (list as SpecProblem[]) : []);
      if (!Array.isArray(list) || !list.length) setSaveError(t("builder.edit.failed"));
      return;
    }
    setSaveError(res.status === 401 || res.status === 403 ? t("common.forbidden") : t("builder.edit.failed"));
  }

  /**
   * Spec 047 (53.1): la sección Recepción del AgentSpec, con la misma revisión
   * que los bloques. La sección dice sus errores; aquí solo se guarda y se avisa.
   */
  async function saveReception(next: Reception): Promise<Result<BuilderDraft>> {
    if (!draft.spec) return { ok: false, status: 409, message: "no spec" };
    const res = await actions.save({ ref: refId, agent: draft.agent_id, revision: draft.revision, spec: { ...draft.spec, reception: next } });
    if (res.ok) {
      setDraft(res.data);
      bump();
      toast.success(t("builder.edit.saved"));
    }
    return res;
  }

  /** Lo suyo: el bloque que se estaba guardando, encima del borrador de ahora. */
  function keepMine() {
    if (conflict) void save(conflict.block, conflict.value, conflict.current);
  }

  function keepTheirs() {
    if (!conflict) return;
    setDraft(conflict.current);
    open(null);
  }

  async function reload() {
    setMissingState("loading");
    const res = await actions.reload({ ref: refId, agent: draft.agent_id });
    if (!res.ok) {
      setMissingState("failed");
      // «Editar» no se queda pendiente: el bloque se abriría en la recarga siguiente, sin venir a cuento.
      editAfterReload.current = null;
      return;
    }
    setDraft(res.data.draft);
    setProposals(res.data.proposals);
    setProposalsVersion((v) => v + 1);
    setMissingState("ready");
    const block = editAfterReload.current;
    editAfterReload.current = null;
    if (block) openAt(block);
  }

  /** El borrador cambió fuera de los bloques: se lee otra vez, y todo lo demás. */
  async function refreshAll() {
    await reload();
    // Guardar cambia el estado visible («Borrador» → «Listo · sin canal»…).
    if (header && actions.header) {
      const next = await actions.header({ ref: refId, agent: draft.agent_id });
      if (next.ok) setHeader(next.data);
    }
    // Spec 057: publicar pasa la agenda de «preparada» a «activa».
    if (agenda !== undefined && actions.agenda) {
      const next = await actions.agenda({ ref: refId, agent: draft.agent_id });
      if (next.ok) setAgenda(next.data);
    }
    bump();
  }

  /** Abrir un bloque desde un arreglo (su fila, con su editor) y llevar la vista a él. */
  function openAt(key: string | null) {
    const block = (AGENT_BLOCKS as readonly string[]).includes(key ?? "") ? (key as AgentBlockKey) : null;
    const row = block ? rowOfBlock(block) : null;
    if (row) open(row, block && writable && isEditable(block) ? block : null);
    setTab("build");
    go(block ? `bloque-${block}` : "agente-borrador");
  }

  /** La puerta no guarda un agente sin pruebas que le apliquen (65.9): a la lista, con su formulario abierto. */
  function addTestFromGate() {
    setTab("build");
    setMoreOpen(true);
    setAddTest((n) => n + 1);
    go("agente-pruebas");
  }

  // Spec 047 (62.3; H11): «Conectar {X}» —de una habilidad o de un hallazgo—
  // abre aquí mismo el diálogo de conectar de la pestaña Conectores. Si el
  // conector no está en su catálogo, se va a la pestaña.
  const connectorsPanel = React.useRef<AgentConnectorsHandle>(null);
  const [inUse, setInUse] = React.useState<ReadonlySet<string>>(() => new Set());
  const connectTo = connectors
    ? (integration?: string) => {
        if (integration && connectorsPanel.current?.connect(integration)) return;
        setTab("connectors");
        go("agente-conectores");
      }
    : undefined;
  // Spec 057 (6.3, 3.8): «Gestionar citas» y «Pedir la propuesta» llevan a la fila
  // de la agenda, en Conectores. Solo si Reservas se ofrece y la pestaña existe.
  const toAgenda =
    connectors && agenda?.offered
      ? () => {
          setTab("connectors");
          go("agenda", true);
        }
      : undefined;
  /** La propuesta de la agenda, en «Más ajustes». */
  function toProposals() {
    setTab("build");
    setMoreOpen(true);
    go("agente-propuestas", true);
  }
  /** «Revisar y publicar» sin propuesta: la barra de «Guardar», abajo de «Configuración». */
  function toPublish() {
    setTab("build");
    go("agente-guardar", true);
  }

  /** «Conectar un canal»: la pestaña Canales. Sin ella, la barra lleva a la página de canales del cliente. */
  const channelsTab = channels
    ? () => {
        setTab("channels");
        go("agente-canales");
      }
    : undefined;

  // Las pruebas y la revisión de la columna derecha; «Más ajustes» y la barra leen lo mismo.
  const testRun = useTestRun({
    refId,
    agentId: draft.agent_id,
    initial: quality?.tests ?? null,
    canWrite: writable,
    refreshKey,
    onChanged: () => void refreshAll(),
    actions: qualityActions.tests,
    wait: qualityActions.wait,
    enabled: Boolean(quality),
  });
  const review = useAgentReview({
    refId,
    agentId: draft.agent_id,
    refreshKey,
    onApplied: () => void refreshAll(),
    actions: qualityActions.review,
    enabled: Boolean(quality),
  });

  const versions = (quality?.history ?? [])
    .filter((v) => v.status === "active" || (v.status === "archived" && v.published_at))
    .map((v) => v.number);

  /** El editor de un bloque dentro de su fila, con lo que dijo la API al guardar. */
  function editor(key: EditableBlock) {
    if (!spec) return null;
    return (
      <div className="grid min-w-0 gap-3">
        {conflict ? (
          <DraftConflictNotice current={conflict.current} changes={conflict.changes} mine={SPEC_FIELDS} busy={saving} onKeepMine={keepMine} onKeepTheirs={keepTheirs} />
        ) : null}
        {problems.length ? (
          <Callout tone="danger" title={t("builder.edit.problems")}>
            <ul className="grid list-disc gap-1 pl-5" data-slot="spec-problems">
              {problems.map((p, i) => (
                <li key={`${p.pointer}-${i}`} className="break-words">
                  {specProblemText(p, spec, t)}
                </li>
              ))}
            </ul>
          </Callout>
        ) : null}
        {saveError ? (
          <p role="alert" className="text-sm text-destructive">
            {saveError}
          </p>
        ) : null}
        <BlockEditor
          block={key}
          spec={spec}
          busy={saving}
          label={t("builder.edit.label", { block: t(blockTitleKey(key)) })}
          onSave={(value) => void save(key, value)}
          onCancel={() => open(null)}
        />
      </div>
    );
  }

  const blocks = spec ? (
    // Como el prototipo: cinco filas con su lápiz; los 9 bloques del AgentSpec dentro.
    <AgentRows
      refId={refId}
      spec={spec}
      canEdit={writable}
      open={openRow}
      onOpen={(row, block) => open(row, block)}
      onClose={() => open(null)}
      editor={editor}
      knowledge={
        knowledge ? (
          <AgentKnowledgePanel
            refId={refId}
            agentId={draft.agent_id}
            agentName={header?.name ?? draft.agent_name}
            knowledge={knowledge.data}
            canWrite={knowledge.canWrite}
            onChanged={() => void refreshAll()}
            actions={qualityActions.knowledge}
          />
        ) : undefined
      }
      sources={known.live}
      business={business}
      onConnect={connectTo}
      connected={inUse}
      notOffered={notOffered}
    />
  ) : (
    <Callout tone="info">{t("builder.agent.noSpec")}</Callout>
  );

  const openProposals = proposals?.length ?? 0;
  const improvementsPanel = improvements ? (
    <AgentImprovementsPanel
      refId={refId}
      agentId={draft.agent_id}
      improvements={improvements.data}
      onAccepted={() => void refreshAll()}
      actions={qualityActions.improvements}
    />
  ) : null;

  // El owner (2026-10-28): las pestañas del agente no llevan números.
  const tabs: { id: AgentTab; label: string }[] = [
    ...(hasPerf ? [{ id: "perf" as const, label: t("improve.performance.title") }] : []),
    { id: "build", label: t("builder.screen.tab.build") },
    ...(channels ? [{ id: "channels" as const, label: t("builder.screen.channels") }] : []),
    ...(connectors ? [{ id: "connectors" as const, label: t("agentConn.title") }] : []),
  ];
  const shown = tabs.some((x) => x.id === tab) ? tab : "build";
  // Como el prototipo: «Publicado · de Flor y Encanto», justo después del estado.
  const ofClient = clientName ? (
    <>
      <span aria-hidden="true" className="text-muted-foreground">
        ·
      </span>
      <span className="text-base text-muted-foreground">{t("builder.agent.ofClient", { name: clientName })}</span>
    </>
  ) : null;

  return (
    <div className="grid min-w-0 gap-6" data-slot="agent-builder">
      <CrumbName id={draft.agent_id} label={draft.agent_name} />
      {/* Como el prototipo aprobado: el agente es el título de la página, con su
          estado y de qué cliente es, y debajo sus pestañas en vidrio. */}
      <header className="grid min-w-0 gap-2 border-b border-border pb-5">
        <div className="flex min-w-0 items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <ShellBackButton />
            <h1 className="min-w-0 text-2xl font-semibold tracking-tighter text-balance break-words sm:text-display">{header?.name ?? draft.agent_name}</h1>
          </div>
          {header ? (
            <AgentMenu
              refId={refId}
              header={header}
              agents={agents}
              onHeader={onHeader}
              onArchived={onHeader}
              actions={qualityActions.life}
            />
          ) : null}
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
          {header ? (
            <>
              {/* Spec 047 (25.5): el estado visible de la API, el mismo en toda la consola. */}
              <StatusBadge tone={visibleTone(header.visible_state)} data-slot="agent-state">
                {visibleText(t, header.visible_state)}
              </StatusBadge>
              {ofClient}
              {header.is_default ? <span className="text-muted-foreground">{t("builder.agents.principal")}</span> : null}
              <ReceptionBadge published={header.is_reception} drafted={receptionOf(spec).enabled} />
              {draft.exists && draft.number && draft.active_number ? <StatusBadge tone="info">{t("builder.agent.draft", { n: draft.number })}</StatusBadge> : null}
            </>
          ) : (
            <>
              {draft.exists && draft.number ? <StatusBadge tone="info">{t("builder.agent.draft", { n: draft.number })}</StatusBadge> : null}
              {draft.active_number ? (
                <StatusBadge tone="positive">{t("builder.agent.published", { n: draft.active_number })}</StatusBadge>
              ) : (
                <StatusBadge tone="muted">{t("builder.agent.unpublished")}</StatusBadge>
              )}
              {ofClient}
            </>
          )}
          {!draft.exists && draft.active_number ? <span className="text-muted-foreground">{t("builder.agent.noDraft")}</span> : null}
          {/* Spec 073 (3b.3): con la tarjeta de pruebas a la vista, «sin ejecutar» se dice allí, una vez. */}
          <TestsLine tests={draft.tests} stale={!quality} />
        </div>
        {header?.visible_state.code === "paused" ? <Callout tone="warning">{t("builder.life.paused")}</Callout> : null}
        {/* Spec 057 (4.4): lleva o va a llevar la agenda y a Reservas le falta algo. */}
        {agenda && agendaNotices.notReady ? <AgendaNotReady refId={refId} missing={agenda.missing} /> : null}
        {/* Spec 057 (5.3): el borrador la lleva y lo publicado no. */}
        {agenda && agendaNotices.prepared ? (
          <div className="min-w-0" data-slot="agenda-prepared">
            <Callout
              tone="info"
              title={t("agenda.prepared.title")}
              action={
                writable ? (
                  agenda.proposal?.status === "open" ? (
                    <Button size="sm" variant="outline" onClick={toProposals}>
                      {t("agenda.prepared.review")}
                    </Button>
                  ) : (
                    <Button size="sm" variant="outline" onClick={toPublish}>
                      {t("agenda.prepared.publish")}
                    </Button>
                  )
                ) : undefined
              }
            >
              {t("agenda.prepared.body")}
            </Callout>
          </div>
        ) : null}
      </header>

      <Tabs value={shown} onValueChange={(value) => setTab(value as AgentTab)} className="min-w-0 flex-col gap-6">
        <TabsList floating aria-label={t("builder.screen.sections")}>
          {/* Spec 070: la lente viaja a la pestaña activa. */}
          <SlidingLens selector="[data-active]" variant="tabs" />
          {tabs.map((x) => (
            <TabsTrigger key={x.id} value={x.id}>
              {x.label}
            </TabsTrigger>
          ))}
        </TabsList>

        {/* Las pestañas ocultas siguen montadas: el chat de prueba o un editor
            abierto no se pierden al cambiar de pestaña. */}
        {hasPerf ? (
          // Como el prototipo (§6, H9): los 30 días y las sugerencias arriba, en dos columnas; la gráfica y las conversaciones debajo.
          <TabsContent value="perf" keepMounted className="grid min-w-0 gap-4">
            {performance ? (
              <AgentPerformancePanel
                refId={refId}
                agentId={draft.agent_id}
                performance={performance.performance}
                conversations={performance.conversations}
                zone={performance.zone}
                cap={advanced?.cap ?? null}
                suggestions={improvementsPanel}
                actions={qualityActions.performance}
              />
            ) : (
              improvementsPanel
            )}
          </TabsContent>
        ) : null}

        <TabsContent value="build" keepMounted className="grid min-w-0 gap-5">
          {/* Como el prototipo (§4.1): dos columnas desde 1060 px; la derecha, pegada al bajar. */}
          <div className={quality ? "grid min-w-0 items-start gap-5 min-[1060px]:grid-cols-[minmax(0,1fr)_minmax(360px,440px)]" : "grid min-w-0 gap-5"}>
            <div className="grid min-w-0 gap-4">
              {questions && questions.questions.length ? (
                // Como el prototipo (§3.3): lo que le falta al borrador, encima de la tabla.
                <div id="agente-preguntas" className="min-w-0 scroll-mt-24">
                  <PendingQuestions
                    refId={refId}
                    view={questions}
                    canWrite={writable}
                    answer={actions.answer ?? answerQuestion}
                    onAnswered={() => void refreshAll()}
                    onPending={setPendingQuestions}
                  />
                </div>
              ) : null}
              <div id="agente-faltan" className="min-w-0 scroll-mt-24 empty:hidden">
                <MissingCapabilities
                  items={missing}
                  state={missingState}
                  canEdit={writable}
                  onEdit={(pointer) => openAt(blockOfPointer(pointer))}
                  onRetry={reload}
                  onManageAgenda={toAgenda}
                />
              </div>
              <div id="agente-borrador" className="min-w-0 scroll-mt-24">
                {blocks}
              </div>
              <MoreSettings open={moreOpen} onToggle={() => setMoreOpen((v) => !v)} proposals={openProposals}>
                {spec ? (
                  <ScreenSection id="agente-recepcion" title={t("reception.title")}>
                    <ReceptionSection
                      key={draft.revision}
                      agentId={draft.agent_id}
                      reception={receptionOf(spec)}
                      agents={agents}
                      canWrite={writable}
                      onSave={saveReception}
                      onReload={() => void reload()}
                    />
                  </ScreenSection>
                ) : null}
                {quality ? (
                  <>
                    <ScreenSection id="agente-pruebas" title={t("builder.screen.tests")} summary={<TestsLine tests={draft.tests} />}>
                      <TestList
                        refId={refId}
                        agentId={draft.agent_id}
                        suite={quality.tests}
                        canWrite={writable}
                        refreshKey={refreshKey}
                        structured={spec?.mode === "structured"}
                        addRequest={addTest}
                        onFix={() => openAt("instructions")}
                        onWhy={(test) => askWhy({ test_id: test.id }, t("builder.copilot.about.test", { name: test.name }))}
                        onChanged={() => void refreshAll()}
                        modelNames={modelNames}
                        actions={qualityActions.tests}
                        wait={qualityActions.wait}
                      />
                    </ScreenSection>
                    <ScreenSection id="agente-revision" title={t("builder.screen.review")}>
                      <ReviewPanel
                        refId={refId}
                        agentId={draft.agent_id}
                        canWrite={writable}
                        refreshKey={refreshKey}
                        onEdit={(pointer) => openAt(pointer ? blockOfPointer(pointer) : null)}
                        onApplied={() => void refreshAll()}
                        // Un agente de instrucciones libres no tiene propuesta que pedir (2.7).
                        onAgenda={agenda?.structured ? toAgenda : undefined}
                        source={review}
                      />
                    </ScreenSection>
                    <ScreenSection id="agente-historial" title={t("builder.screen.history")}>
                      <AgentHistory
                        refId={refId}
                        agentId={draft.agent_id}
                        history={quality.history}
                        canWrite={writable}
                        refreshKey={refreshKey}
                        onRestored={() => void refreshAll()}
                        actions={qualityActions.history}
                      />
                    </ScreenSection>
                  </>
                ) : null}
                <ScreenSection id="agente-avanzado" title={t("money.advanced.title")}>
                  {advanced ? (
                    <AgentCapForm
                      refId={refId}
                      agentId={draft.agent_id}
                      agentName={header?.name ?? draft.agent_name}
                      cap={advanced.cap}
                      spent={advanced.spent ?? null}
                      currency={advanced.currency}
                      canWrite={advanced.canWrite}
                    />
                  ) : null}
                  {/* Spec 065 (9.1 y 9.2): el modelo del agente, en lugar de la línea «lo
                      gestiona Auphere», y sin «Calidad» ni «Fijar un modelo». Un aviso viejo
                      (`?tab=quality`) llega aquí. */}
                  <div id="agente-calidad" className="min-w-0 scroll-mt-24 border-t border-border pt-4 empty:hidden first:border-t-0 first:pt-0">
                    {model !== undefined ? (
                      <AgentModelSelect
                        refId={refId}
                        agentId={draft.agent_id}
                        agentName={header?.name ?? draft.agent_name}
                        model={model}
                        canWrite={canWrite}
                        actions={qualityActions.model}
                      />
                    ) : null}
                  </div>
                </ScreenSection>
                {quality && spec ? (
                  <div id="agente-copiloto" className="min-w-0 scroll-mt-24 rounded-lg border border-border bg-card p-4 sm:p-6">
                    <CopilotPanel
                      ref={copilot}
                      refId={refId}
                      agentId={draft.agent_id}
                      canWrite={writable}
                      onChanged={() => void refreshAll()}
                      actions={qualityActions.copilot}
                    />
                  </div>
                ) : null}
                {spec ? (
                  <div id="agente-propuestas" tabIndex={-1} className="min-w-0 scroll-mt-24 rounded-lg border border-border bg-card p-4 outline-none sm:p-6">
                    <ProposalList
                      key={proposalsVersion}
                      refId={refId}
                      agentId={draft.agent_id}
                      proposals={proposals}
                      canWrite={writable}
                      decide={actions.decide}
                      onApplied={() => void refreshAll()}
                      onRetry={() => void reload()}
                      onEdit={
                        writable
                          ? (block) => {
                              editAfterReload.current = block;
                            }
                          : undefined
                      }
                    />
                  </div>
                ) : null}
              </MoreSettings>
            </div>
            {quality ? (
              // Como el prototipo (§5), con el orden que pidió el owner (2026-10-28): el
              // chat de prueba arriba y, justo debajo, las pruebas con «Ejecutar todas».
              // Spec 073 (3b.2): se mueve con la página. Antes iba pegada con su propio
              // scroll, y la rueda movía una columna u otra según dónde estuviera el puntero.
              <aside
                aria-label={t("agentProto.aside")}
                className="grid min-w-0 content-start gap-3"
              >
                <AgentPlayground
                  refId={refId}
                  agentId={draft.agent_id}
                  sessions={quality.sessions}
                  versions={versions}
                  hasDraft={draft.exists}
                  canWrite={writable}
                  onWhy={
                    spec
                      ? (turn) =>
                          askWhy(
                            { answer: turn.bubbles.join("\n"), actions: turn.actions },
                            t("builder.copilot.about.answer", { answer: excerpt(turn.bubbles.join(" ")) }),
                          )
                      : undefined
                  }
                  actions={qualityActions.playground}
                />
                {testRun.confirm}
                <TestsBox
                  refId={refId}
                  agentId={draft.agent_id}
                  tests={testRun}
                  review={review}
                  canWrite={writable}
                  onFix={() => openAt("instructions")}
                  onWhy={spec ? (test) => askWhy({ test_id: test.id }, t("builder.copilot.about.test", { name: test.name })) : undefined}
                  onEdit={(pointer) => openAt(pointer ? blockOfPointer(pointer) : null)}
                  onConnect={connectTo}
                  notOffered={notOffered}
                  modelNames={modelNames}
                  onAll={() => {
                    setMoreOpen(true);
                    go("agente-pruebas");
                  }}
                />
              </aside>
            ) : null}
          </div>
          {quality ? (
            // La barra flotante de vidrio (§4.5): el estado a la izquierda, los botones píldora a la derecha.
            <div
              id="agente-guardar"
              data-slot="agent-actionbar"
              className="glass sticky bottom-4 z-(--z-sticky) min-w-0 rounded-xl p-3 ring-1 ring-foreground/10 min-[560px]:rounded-full min-[560px]:py-2 min-[560px]:pr-2 min-[560px]:pl-4"
            >
              <PublishBar
                refId={refId}
                agentId={draft.agent_id}
                preview={quality.preview}
                hadActive={draft.active_number !== null}
                canWrite={writable}
                refreshKey={refreshKey}
                tests={{ summary: testRun.suite?.summary ?? null, running: testRun.running !== null, canRun: testRun.canRun, run: () => void testRun.ask("all") }}
                pendingQuestions={pendingQuestions}
                onConnect={channelsTab}
                onAddTest={writable ? addTestFromGate : undefined}
                onEdit={writable ? (pointer) => openAt(blockOfPointer(pointer)) : undefined}
                onPublished={() => void refreshAll()}
                actions={qualityActions.publish}
                wait={qualityActions.wait}
              />
            </div>
          ) : null}
        </TabsContent>

        {channels ? (
          <TabsContent value="channels" keepMounted className="grid min-w-0 gap-6">
            {/* Como el prototipo (`agente.md` §7 y §8): sin marco ni título propio. Con
                un canal abierto (`?canal=`), su configuración; la lista sigue montada debajo, oculta. */}
            <div id="agente-canales" className="grid min-w-0 scroll-mt-24 gap-6">
              {canalMissing ? <Callout tone="warning">{t("builder.channel.page.unavailable")}</Callout> : null}
              {showingChannel ? (
                <ChannelConfigPage
                  key={showingChannel.page.id}
                  refId={refId}
                  agentId={draft.agent_id}
                  page={showingChannel.page}
                  history={showingChannel.history}
                  canWrite={showingChannel.canWrite}
                  balance={showingChannel.balance}
                  onClose={() => {
                    closeChannel();
                    setChosen({ tab: "channels", hash });
                  }}
                  onChanged={setChannelUpdate}
                  actions={qualityActions.channelPage}
                  meta={channels?.meta ?? null}
                />
              ) : null}
              <div hidden={Boolean(showingChannel)} className="min-w-0">
                <AgentChannelsPanel
                  refId={refId}
                  agentId={draft.agent_id}
                  channels={channels.data}
                  pages={channels.pages}
                  canWrite={channels.canWrite}
                  fromPhone={channels.fromPhone}
                  clientName={clientName}
                  meta={channels.meta ?? null}
                  updated={channelUpdate}
                  actions={qualityActions.channels}
                />
              </div>
            </div>
          </TabsContent>
        ) : null}

        {connectors ? (
          <TabsContent value="connectors" keepMounted className="grid min-w-0 gap-6">
            {/* Como el prototipo (§9, H10): sin marco propio; la tarjeta de filas es la sección. */}
            <section id="agente-conectores" aria-labelledby="agente-conectores-title" className="grid min-w-0 scroll-mt-24 gap-3">
              <h2 id="agente-conectores-title" className="sr-only">
                {t("agentConn.title")}
              </h2>
              <AgentConnectorsPanel
                ref={connectorsPanel}
                refId={refId}
                agentId={draft.agent_id}
                connectors={connectors.data}
                canWrite={connectors.canWrite}
                spec={spec}
                onList={(list) => setInUse(new Set(list.filter((c) => rowState(c) === "on").map((c) => c.slug)))}
                onConnected={() => void refreshAll()}
                agenda={agenda}
                onAgenda={setAgenda}
                onAgendaText={toProposals}
                clientName={clientName}
                actions={qualityActions.connectors}
              />
            </section>
          </TabsContent>
        ) : null}
      </Tabs>
    </div>
  );
}

/** El ancla de la URL (`#agente-pruebas` → `agente-pruebas`), como almacén externo. */
function subscribeHash(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

function readHash(): string {
  return decodeURIComponent(window.location.hash.slice(1));
}

/** Las primeras palabras de una respuesta, para decir de cuál se pregunta. */
function excerpt(text: string, max = 80): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

/** Una parte de la pantalla del agente con su título (h3) y su ancla. */
/**
 * Una sección de «Más ajustes», plegada: abiertas todas a la vez son una página entera de
 * pruebas, revisión e historial (requisito 66.6). Un enlace a algo de dentro la abre.
 */
function ScreenSection({ id, title, summary, children }: { id: string; title: string; summary?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="min-w-0 scroll-mt-24 rounded-lg border border-border bg-card">
      <details className="group min-w-0">
        <summary className="flex min-h-11 min-w-0 cursor-pointer list-none items-center justify-between gap-3 rounded-lg px-4 py-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="grid min-w-0 gap-1">
            <h2 id={`${id}-title`} className="text-base font-semibold">
              {title}
            </h2>
            {summary ? <span className="min-w-0 text-xs text-pretty text-muted-foreground">{summary}</span> : null}
          </span>
          <ChevronDown aria-hidden="true" className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180 motion-reduce:transition-none" />
        </summary>
        <div className="grid min-w-0 gap-4 px-4 pb-4 sm:px-6 sm:pb-6">{children}</div>
      </details>
    </section>
  );
}

/**
 * «Más ajustes» (§12): lo que el prototipo no enseña, plegado bajo la tabla.
 * Cerrado de entrada; un enlace a algo de dentro (`?tab=`, `#agente-…`) lo abre.
 * Lo de dentro sigue montado cerrado: nada de lo que se estaba haciendo se pierde.
 */
function MoreSettings({ open, onToggle, proposals, children }: { open: boolean; onToggle: () => void; proposals: number; children: React.ReactNode }) {
  const t = useT();
  const id = React.useId();
  return (
    <div className="grid min-w-0 gap-4" data-slot="more-settings">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={onToggle}
        className="flex w-full min-w-0 cursor-pointer items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3 text-left transition-colors hover:bg-muted/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring sm:px-5"
      >
        <span className="grid min-w-0 gap-1">
          <span className="inline-flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium">
            {t("agentProto.more")}
            {proposals ? (
              <StatusBadge tone="info">{proposals === 1 ? t("agentProto.more.proposals.one") : t("agentProto.more.proposals.other", { n: proposals })}</StatusBadge>
            ) : null}
          </span>
          <span className="text-xs text-pretty text-muted-foreground">{t("agentProto.more.hint")}</span>
        </span>
        <ChevronDown aria-hidden="true" className={`size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none ${open ? "rotate-180" : ""}`} />
      </button>
      <div id={id} hidden={!open} className="grid min-w-0 gap-4">
        {children}
      </div>
    </div>
  );
}

/** «8 pruebas · 3 sin ejecutar»: editar un bloque deja las pruebas sin ejecutar (17.7). */
function TestsLine({ tests, stale = true }: { tests: BuilderDraft["tests"]; stale?: boolean }) {
  const t = useT();
  if (!tests || tests.total === 0) return <span className="text-muted-foreground">{t("builder.tests.none")}</span>;
  return (
    <span className="inline-flex min-w-0 flex-wrap items-center gap-2" data-slot="builder-tests">
      <span>{t("builder.tests.total", { n: tests.total })}</span>
      {stale && tests.stale > 0 ? <StatusBadge tone="warn">{t("builder.tests.stale", { n: tests.stale })}</StatusBadge> : null}
    </span>
  );
}
