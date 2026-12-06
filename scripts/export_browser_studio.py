"""Export the original PhysGauge web studio with a browser Python runtime."""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from physgauge.studio import INDEX_HTML, STUDIO_CSS, STUDIO_JS

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/physgauge"
BROWSER_ASSETS = ROOT / "scripts/browser-studio"
RUNTIME_NAME = "Pyodide 0.27.7"
RUNTIME_BASE = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"
RUNTIME_PINS = {
    "pyodide.mjs": "04c052c815abb0bf2981fa38c2dfa58e3120ee5288c956df2b2a15e301782c5f",
    "pyodide.asm.js": "6b4c90de5b7172873f04f21884d0e9d2274e305fe32116558fe3e4fbe3618d51",
    "pyodide.asm.wasm": "a50dd1843f805a0b7c45b61037ee0d7b26dfe85efe0e18ef95a34ad24e401f5f",
    "python_stdlib.zip": "16611534726e5d8ac2bd8f926410b2dcb8d6f49aa24913463533b457a2115c16",
    "pyodide-lock.json": "9c45b916001a750f4102fc287494f3eab215909c7535c626a20db80fd6333e2c",
    "numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl": (
        "ebb61241d962b98b21597d7ce43b67668a6d5bab3acec4fbe958657320d7cd08"
    ),
    "pillow-10.2.0-cp312-cp312-pyodide_2024_0_wasm32.whl": (
        "43eab147a9355385a99eeac18fb577d4af2fe4bd0bbd23d3ba3ddb92e72c2815"
    ),
    "PYODIDE-LICENSE": "1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5",
}
KERNEL_MODULES = (
    "__init__.py",
    "experiment.py",
    "metrics.py",
    "predictors.py",
    "render.py",
    "report.py",
    "studio.py",
    "world.py",
)
SMOKE_REQUEST = (
    "const response=await fetch('/api/smoke',{method:'POST',headers:{'Content-Type':'application/json'},"
    "body:JSON.stringify({cases,seed})});const data=await response.json();"
    "if(!response.ok)throw new Error(data.error||'Smoke check failed');"
)


def replace_once(text: str, needle: str, replacement: str) -> str:
    if text.count(needle) != 1:
        raise RuntimeError(f"The authored studio no longer contains one match for {needle!r}")
    return text.replace(needle, replacement, 1)


def runtime_url(name: str) -> str:
    if name == "PYODIDE-LICENSE":
        return "https://raw.githubusercontent.com/pyodide/pyodide/0.27.7/LICENSE"
    return f"{RUNTIME_BASE}{name}"


def runtime_asset(name: str, cache: Path | None) -> tuple[str, bytes]:
    if cache is None:
        with urlopen(runtime_url(name), timeout=60) as response:  # pinned HTTPS distribution
            payload = response.read()
    else:
        payload = (cache / name).read_bytes()
    if hashlib.sha256(payload).hexdigest() != RUNTIME_PINS[name]:
        raise RuntimeError(f"{RUNTIME_NAME} checksum mismatch for {name}")
    return name, payload


def write(root: Path, name: str, contents: bytes | str) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(contents.encode("utf-8") if isinstance(contents, str) else contents)


def host_asset(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or not parts.path or "\\" in value:
        raise ValueError("Provide a same-origin asset path, such as /ui/glass.css")
    return escape(value, quote=True)


def mount_shared_header(html: str) -> str:
    replacements = (
        (
            '<header class="site-header liquid-surface ax-product-header ax-glass-chrome">',
            '<header class="site-header liquid-surface ax-product-header ax-glass-chrome" data-ax-header-optics>',
        ),
        (
            'data-view="calibration">Calibration</button>',
            'data-view="calibration"><span class="ax-glass-nav-label">Calibration</span></button>',
        ),
        (
            'data-view="learned">Learned-model study</button>',
            'data-view="learned"><span class="ax-glass-nav-label">Learned-model study</span></button>',
        ),
        (
            '<summary class="ax-glass-nav-item" aria-label="Choose evidence view">Views',
            '<summary class="ax-glass-nav-item" data-ax-header-disclosure data-ax-header-compact aria-label="Choose evidence view">'
            '<span class="ax-glass-nav-label">Views</span>',
        ),
        (
            '<div class="view-menu__panel ax-glass-menu" aria-label="Evidence views" data-zh-label="证据视图">',
            '<div class="view-menu__panel ax-glass-menu" data-ax-header-tray data-ax-header-compact aria-label="Evidence views" data-zh-label="证据视图">'
            '\n          <span class="view-menu__face ax-glass-menu" aria-hidden="true"></span>',
        ),
        (
            '<button class="ax-glass-nav-item" type="button" data-view="calibration" aria-current="true">',
            '<button class="ax-glass-nav-item" type="button" data-ax-header-compact '
            'data-view="calibration" aria-current="true">',
        ),
        (
            '<button class="ax-glass-nav-item" type="button" data-view="learned" aria-current="false">',
            '<button class="ax-glass-nav-item" type="button" data-ax-header-compact '
            'data-view="learned" aria-current="false">',
        ),
        (
            '<button class="text-button" type="button" data-view="learned"><span class="link-label" data-zh="查看学习动力学记录">Open learned-model study</span></button>',
            '<button class="text-button ax-glass-nav-item" type="button" data-view="learned"><span class="ax-glass-nav-label"><span class="link-label" data-zh="查看学习动力学记录">Open learned-model study</span></span></button>',
        ),
        (
            '<summary>Technical protocol identifier</summary>',
            '<summary class="ax-glass-nav-item"><span class="ax-glass-nav-label">Technical protocol identifier</span></summary>',
        ),
    )
    for before, after in replacements:
        html = replace_once(html, before, after)
    return html


def export_studio(
    output: Path,
    *,
    runtime_cache: Path | None = None,
    glass_stylesheet: str | None = None,
    glass_module: str | None = None,
) -> None:
    html = INDEX_HTML.replace('="/assets/', '="./assets/')
    html = replace_once(html, "<title>PhysGauge · AlvenX</title>",
                        "<title>Collision metric calibration · PhysGauge</title>")
    html = replace_once(
        html,
        '      <span class="local-badge"><i aria-hidden="true"></i>Studio v1.1.2 · Calibration evidence v1.0.0</span>\n',
        "",
    )
    html = replace_once(html, 'href="/studio.css"', 'href="./studio.css"')
    html = replace_once(
        html,
        '  <script src="/studio.js" defer></script>',
        '  <script src="./studio-runtime.js" defer></script>\n'
        '  <script src="./studio-locale.js" defer></script>\n'
        '  <script src="./studio.js" defer></script>',
    )
    html = replace_once(
        html,
        "<h1>Calibrate a metric<br><em>against known violations.</em></h1>",
        '<h1 data-zh="碰撞指标校准">Collision metric calibration</h1>',
    )
    html = replace_once(
        html,
        '<p class="lede">Inject known violations into an analytically verified collision world,\n'
        '            compare visual similarity with state-grounded checks, and expose the cases a metric\n'
        '            treats as harmless.</p>',
        '<p class="lede" data-zh="在浏览器中实跑双圆盘碰撞，比较视觉指标与基于轨迹状态的检查。">'
        'Run two-disc collisions in your browser and compare visual metrics with state checks.</p>',
    )
    controls = (
        '<div class="studio-options">'
        '<label class="smoke-control" for="studio-language"><span data-zh="语言">Language</span>'
        '<select id="studio-language"><option value="en" lang="en">English</option>'
        '<option value="zh-CN" lang="zh-CN">简体中文</option></select></label>'
    )
    if glass_module:
        controls += ('<a class="text-button" href="/demos/physgauge/" data-zh="返回归档证据">'
                     'Recorded evidence</a>')
    html = replace_once(html, "<!-- Browser controls -->", controls + "</div>")
    html = replace_once(
        html,
        '<span class="link-label">Run local smoke check</span>',
        '<span class="link-label" data-zh="运行碰撞校准">Run collision calibration</span>',
    )
    if glass_stylesheet:
        html = replace_once(html, 'href="./assets/alvenx-glass-controls.css"',
                            f'href="{host_asset(glass_stylesheet)}"')
    css = STUDIO_CSS.replace('url("/assets/', 'url("./assets/')
    css += (BROWSER_ASSETS / "studio-locale.css").read_text(encoding="utf-8")
    if glass_module:
        html = replace_once(html, "</head>",
                            '  <link rel="stylesheet" href="/demos/shared/fonts.css">\n</head>')
        html = mount_shared_header(html)
        css += (BROWSER_ASSETS / "view-tray.css").read_text(encoding="utf-8")
        css = replace_once(css, '.view-menu summary span{display:none}',
                           '.view-menu summary > [aria-hidden="true"]{display:none}')
        html = replace_once(
            html, '<script src="./studio.js" defer></script>',
            '<script src="./studio.js" defer></script>\n'
            f'  <script type="module" src="{host_asset(glass_module)}"></script>',
        )
    javascript = replace_once(STUDIO_JS, "fetch('/api/evidence')", "fetch('./evidence.json')")
    javascript = replace_once(
        javascript, SMOKE_REQUEST, "const data=await window.physGaugeStudioRun(cases,seed,onProgress);"
    )

    # Download and validate all runtime files before writing the application.
    with ThreadPoolExecutor(max_workers=4) as pool:
        runtime = list(pool.map(lambda name: runtime_asset(name, runtime_cache), RUNTIME_PINS))

    write(output, "index.html", html)
    write(output, "studio.css", css)
    write(output, "studio.js", javascript)
    write(output, "evidence.json", (SOURCE / "assets/evidence/studio-v1.json").read_bytes())
    for name in ("studio-runtime.js", "studio-locale.js", "smoke-worker.mjs"):
        write(output, name, (BROWSER_ASSETS / name).read_bytes())

    for name, source in {
        "assets/wordmark.svg": "assets/brand/alvenx-wordmark.svg",
        "assets/monogram.svg": "assets/brand/alvenx-monogram.svg",
        "assets/font.woff2": "assets/fonts/InstrumentSans-wdth-wght.woff2",
        "assets/fonts/InstrumentSans-OFL.txt": "assets/fonts/InstrumentSans-OFL.txt",
    }.items():
        write(output, name, (SOURCE / source).read_bytes())
    if glass_stylesheet is None:
        name = "assets/alvenx-glass-controls.css"
        write(output, name, (SOURCE / name).read_bytes())
    write(output, "LICENSE", (ROOT / "LICENSE").read_bytes())
    write(output, "NOTICE", (ROOT / "NOTICE").read_bytes())

    with ZipFile(output / "physgauge-kernel.zip", "w") as kernel:
        for name in KERNEL_MODULES:
            entry = ZipInfo(f"physgauge/{name}")
            kernel.writestr(entry, (SOURCE / name).read_bytes(), compress_type=ZIP_DEFLATED)

    for name, contents in runtime:
        write(output, f"runtime/{name}", contents)
    write(output, "runtime/asset-manifest.json", json.dumps({
        "runtime": RUNTIME_NAME,
        "assets": [
            {"file": name, "bytes": len(payload), "sha256": RUNTIME_PINS[name], "source": runtime_url(name)}
            for name, payload in runtime
        ],
    }, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime-cache", type=Path, help="Local directory with the pinned runtime distribution")
    parser.add_argument("--glass-stylesheet", help="Same-origin shared glass stylesheet path")
    parser.add_argument("--glass-module", help="Same-origin shared glass module path")
    args = parser.parse_args()
    export_studio(args.output, runtime_cache=args.runtime_cache,
                  glass_stylesheet=args.glass_stylesheet, glass_module=args.glass_module)


if __name__ == "__main__":
    main()
