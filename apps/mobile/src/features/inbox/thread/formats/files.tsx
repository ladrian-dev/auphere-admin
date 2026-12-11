import { useEventListener } from "expo";
import { Image } from "expo-image";
import { useVideoPlayer, VideoView, type VideoSource } from "expo-video";
import { useCallback, useEffect, useRef, useState } from "react";
import { Platform, Pressable, StyleSheet, View } from "react-native";

import type { ThreadItem } from "@/api/endpoints";
import type { Locale, T } from "@/i18n/t";
import { useSystemAppearance } from "@/theme/system-appearance";
import { MIN_TARGET, useTheme } from "@/theme/theme";
import type { Palette } from "@/theme/tokens.gen";
import { Icon, icons, type IconName } from "@/ui/icon";
import { Text } from "@/ui/text";

import { mediaHeaders, mediaUrl } from "../media";
import { FileButton, FileNotice, LoadingCover, useBubbleAction, useInset } from "./frame";
import { docType, duration, fileKind, fileSize, knownKind, playable, type FileKind } from "./read";

/**
 * Spec 103 (1.1, 6.1, 6.3, 8.1): the files of a message, each with its five
 * states — loading (its final size, busy), empty (no copy was kept), error
 * (with «Reintentar»), partial (this phone does not play it: open it
 * elsewhere) and ideal. The bytes always come from the Bandeja's own route
 * with the phone's credential (`media.ts`), never from a storage link or the
 * provider's CDN. Playing keeps the bytes in memory; «Abrir» saves the file
 * (never the token) in the app's cache to hand it to the share sheet (031).
 *
 * Audio and video play inside the app with `expo-video` (D5): the source
 * carries the credential as headers and the route answers ranges, so the
 * player can start before the whole file arrives and can skip. A player is
 * only made when someone presses play — never one per row of the thread.
 */

type Media = NonNullable<ThreadItem["media"]>;
export type FileProps = {
  id: string;
  media: Media;
  /** The ink of the bubble it sits in. */
  tone: keyof Palette;
  t: T;
  locale: Locale;
  onOpen: (messageId: string, mime: string | null) => void;
  /**
   * A story's picture that could not be kept: the API sends it as `kind="document"` (what 1.3.1 shows without
   * «undefined»), but it is not a document — it is named «Archivo», as in the console.
   */
  storyCopy?: boolean;
};

const OS: "ios" | "android" = Platform.OS === "android" ? "android" : "ios";

/** Whether this phone plays that audio or video inside the app; if not, it is the partial state (6.1). */
export function playsHere(kind: "audio" | "video", mime: string | null | undefined): boolean {
  return playable(kind, mime, OS);
}

/**
 * The unplayed part of a voice note's bar: the bubble's ink at 30 %, so the
 * played part (the ink) reads at 3:1 or more on every bubble, light and dark
 * (1.4.11, T037) — the `border` it had read at 1.56:1 on the own green bubble.
 */
export const TRACK_INK = 0.3;

const ICON: Record<FileKind, IconName> = { image: icons.image, sticker: icons.sticker, audio: icons.audio, video: icons.video, document: icons.document };

/**
 * The name of each kind, with literal keys (7.1): never `inbox.media.${kind}`, which said «undefined» for a sticker.
 * A kind this version does not know is «Archivo».
 */
export function kindName(kind: FileKind | null, t: T): string {
  switch (kind) {
    case "image":
      return t("inbox.media.image");
    case "sticker":
      return t("inbox.format.sticker");
    case "audio":
      return t("inbox.media.audio");
    case "video":
      return t("inbox.media.video");
    case "document":
      return t("inbox.media.document");
    default:
      return t("inbox.row.media");
  }
}

/** The type the system's viewer is told: the file's own. An API before the 103 sends none: a «.pdf» name is still a PDF. */
export function openMime(media: Pick<Media, "mime" | "filename">): string | null {
  if (media.mime) return media.mime;
  return /\.pdf$/i.test(media.filename ?? "") ? "application/pdf" : null;
}

export function FileBody(props: FileProps) {
  // 6.1: a file of a kind this version does not know, whose copy was not kept (a story's picture that failed
  // to download), is that notice — never an empty space and never a player. Kept, it opens like a document.
  if (props.media.stored === false && (props.storyCopy || !knownKind(props.media.kind))) return <Missing kind={null} tone={props.tone} t={props.t} />;
  switch (fileKind(props.media.kind)) {
    case "image":
      return <ImageFile {...props} />;
    case "sticker":
      return <StickerFile {...props} />;
    case "audio":
      return <AudioFile {...props} />;
    case "video":
      return <VideoFile {...props} />;
    default:
      return <DocumentFile {...props} />;
  }
}

// ── the states that stand for a file ──────────────────────────────────

/** Empty: the download failed or it was too big. Nothing is asked for. */
function Missing({ kind, tone, t }: { kind: FileKind | null; tone: keyof Palette; t: T }) {
  return <FileNotice name={kindName(kind, t)} icon={kind ? ICON[kind] : icons.document} message={t("inbox.file.missing")} tone={tone} />;
}

/** Error: it did not load. «Reintentar», and the file itself to open elsewhere. */
function Failed({ kind, name, tone, t, onRetry, onOpen }: { kind: FileKind; name: string; tone: keyof Palette; t: T; onRetry: () => void; onOpen: () => void }) {
  // In the order they are drawn. VoiceOver only reaches what is an action of the bubble (7.2, T037).
  useBubbleAction("retry", { name: "retry", label: t("inbox.thread.retry"), run: onRetry });
  useBubbleAction("notice-open", { name: "open", label: t("inbox.media.open", { name }), run: onOpen });
  return (
    <FileNotice name={kindName(kind, t)} icon={ICON[kind]} message={t("inbox.file.error")} tone={tone}>
      <FileButton label={t("inbox.thread.retry")} icon={icons.retry} onPress={onRetry} tone={tone} />
      <FileButton label={t("inbox.media.open", { name })} onPress={onOpen} tone={tone} />
    </FileNotice>
  );
}

/** Partial: the file is there but this phone does not play that format (an AVI, an Ogg voice note on iOS). */
function Unplayable({ kind, name, tone, t, onOpen }: { kind: FileKind; name: string; tone: keyof Palette; t: T; onOpen: () => void }) {
  // Its only way out, so it must be the bubble's action too (7.2, T037); the bubble says the notice (`bodyWords`).
  useBubbleAction("notice-open", { name: "open", label: t("inbox.media.open", { name }), run: onOpen });
  return (
    <FileNotice name={kindName(kind, t)} icon={ICON[kind]} message={t("inbox.file.unplayable")} tone={tone}>
      <FileButton label={t("inbox.media.open", { name })} onPress={onOpen} tone={tone} />
    </FileNotice>
  );
}

/**
 * The credential for the route, read again on every attempt so an expired token recovers on «Reintentar».
 * Without one (the phone closed, or offline while renewing: `refresh()` throws) it is the error state, never an
 * endless skeleton; and an attempt only ever uses its own, never the one that just failed (T037).
 */
function useHeaders(attempt: number): { headers: Record<string, string> | null; failed: boolean } {
  const [got, setGot] = useState<{ attempt: number; headers: Record<string, string> | null } | null>(null);
  useEffect(() => {
    let alive = true;
    void mediaHeaders()
      .catch(() => null)
      .then((headers) => {
        if (alive) setGot({ attempt, headers });
      });
    return () => {
      alive = false;
    };
  }, [attempt]);
  if (!got || got.attempt !== attempt) return { headers: null, failed: false };
  return { headers: got.headers, failed: got.headers === null };
}

// ── image and sticker ─────────────────────────────────────────────────

function ImageFile({ id, media, tone, t, onOpen }: FileProps) {
  const { colors, radius } = useTheme();
  const [attempt, setAttempt] = useState(0);
  const [phase, setPhase] = useState<"loading" | "ready" | "error">("loading");
  const { headers, failed: noCredential } = useHeaders(attempt);
  const name = media.filename ?? kindName("image", t);
  const open = () => onOpen(id, openMime(media));
  const retry = () => {
    setPhase("loading");
    setAttempt((a) => a + 1);
  };
  const missing = media.stored === false;
  const failed = phase === "error" || noCredential;
  // In the error state «Abrir» is the notice's own action (`Failed`): never twice.
  useBubbleAction("open", missing || failed ? null : { name: "open", label: t("inbox.media.open", { name }), run: open });
  if (missing) return <Missing kind="image" tone={tone} t={t} />;
  // Spec 069 (R3.1): an image that does not load never stays a grey box — it says so, and still opens.
  if (failed) return <Failed kind="image" name={name} tone={tone} t={t} onRetry={retry} onOpen={open} />;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={t("inbox.media.open", { name })}
      onPress={open}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={[styles.square, { borderRadius: radius.md, backgroundColor: colors.muted }]}
    >
      {({ pressed }) => (
        <>
          {headers ? (
            <Image
              key={attempt}
              source={{ uri: mediaUrl(id), headers }}
              onLoad={() => setPhase("ready")}
              onError={() => setPhase("error")}
              style={StyleSheet.absoluteFill}
              contentFit="cover"
              transition={120}
              // A customer's picture lives in memory only, never on disk (031).
              cachePolicy="memory"
              accessible={false}
            />
          ) : null}
          {phase === "loading" ? <LoadingCover label={t("app.inbox.media.loading", { name: kindName("image", t) })} /> : null}
          {/* The press is a scrim over the attachment, never a drop in opacity (spec 042, R7.2). */}
          {pressed ? <View pointerEvents="none" style={[StyleSheet.absoluteFill, { backgroundColor: colors.scrim }]} /> : null}
        </>
      )}
    </Pressable>
  );
}

/** Seen, with its name, on the bubble. With «Reducir movimiento» an animated one stands still (7.3). */
function StickerFile({ id, media, tone, t, onOpen }: FileProps) {
  const [attempt, setAttempt] = useState(0);
  const [phase, setPhase] = useState<"loading" | "ready" | "error">("loading");
  const { headers, failed: noCredential } = useHeaders(attempt);
  const still = useSystemAppearance().reduceMotion;
  const name = kindName("sticker", t);
  if (media.stored === false) return <Missing kind="sticker" tone={tone} t={t} />;
  if (phase === "error" || noCredential) {
    const retry = () => {
      setPhase("loading");
      setAttempt((a) => a + 1);
    };
    return <Failed kind="sticker" name={media.filename ?? name} tone={tone} t={t} onRetry={retry} onOpen={() => onOpen(id, openMime(media))} />;
  }
  return (
    <View style={styles.sticker}>
      {headers ? (
        <Image
          key={attempt}
          source={{ uri: mediaUrl(id), headers }}
          onLoad={() => setPhase("ready")}
          onError={() => setPhase("error")}
          style={StyleSheet.absoluteFill}
          contentFit="contain"
          autoplay={!still}
          cachePolicy="memory"
          accessible={false}
        />
      ) : null}
      {phase === "loading" ? <LoadingCover label={t("app.inbox.media.loading", { name })} /> : null}
    </View>
  );
}

// ── audio and video ───────────────────────────────────────────────────

type Source = Extract<VideoSource, { uri?: string }>;

/** Pressing play reads the credential and only then makes the player; «Reintentar» does it again from scratch. */
function useSourceOnDemand(id: string) {
  const [source, setSource] = useState<Source | null>(null);
  const [failed, setFailed] = useState(false);
  const start = useCallback(async () => {
    setFailed(false);
    setSource(null);
    const headers = await mediaHeaders().catch(() => null);
    if (!headers) return setFailed(true);
    setSource({ uri: mediaUrl(id), headers, contentType: "progressive" });
  }, [id]);
  return { source, failed, start, fail: () => setFailed(true) };
}

function AudioFile({ id, media, tone, t, onOpen }: FileProps) {
  const { colors, radius } = useTheme();
  const inset = useInset();
  const name = media.filename ?? kindName("audio", t);
  const open = () => onOpen(id, openMime(media));
  const { source, failed, start, fail } = useSourceOnDemand(id);
  const missing = media.stored === false;
  const canPlay = playable("audio", media.mime, OS);
  useBubbleAction("start", !missing && canPlay && !source && !failed ? { name: "play", label: t("app.inbox.media.play", { name }), run: () => void start() } : null);
  const transcript = media.transcript ? (
    <Text variant="footnote" tone={tone === "primaryForeground" ? tone : "mutedForeground"}>
      {t("inbox.media.transcript", { text: media.transcript })}
    </Text>
  ) : null;
  let body;
  if (missing) body = <Missing kind="audio" tone={tone} t={t} />;
  else if (!canPlay) body = <Unplayable kind="audio" name={name} tone={tone} t={t} onOpen={open} />;
  else if (failed) body = <Failed kind="audio" name={name} tone={tone} t={t} onRetry={() => void start()} onOpen={open} />;
  else if (source) body = <AudioPlayer source={source} name={name} tone={tone} t={t} onError={fail} />;
  else
    body = (
      <View style={[styles.audio, { backgroundColor: colors[inset], borderRadius: radius.full }]}>
        <PlayButton label={t("app.inbox.media.play", { name })} icon={icons.play} tone={tone} onPress={() => void start()} />
        <Icon name={icons.audio} size={16} tone={tone} />
        <Text variant="subhead" tone={tone} numberOfLines={1} style={styles.shrink}>
          {kindName("audio", t)}
        </Text>
      </View>
    );
  return (
    <View style={styles.column}>
      {body}
      {transcript}
    </View>
  );
}

/** A voice note: no view, only the player — play and pause, how long it lasts, and how far it went. */
function AudioPlayer({ source, name, tone, t, onError }: { source: Source; name: string; tone: keyof Palette; t: T; onError: () => void }) {
  const { colors, radius } = useTheme();
  const inset = useInset();
  const player = useVideoPlayer(source, (p) => {
    p.timeUpdateEventInterval = 0.5;
    p.play();
  });
  const [status, setStatus] = useState(player.status);
  const [playing, setPlaying] = useState(player.playing);
  const [length, setLength] = useState<number | null>(null);
  const [at, setAt] = useState(0);
  const ended = useRef(false);
  useEventListener(player, "statusChange", (e) => {
    setStatus(e.status);
    if (e.status === "readyToPlay" && player.duration > 0) setLength(player.duration);
    if (e.status === "error") onError();
  });
  useEventListener(player, "playingChange", (e) => setPlaying(e.isPlaying));
  useEventListener(player, "sourceLoad", (e) => setLength(e.duration > 0 ? e.duration : null));
  useEventListener(player, "timeUpdate", (e) => setAt(e.currentTime));
  useEventListener(player, "playToEnd", () => {
    ended.current = true;
    setAt(0);
  });
  const toggle = () => {
    if (playing) return player.pause();
    if (!ended.current) return player.play();
    // At the end, play starts it again from the beginning.
    ended.current = false;
    player.replay();
  };
  const label = playing ? t("app.inbox.media.pause", { name }) : t("app.inbox.media.play", { name });
  useBubbleAction("player", { name: playing ? "pause" : "play", label, run: toggle });
  const shown = duration(length);
  const progress = length ? Math.min(1, Math.max(0, at / length)) : 0;
  return (
    <View style={[styles.audio, { backgroundColor: colors[inset], borderRadius: radius.full }]}>
      <PlayButton label={label} icon={playing ? icons.pause : icons.play} tone={tone} onPress={toggle} />
      <View style={[styles.track, { borderRadius: radius.full }]}>
        <View testID="audio-track" style={[StyleSheet.absoluteFill, { backgroundColor: colors[tone], opacity: TRACK_INK }]} />
        <View style={[styles.trackFill, { width: `${progress * 100}%`, backgroundColor: colors[tone], borderRadius: radius.full }]} />
        {status === "loading" ? <LoadingCover label={t("app.inbox.media.loading", { name: kindName("audio", t) })} /> : null}
      </View>
      <Text variant="caption" tone={tone} style={styles.time}>
        {shown ?? kindName("audio", t)}
      </Text>
    </View>
  );
}

/**
 * Play and pause: a 36 pt circle in a 44 pt target (48 dp on Android) both ways (T037) — the target itself,
 * not a slop that only grows it up and down. On iOS the circle sits where it did.
 */
function PlayButton({ label, icon, tone, onPress }: { label: string; icon: IconName; tone: keyof Palette; onPress: () => void }) {
  const { colors, radius } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      android_ripple={{ color: colors.ripple, foreground: true, borderless: true, radius: PLAY / 2 }}
      style={styles.playTarget}
    >
      {({ pressed }) => (
        <View style={[styles.play, { borderRadius: radius.full, backgroundColor: pressed ? colors.scrim : colors.borderSoft }]}>
          <Icon name={icon} size={18} tone={tone} />
        </View>
      )}
    </Pressable>
  );
}

/** Plays inside the Bandeja, in a square box (phones record upright and sideways) that keeps its size while it loads. */
function VideoFile({ id, media, tone, t, onOpen }: FileProps) {
  const { colors, radius } = useTheme();
  const name = media.filename ?? kindName("video", t);
  const open = () => onOpen(id, openMime(media));
  const { source, failed, start, fail } = useSourceOnDemand(id);
  const missing = media.stored === false;
  const canPlay = playable("video", media.mime, OS);
  useBubbleAction("start", !missing && canPlay && !source && !failed ? { name: "play", label: t("app.inbox.media.play", { name }), run: () => void start() } : null);
  if (missing) return <Missing kind="video" tone={tone} t={t} />;
  if (!canPlay) return <Unplayable kind="video" name={name} tone={tone} t={t} onOpen={open} />;
  if (failed) return <Failed kind="video" name={name} tone={tone} t={t} onRetry={() => void start()} onOpen={open} />;
  if (source) return <VideoBox source={source} name={name} t={t} onError={fail} />;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={t("app.inbox.media.play", { name })}
      onPress={() => void start()}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={[styles.square, styles.center, { borderRadius: radius.md, backgroundColor: colors.muted }]}
      testID="video-poster"
    >
      {({ pressed }) => (
        <>
          <View style={[styles.bigPlay, { backgroundColor: colors.card, borderRadius: radius.full }]}>
            <Icon name={icons.play} size={24} tone="foreground" />
          </View>
          <Text variant="caption" tone="mutedForeground" numberOfLines={1} style={styles.posterName}>
            {name}
          </Text>
          {pressed ? <View pointerEvents="none" style={[StyleSheet.absoluteFill, { backgroundColor: colors.scrim }]} /> : null}
        </>
      )}
    </Pressable>
  );
}

function VideoBox({ source, name, t, onError }: { source: Source; name: string; t: T; onError: () => void }) {
  const { colors, radius } = useTheme();
  const player = useVideoPlayer(source, (p) => p.play());
  // The cover is for the first load only: expo-video goes back to «loading» on every rebuffer and every seek, and
  // covering then would hide the picture and the native controls mid-play (T037).
  const [shown, setShown] = useState(player.status === "readyToPlay");
  const [playing, setPlaying] = useState(player.playing);
  useEventListener(player, "statusChange", (e) => {
    if (e.status === "readyToPlay") setShown(true);
    if (e.status === "error") onError();
  });
  useEventListener(player, "playingChange", (e) => setPlaying(e.isPlaying));
  const toggle = () => (playing ? player.pause() : player.play());
  useBubbleAction("player", { name: playing ? "pause" : "play", label: playing ? t("app.inbox.media.pause", { name }) : t("app.inbox.media.play", { name }), run: toggle });
  return (
    <View style={[styles.square, { borderRadius: radius.md, backgroundColor: colors.muted }]}>
      <VideoView player={player} nativeControls contentFit="contain" allowsPictureInPicture={false} style={StyleSheet.absoluteFill} />
      {shown ? null : <LoadingCover label={t("app.inbox.media.loading", { name: kindName("video", t) })} />}
    </View>
  );
}

// ── document ──────────────────────────────────────────────────────────

/** Its name, its type and its size; it opens in the system's viewer with its own type. */
function DocumentFile({ id, media, tone, t, locale, onOpen }: FileProps) {
  const { colors, radius } = useTheme();
  const inset = useInset();
  const name = media.filename ?? kindName("document", t);
  const open = () => onOpen(id, openMime(media));
  const missing = media.stored === false;
  useBubbleAction("open", missing ? null : { name: "open", label: t("inbox.media.open", { name }), run: open });
  if (missing) return <Missing kind="document" tone={tone} t={t} />;
  const meta = [docType(media.mime, media.filename), fileSize(media.size_bytes, locale)].filter(Boolean).join(" · ");
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={t("inbox.media.open", { name })}
      onPress={open}
      android_ripple={{ color: colors.ripple, foreground: true }}
      style={({ pressed }) => [styles.file, { borderRadius: radius.md, backgroundColor: pressed ? colors.scrim : colors[inset] }]}
    >
      <Icon name={icons.document} size={20} tone={tone} />
      <View style={styles.shrink}>
        <Text variant="subhead" tone={tone} numberOfLines={2}>
          {name}
        </Text>
        {meta ? (
          <Text variant="caption" tone={tone}>
            {meta}
          </Text>
        ) : null}
      </View>
    </Pressable>
  );
}

/** The play circle (its target is `MIN_TARGET`). */
const PLAY = 36;

const styles = StyleSheet.create({
  column: { gap: 4, maxWidth: "100%" },
  shrink: { flexShrink: 1, minWidth: 0 },
  center: { alignItems: "center", justifyContent: "center", gap: 8 },
  square: { width: 220, height: 220, maxWidth: "100%", overflow: "hidden" },
  sticker: { width: 128, height: 128, maxWidth: "100%" },
  // The play target is the row's height and its left edge: the circle keeps its 4 pt from the edge on iOS.
  audio: { flexDirection: "row", alignItems: "center", gap: 8, paddingRight: 10, minWidth: 200, maxWidth: "100%" },
  playTarget: { width: MIN_TARGET, height: MIN_TARGET, alignItems: "center", justifyContent: "center" },
  play: { width: PLAY, height: PLAY, alignItems: "center", justifyContent: "center" },
  bigPlay: { width: 52, height: 52, alignItems: "center", justifyContent: "center" },
  posterName: { maxWidth: 196, paddingHorizontal: 8 },
  track: { flex: 1, height: 4, minWidth: 60, overflow: "hidden" },
  trackFill: { height: 4 },
  time: { fontVariant: ["tabular-nums"], minWidth: 32, textAlign: "right" },
  file: { flexDirection: "row", alignItems: "center", gap: 8, padding: 10, minHeight: 48, minWidth: 180, maxWidth: "100%" },
});
