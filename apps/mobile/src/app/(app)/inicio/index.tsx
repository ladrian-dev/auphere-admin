import { router, Stack } from "expo-router";
import { useIsFocused } from "expo-router/react-navigation";
import { useState } from "react";
import { RefreshControl, ScrollView, StyleSheet, View } from "react-native";

import { tabEndPadding, useTabBarSpace } from "@/ui/capsule-tabs";
import { useHome, useMe } from "@/api/hooks";
import { useBizNow, useBizToday, useHasReservas, useReservasConfig, useReservasRange, useWaitlist } from "@/api/reservas-hooks";
import { WaitingCard } from "@/features/home/footer";
import { HomeView, homeWaiting, pinnedKey } from "@/features/home/home-view";
import { useHomeCounts, useHomeInbox } from "@/features/home/reads";
import { HomeSkeleton } from "@/features/home/skeleton";
import type { TodayReservas } from "@/features/home/today-reservas";
import { SettingsToolbar } from "@/features/tab-stack";
import { useLocale, useT } from "@/i18n/t";
import { clock, formatNumber } from "@/lib/format";
import { usePullRefresh } from "@/lib/use-pull-refresh";
import { useTheme } from "@/theme/theme";
import { useScreenGround } from "@/ui/aurora";
import { useOnline } from "@/ui/online";
import { OfflineBanner, OfflineEmpty } from "@/ui/states";

/**
 * Inicio (spec 069, R8): «Hola, {nombre}» as the large title, the day in four
 * tiles, the latest of the Bandeja and, at the bottom, whoever waits. Its six
 * states: the skeleton of the final layout, error with «Reintentar», partial,
 * a new business in words, ideal, and offline with the time of the last read.
 * No agents and no way into Negocio: neither is a client's module (spec 056, 2.6).
 */
export default function Inicio() {
  const tabSpace = useTabBarSpace(); // spec 087, R5.7: room for the floating capsule
  const t = useT();
  const locale = useLocale();
  const { colors } = useTheme();
  const ground = useScreenGround(); // spec 087, R9.3: no ground of its own over the aurora
  const online = useOnline();
  const focused = useIsFocused();
  const me = useMe();
  const home = useHome();
  const nav = me.data?.nav ?? [];
  const hasInbox = nav.includes("inbox");
  const inbox = useHomeInbox(hasInbox, (home.data?.waiting?.count ?? 0) > 0);
  const counts = useHomeCounts(hasInbox);
  const first = (me.data?.user.name ?? "").split(" ")[0] || me.data?.user.name || "";
  const reservas = useTodayReservas();
  // Spec 087, R10.5: on Android (the floating capsule) whoever waits is pinned above it, so «Atender» shows without scrolling.
  const waitingNow = tabSpace > 0 && me.data ? homeWaiting(me.data, home.data ?? null, inbox.waiting) : null;
  // Owner, 2026-12-01: the card can be closed; it stays closed for that wait and returns when someone else waits.
  const [closed, setClosed] = useState<string | null>(null);
  const pinned = waitingNow && pinnedKey(waitingNow) !== closed ? waitingNow : null;
  const [pinHeight, setPinHeight] = useState(0);
  const pull = usePullRefresh(() => Promise.all([home.refetch(), inbox.refetch(), hasInbox ? counts.refetch() : null]));

  /** One rule from Inicio (log, decision 3): a conversation opens in the Bandeja's tab, so «back» lands there. */
  const openInBandeja = (id: string | null) => {
    router.navigate("/bandeja");
    if (id) router.push(`/conversacion/${id}`);
  };

  return (
    <>
      <Stack.Screen options={{ title: first ? t("app.home.greeting", { name: first }) : t("app.tab.panel") }} />
      <SettingsToolbar />
      {/* Its own scroll, not `ScrollScreen`: the content grows to the screen so the bottom card stays in the thumb's reach. */}
      <ScrollView
        testID="inicio"
        style={{ backgroundColor: ground }}
        contentInsetAdjustmentBehavior="automatic"
        contentContainerStyle={[styles.content, tabEndPadding(tabSpace, pinned ? pinHeight + 24 : 32)]}
        refreshControl={<RefreshControl refreshing={pull.refreshing} onRefresh={pull.onRefresh} tintColor={colors.primaryText} colors={[colors.primaryDeep]} />}
      >
        {!online && home.data ? <OfflineBanner since={clock(new Date(home.dataUpdatedAt), locale)} /> : null}
        {me.data && (home.data || home.isError) ? (
          <HomeView
            me={me.data}
            home={home.data ?? null}
            t={t}
            locale={locale}
            focused={focused}
            onRetry={() => void home.refetch()}
            onAttend={openInBandeja}
            onOpenConversation={openInBandeja}
            onUsage={() => router.navigate("/consumo")}
            onInbox={() => router.navigate("/bandeja")}
            reservas={reservas.today}
            onReservas={() => router.navigate({ pathname: "/reservas", params: reservas.date ? { date: reservas.date } : {} })}
            latest={inbox.latest}
            waiting={inbox.waiting}
            counts={counts.data ?? null}
            pinWaiting={tabSpace > 0}
          />
        ) : !online ? (
          <OfflineEmpty title={t("demo.offline.title")} body={t("demo.offline.body")} />
        ) : (
          <HomeSkeleton />
        )}
      </ScrollView>
      {pinned ? (
        <View style={[styles.pinned, { bottom: tabSpace + 8 }]} onLayout={(e) => setPinHeight(e.nativeEvent.layout.height)}>
          <WaitingCard
            {...pinned}
            now={new Date()}
            t={t}
            n={(v) => formatNumber(v, locale)}
            onAttend={openInBandeja}
            pinned
            onDismiss={() => setClosed(pinnedKey(pinned))}
          />
        </View>
      ) : null}
    </>
  );
}

/** Today in Reservas for Inicio, or `null` without the module (R8.2). */
function useTodayReservas(): { today: TodayReservas | null; date: string | null } {
  const has = useHasReservas();
  const config = useReservasConfig(has);
  const date = useBizToday(config.data);
  const range = useReservasRange(has ? date : null, has ? date : null);
  const capacity = config.data?.mode === "capacity";
  const waitlist = useWaitlist(has && capacity);
  const now = useBizNow(range.data?.now);
  if (!has) return { today: null, date: null };
  if (config.isError || (range.isError && !range.data)) {
    return {
      today: {
        state: "error",
        retry: () => {
          void config.refetch();
          void range.refetch();
        },
      },
      date,
    };
  }
  if (!config.data || !range.data || !now) return { today: { state: "loading" }, date };
  const waiting = capacity && waitlist.data ? waitlist.data.filter((w) => w.state !== "accepted" && (w.wants.date === null || w.wants.date === now.date)).length : null;
  return { today: { state: "ready", config: config.data, items: range.data.items, now, waitlist: waiting }, date };
}

const styles = StyleSheet.create({
  content: { flexGrow: 1, padding: 16, gap: 16, paddingBottom: 32 },
  pinned: { position: "absolute", left: 16, right: 16 },
});
