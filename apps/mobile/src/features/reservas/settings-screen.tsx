import { router, Stack } from "expo-router";
import * as WebBrowser from "expo-web-browser";
import { RefreshControl, ScrollView, StyleSheet } from "react-native";

import { tabEndPadding, useTabBarSpace } from "@/ui/capsule-tabs";
import { demo } from "@/api/reservas";
import { CONSOLE_URL } from "@/config";
import { usePatchReservasConfig, useReservasConfig, useUnblock } from "@/api/reservas-hooks";
import { useLocale, useT } from "@/i18n/t";
import { clock } from "@/lib/format";
import { usePullRefresh } from "@/lib/use-pull-refresh";
import { haptics } from "@/motion/haptics";
import { useTheme } from "@/theme/theme";
import { useScreenGround } from "@/ui/aurora";
import { useOnline } from "@/ui/online";
import { useToast } from "@/ui/toast";

import { ReservasBody } from "./body";
import { errorText } from "./screen";
import { ReservasSettings } from "./settings";

/** «Ajustes de reservas», stacked inside the Reservas tab (spec 044, Requisito 8, D5; spec 069, Requisito 17). */
export default function SettingsScreen() {
  const tabSpace = useTabBarSpace(); // spec 087, R5.7: room for the floating capsule
  const t = useT();
  const locale = useLocale();
  const online = useOnline();
  const toast = useToast();
  const { colors } = useTheme();
  const ground = useScreenGround(); // spec 087, R9.3: no ground of its own over the aurora
  const config = useReservasConfig();
  const patch = usePatchReservasConfig();
  const unblock = useUnblock();
  const state = config.isError && !config.data ? "error" : config.data ? "ready" : "loading";
  const pull = usePullRefresh(() => config.refetch());

  return (
    <>
      <Stack.Screen options={{ title: t("reservas.settings.title"), headerLargeTitleEnabled: false }} />
      <ScrollView
        style={{ backgroundColor: ground }}
        contentInsetAdjustmentBehavior="automatic"
        contentContainerStyle={[styles.content, tabEndPadding(tabSpace, 48)]}
        refreshControl={<RefreshControl refreshing={pull.refreshing} onRefresh={pull.onRefresh} tintColor={colors.primaryText} />}
      >
        <ReservasBody
          state={state}
          offline={!online}
          demo={demo !== null}
          offlineSince={!online && config.data ? clock(new Date(config.dataUpdatedAt), locale) : null}
          partial={false}
          onRetry={() => void config.refetch()}
          t={t}
        >
          {config.data ? (
            <ReservasSettings
              config={config.data}
              online={online}
              saving={patch.isPending}
              t={t}
              locale={locale}
              onPatch={(p) =>
                patch.mutate({ patch: p, version: config.data!.version }, {
                  onSuccess: () => haptics.select(),
                  onError: (e) => toast.show({ text: errorText(e, t) }),
                })
              }
              onUnblock={(b) =>
                unblock.mutate(b.id, {
                  onSuccess: () => toast.show({ text: t("reservas.settings.blocks.removed") }),
                  onError: (e) => toast.show({ text: errorText(e, t) }),
                })
              }
              onBlock={() => router.push("/reserva/bloquear")}
              onWeb={() => void WebBrowser.openBrowserAsync(`${CONSOLE_URL}/reservas`)}
            />
          ) : null}
        </ReservasBody>
      </ScrollView>
    </>
  );
}

const styles = StyleSheet.create({
  content: { padding: 16, paddingBottom: 48 },
});
