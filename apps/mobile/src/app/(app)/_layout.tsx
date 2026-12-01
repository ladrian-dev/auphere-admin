import * as Notifications from "expo-notifications";
import { Tabs, type BottomTabBarProps } from "expo-router/js-tabs";
import { NativeTabs } from "expo-router/native-tabs";
import { useEffect, useRef, useState } from "react";
import { Platform } from "react-native";
import { router, useNavigation } from "expo-router";

import { useCounts, useMe } from "@/api/hooks";
import { noticesAsked } from "@/auth/store";
import { MeGateState } from "@/features/me-gate";
import { useT } from "@/i18n/t";
import {
  MODULES,
  TAB_BAR_MINIMIZE,
  knownModules,
  tabLabelStyle,
  tabPlan,
  type KnownModule,
} from "@/lib/modules";
import { useInboxStream } from "@/api/sse";
import { useTheme } from "@/theme/theme";
import { CapsuleTabs, TabBarSpace } from "@/ui/capsule-tabs";

/**
 * The signed-in app: one native tab per module of the client, in the API's
 * order (R3.1, R3.2), from the same `/me` the web's sidebar reads.
 *
 * - Every module the app knows is declared, and the ones the client lacks are
 *   `hidden` — native tabs cannot be added at run time. Changing the set or
 *   the order remounts the navigator on purpose (`key`): the person lands on
 *   the first module, never on a tab that no longer exists (R3.5).
 * - One module: no tab bar at all (R3.4).
 * - The Bandeja's badge is what waits for a person, so the bar never
 *   minimizes while scrolling (spec 042, H22).
 */
/** Spec 087 (fiabilidad): a screen whose code throws shows «Reintentar» instead of closing the app. */
export { CrashScreen as ErrorBoundary } from "@/ui/crash-screen";

export default function AppLayout() {
  const me = useMe();
  const t = useT();
  const { colors } = useTheme();
  const nav = me.data?.nav ?? [];
  const visible = knownModules(nav);
  const hasInbox = visible.includes("inbox");
  const counts = useCounts(hasInbox);
  useInboxStream(hasInbox);
  // The tabs exist once `/me` is read, and are rebuilt when the modules change (`key`).
  const pass = useTabRelayout(
    me.data && visible.length > 0 ? visible.join(",") : null,
  );
  // Spec 087, R5.7: the floating capsule's height, shared with the tabs so their scroll leaves room for it.
  const [tabSpace, setTabSpace] = useState(0);

  // The app's badge is what waits for a person (R8, same number as the tab).
  const waitingCount = counts.data?.waiting;
  useEffect(() => {
    if (waitingCount !== undefined)
      void Notifications.setBadgeCountAsync(waitingCount).catch(
        () => undefined,
      );
  }, [waitingCount]);

  // R10.1: right after the first sign-in on this phone, say what we notify about.
  // Once per launch at most: `/me` is re-read on every return to the foreground.
  const offered = useRef(false);
  const ready = Boolean(me.data);
  useEffect(() => {
    if (!ready || offered.current) return;
    offered.current = true;
    void noticesAsked().then((asked) => {
      if (!asked) router.push("/notices-permission");
    });
  }, [ready]);

  if (!me.data || visible.length === 0) return <MeGateState query={me} />;

  const waiting = counts.data?.waiting ?? 0;
  // Spec 087, R5: on Android the tabs are the demo's capsule, drawn by the app; iOS keeps the system's bar.
  if (Platform.OS === "android") {
    return (
      <TabBarSpace.Provider value={visible.length === 1 ? 0 : tabSpace}>
        <Tabs
          key={visible.join(",")}
          // Spec 087 (fluidez): a visited tab stays attached — re-attaching its views on every change cost a long frame.
          detachInactiveScreens={false}
          screenOptions={{
            headerShown: false,
            sceneStyle: { backgroundColor: colors.background },
          }}
          tabBar={(props) =>
            visible.length === 1 ? null : (
              <AndroidTabBar
                {...props}
                visible={visible}
                waiting={waiting}
                onHeight={setTabSpace}
              />
            )
          }
        >
          {tabPlan(nav).map(({ module, hidden }) => (
            <Tabs.Screen
              key={module}
              name={MODULES[module].route}
              options={
                hidden ? { href: null } : { title: t(MODULES[module].label) }
              }
            />
          ))}
        </Tabs>
      </TabBarSpace.Provider>
    );
  }
  return (
    <NativeTabs
      key={visible.join(",")}
      hidden={visible.length === 1}
      tintColor={colors.primaryText}
      minimizeBehavior={TAB_BAR_MINIMIZE}
      labelStyle={tabLabelStyle(Platform.OS, pass)}
    >
      {tabPlan(nav).map(({ module, hidden }) => {
        const m = MODULES[module];
        return (
          <NativeTabs.Trigger key={module} name={m.route} hidden={hidden}>
            <NativeTabs.Trigger.Icon
              sf={{ default: m.icon.ios, selected: m.selected.ios }}
              md={m.icon.android}
            />
            <NativeTabs.Trigger.Label>{t(m.label)}</NativeTabs.Trigger.Label>
            {module === "inbox" && waiting > 0 ? (
              <NativeTabs.Trigger.Badge>
                {waiting > 99 ? "99+" : String(waiting)}
              </NativeTabs.Trigger.Badge>
            ) : null}
          </NativeTabs.Trigger>
        );
      })}
    </NativeTabs>
  );
}

/**
 * Spec 044, first iOS pass: on iOS 26 the native bar can lay its labels out
 * wrong — when it is built, or when the tab changes while a screen of the root
 * stack covers it (a link from a contact's next reservation, a notice) — and
 * sending the label style again puts them right. So it goes again once the
 * tabs are in view, past the transition: after each build of the bar (`shape`,
 * null while there is none) and after each return to them.
 */
const RELAYOUT_AFTER_MS = 400;

function useTabRelayout(shape: string | null): number {
  const navigation = useNavigation();
  const [pass, setPass] = useState(0);
  useEffect(() => {
    if (shape === null) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const again = () => {
      clearTimeout(timer);
      timer = setTimeout(() => setPass((n) => n + 1), RELAYOUT_AFTER_MS);
    };
    again();
    const off = navigation.addListener("focus", again);
    return () => {
      clearTimeout(timer);
      off();
    };
  }, [navigation, shape]);
  return pass;
}

/**
 * The capsule on Android (spec 087, R5): the visible modules in the API's
 * order, the Bandeja's badge (what waits for a person) and the round search
 * button, which opens the Bandeja with its search (R5.3). A tap on the
 * current tab lets its stack go back to the top, as the system's bar did.
 */
function AndroidTabBar({
  state,
  emitter,
  navigateToTab,
  visible,
  waiting,
  onHeight,
}: BottomTabBarProps & {
  visible: KnownModule[];
  waiting: number;
  onHeight: (h: number) => void;
}) {
  const t = useT();
  const route = state.routes[state.index];
  const tabs = visible.map((m) => ({
    name: MODULES[m].route,
    label: t(MODULES[m].label),
    icon: MODULES[m].icon,
  }));
  const select = (name: string) => {
    const target = state.routes.find((r) => r.name === name);
    if (!target) return;
    const event = emitter.emit({
      type: "tabPress",
      target: target.key,
      canPreventDefault: true,
    });
    if (target.key !== route?.key && !event.defaultPrevented)
      navigateToTab(target.key);
  };
  return (
    <CapsuleTabs
      tabs={tabs}
      active={route?.name ?? ""}
      onSelect={select}
      badge={{
        name: MODULES.inbox.route,
        count: waiting,
        label: t("v13.tabs.waiting", { n: waiting }),
      }}
      onHeight={(h) => onHeight(Math.round(h))}
    />
  );
}
