# PhysGauge Studio

PhysGauge Studio is a local visual surface for two existing evidence sets:

1. the deterministic v1 metric calibration;
2. the preregistered learned-model study.

```bash
python -m pip install -e .
physgauge studio
```

The interface opens at `http://127.0.0.1:7871/`. Use `--no-open` to select a browser yourself, or
`--port 0` to ask the operating system for a free loopback port.

The initial calibration view reads the committed evidence bundle and displays the state-grounded
detection rate beside each visual metric's low-sensitivity rate. **Run local smoke check** evaluates
four fresh seeded cases and 40 candidate trajectories in memory. Use `physgauge run --output ...`
for a durable evidence bundle.

The public second view is named **Learned-model study**. The expandable protocol identifier defines
`R2` as *research milestone 2*: learned-model validation after the R1 theoretical clarification.
The interface reports the frozen `inconclusive-model` result and model-capability classification
before showing visual metric disagreements.

The server accepts loopback hosts only. It serves the approved AlvenX masters and Instrument Sans
locally and sends a same-origin content security policy.

The README and Studio use the same pure wordmark with canvas alignment revision `2026-09-04.1`:
its visible outline is centered within the unchanged `330 × 100` canvas. The glyph and color
baseline remains `2026-08-22.4`, and the AX brand baseline remains `2026-08-24.1`. The original
project lockup is retained separately as `docs/assets/alvenx-lockup.svg`.

Header home-navigation revision `2026-09-04.1` makes the AlvenX logo a **Back to top**
button. It preserves the current evidence view, URL, history, configuration, and results;
reduced-motion preferences use an instant scroll. At narrow viewport widths, the two evidence
tabs move into the compact **Views** menu so the wordmark remains at its canonical `160px` width.

With Playwright CLI installed, maintainers can verify that behavior against an isolated local
Studio. The check runs two fresh seeded cases, switches evidence views, and verifies pointer,
Enter, and Space activation with normal and reduced motion:

```bash
playwright-cli open http://127.0.0.1:7871/
playwright-cli run-code --filename scripts/check_home_navigation.js
playwright-cli close
```

## Website export

The website has two PhysGauge routes. `/demos/physgauge/` presents the recorded collision
calibration and learned dynamics evidence. On `/demos/physgauge/run/`, **Run collision
calibration** executes the original Python `run_smoke_calibration` in a browser worker with
the selected **Cases** and **Seed**. The results identify recorded calibration and results
computed in the current session. Refreshing reloads the recorded calibration. The learned
dynamics view always reads the committed study.

The exported page opens in English until an explicit language choice. Its **Language**
selector shares the site's `alvenx-locale` preference and supports direct links with
`?lang=zh-CN`. Changing language keeps the selected result view and the current in-memory
calibration.

The v1.1.2 release provides the local CLI and loopback Studio. The website exporter was added
after that tag. To reproduce the verified browser export, use this fixed source checkout in a
Python 3.11–3.13 environment:

```bash
git clone https://github.com/AlbertXXuu/PhysGauge.git physgauge-browser
cd physgauge-browser
git checkout --detach 0cabd8cc3173937c3512895fa30c9366684c4dec
python -m pip install -e .
python scripts/export_browser_studio.py --output dist/demos/physgauge/run
```

The exporter verifies pinned Pyodide, NumPy and Pillow files, then writes all static assets
for same-origin serving. The first run reports engine, package and source loading stages and
allows up to 180 seconds for startup. The 60-second calculation limit starts once the worker
enters Python. A repeat can reuse the loaded worker. A failed run leaves the previous evidence
visible and the run button available for retry. A build can use
`--runtime-cache` to read those exact pinned files from disk. The host can pass
`--glass-stylesheet /ui/example.css --glass-module /ui/example.mjs` when its pages already
load the shared AlvenX optical interface. The stylesheet argument uses the host copy directly.

Serve the directory with its trailing slash, JavaScript module MIME type and
`application/wasm` for the WebAssembly asset. If the host sends a Content Security Policy,
allow the same-origin worker and `'wasm-unsafe-eval'` on this route.

The AlvenX host also serves `/demos/shared/fonts.css` for the established Chinese font.
Review the cold run with 2 cases and seed 43, then repeat in the same page to verify the result
source and worker reuse. The expected successful run contains 20 fresh records. The recorded
calibration contains 240 records.
