// Spec 087 (fluidez, owner 2026-12-01): ask Android for the screen's highest
// refresh rate at the current resolution (120 Hz on the Honor), instead of the
// 60 Hz some makers give an app by default. The system may still lower it to
// save battery when nothing moves; this only says what the app can use.
const { withMainActivity } = require("expo/config-plugins");

const MARK = "// @auphere high-refresh-rate";
const CODE = `
    ${MARK}
    if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
      display?.let { d ->
        val current = d.mode
        d.supportedModes
          .filter { it.physicalWidth == current.physicalWidth && it.physicalHeight == current.physicalHeight }
          .maxByOrNull { it.refreshRate }
          ?.let { best -> window.attributes = window.attributes.apply { preferredDisplayModeId = best.modeId } }
      }
    }`;

/** The MainActivity's source with the request added right after `super.onCreate`, once. */
function addHighRefreshRate(src) {
  if (src.includes(MARK)) return src;
  return src.replace(/super\.onCreate\((null|savedInstanceState)\)/, (m) => `${m}${CODE}`);
}

function withHighRefreshRate(config) {
  return withMainActivity(config, (mod) => {
    if (mod.modResults.language === "kt") mod.modResults.contents = addHighRefreshRate(mod.modResults.contents);
    return mod;
  });
}

module.exports = withHighRefreshRate;
module.exports.addHighRefreshRate = addHighRefreshRate;
