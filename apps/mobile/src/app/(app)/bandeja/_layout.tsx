import { Stack } from "expo-router";

import { tabScreenLayout, useTabStackOptions } from "@/features/tab-stack";
import { useT } from "@/i18n/t";

/** The Bandeja's stack: the list. A conversation opens above the tabs (`app/conversacion`). */
export default function BandejaStack() {
  const t = useT();
  return (
    <Stack screenOptions={useTabStackOptions()} screenLayout={tabScreenLayout}>
      <Stack.Screen name="index" options={{ title: t("v13.inbox.title") }} />
    </Stack>
  );
}
