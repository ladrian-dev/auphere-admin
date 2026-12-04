/**
 * Spec 087 (fluidez): Android is asked for the screen's highest refresh rate
 * at the current resolution, right after the activity is created — once,
 * however many times the native project is generated.
 */
const { addHighRefreshRate } = require("../plugins/with-high-refresh-rate") as { addHighRefreshRate: (src: string) => string };

const ACTIVITY = `class MainActivity : ReactActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    SplashScreenManager.registerOnActivity(this)
    super.onCreate(null)
  }
}`;

it("asks for the fastest mode of the same resolution after super.onCreate", () => {
  const out = addHighRefreshRate(ACTIVITY);
  expect(out.indexOf("preferredDisplayModeId")).toBeGreaterThan(out.indexOf("super.onCreate(null)"));
  expect(out).toContain("maxByOrNull { it.refreshRate }");
  expect(out).toContain("it.physicalWidth == current.physicalWidth");
});

it("adds it only once", () => {
  const once = addHighRefreshRate(ACTIVITY);
  expect(addHighRefreshRate(once)).toBe(once);
});
