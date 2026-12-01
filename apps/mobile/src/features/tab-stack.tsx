import { router, Stack } from "expo-router";
import type { ComponentProps, ReactElement } from "react";
import { Platform, useWindowDimensions } from "react-native";

import { useT } from "@/i18n/t";
import { glassAvailable } from "@/theme/glass";
import { DISPLAY_FONT } from "@/theme/fonts";
import { useTheme } from "@/theme/theme";
import { headerSize, type } from "@/theme/type";
import { AuroraGround, AuroraScreen } from "@/ui/aurora";
import { IconButton } from "@/ui/button";
import { HeaderGroup } from "@/ui/header-group";
import { icons } from "@/ui/icon";

/** A stack screen's options as a plain object (not the function form `screenOptions` also takes). */
export type ScreenOptions = Exclude<Extract<ComponentProps<typeof Stack>["screenOptions"], object>, (...a: never[]) => unknown>;
type Options = ScreenOptions;

/**
 * The platform's own header in the app's colours (spec 042, R1.1, R3.1, D1).
 * The tint is for what you tap (back, actions); the title stays in the text
 * colour, as Material and the iOS large title both do.
 *
 * On iOS 26 with Liquid Glass the bar is the system's: no background of its
 * own, the content scrolls under it and the system draws the scroll-edge
 * effect. Painting a background there turns the glass off — and makes the
 * large title invisible (react-native-screens warns about exactly that; H14).
 * Before iOS 26 and on Android the bar is opaque, as it always was.
 */
export function useHeaderOptions(): Options {
  const { colors } = useTheme();
  const { fontScale } = useWindowDimensions();
  // iOS: the large title follows the phone's text size by Apple's own table (R4.6, H8); the inline title stays
  // fixed, as Apple keeps it (the bar cannot grow). Android scales its sp itself.
  const base: Options = {
    headerShadowVisible: false,
    headerTintColor: colors.primaryText,
    // Spec 069 (D3, R1.4, R1.6): the design's titles, in the display family when the build carries it, at 600.
    headerTitleStyle: { color: colors.foreground, fontWeight: "600", ...(DISPLAY_FONT ? { fontFamily: DISPLAY_FONT } : {}) },
    headerLargeTitleStyle: {
      color: colors.foreground,
      fontWeight: "600",
      ...(DISPLAY_FONT ? { fontFamily: DISPLAY_FONT } : {}),
      ...(Platform.OS === "ios" ? { fontSize: headerSize("largeTitle", fontScale) } : {}),
    },
  };
  if (glassAvailable()) return base;
  return {
    ...base,
    // Android's toolbar sizes its title in sp only when told a size (R4.6, D14).
    ...(Platform.OS === "android"
      ? { headerTitleStyle: { color: colors.foreground, fontSize: type.title.fontSize, fontWeight: "600", ...(DISPLAY_FONT ? { fontFamily: DISPLAY_FONT } : {}) } }
      : {}),
    headerStyle: { backgroundColor: colors.background },
    headerLargeStyle: { backgroundColor: colors.background },
    contentStyle: { backgroundColor: colors.background },
  };
}

/**
 * Each tab's stack: that header, large on iOS. The way to Ajustes is a native
 * bar button on iOS (`SettingsToolbar`, grouped in glass on iOS 26) and a
 * `headerRight` button on Android (R1.4).
 */
export function useTabStackOptions(): Options {
  const t = useT();
  const header = useHeaderOptions();
  if (Platform.OS === "ios") return { ...header, headerLargeTitleEnabled: true };
  // Spec 087, R9.3/R9.5: as in the demo, the bar has no ground of its own — the screen's ground and its aurora run under it.
  const { headerStyle: _opaque, ...rest } = header;
  return {
    ...rest,
    headerBackground: () => <AuroraGround />,
    headerRight: () => (
      <HeaderGroup>
        <SettingsButton label={t("app.settings.open")} />
      </HeaderGroup>
    ),
  };
}

/**
 * What wraps each screen of a tab's stack (`screenLayout`): on Android, the
 * aurora behind it and the fade under the header (spec 087, R9.3, R9.5);
 * nothing on iOS, where the system draws the bar.
 */
export function tabScreenLayout({ children }: { children: ReactElement }): ReactElement {
  return Platform.OS === "android" ? <AuroraScreen>{children}</AuroraScreen> : children;
}

/** Rendered by each tab's screen: on iOS the system's own bar button for Ajustes; nothing on Android. */
export function SettingsToolbar() {
  const t = useT();
  const { colors } = useTheme();
  if (Platform.OS !== "ios") return null;
  // The bar button does not inherit `headerTintColor`: the one accent colour goes on explicitly (R1.6).
  return (
    <Stack.Toolbar placement="right">
      <Stack.Toolbar.Button
        icon={icons.settings.ios}
        tintColor={colors.primaryText}
        accessibilityLabel={t("app.settings.open")}
        onPress={() => router.push("/ajustes")}
      />
    </Stack.Toolbar>
  );
}

/** The way to Ajustes in an Android header (a gear, spec 087 R10.2); exported for the screens that add their own buttons beside it. */
export function SettingsButton({ label }: { label: string }) {
  return <IconButton icon={icons.settings} label={label} onPress={() => router.push("/ajustes")} />;
}
