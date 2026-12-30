"""Loopback-only visual interface for PhysGauge calibration evidence."""

from __future__ import annotations

import hashlib
import json
import threading
import webbrowser
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any

from .experiment import SuiteConfig, run_suite

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_PORT = 7871
ASSET_SHA256 = {
    "assets/alvenx-glass-controls.css": "b35fbb866ea1d9a3c32bf8be10361fc3d054d564dab908c4326169cc1b08c282",
    "assets/brand/alvenx-wordmark.svg": "6cc422fb2ed289bee723f1c6e6d19baec63c18d988616eb5b90d8332a30b7b1e",
    # Transparent application icon from foundation/brand/production/favicon.svg
    "assets/brand/alvenx-monogram.svg": "077a6bb9f5519cfa08aa4b48a783533d9d512b2470f7c897843ad1691a93342a",
    "assets/fonts/InstrumentSans-wdth-wght.woff2": "aa72922aafcc0dc18f36ec1d805b0212057dabe8b9d5b8b57f67035aea1b826d",
}
METRICS = ("mse", "ssim_error", "pixel_frechet", "temporal_gradient_mse")
METRIC_LABELS = {
    "mse": "MSE",
    "ssim_error": "SSIM error",
    "pixel_frechet": "Pixel Fréchet",
    "temporal_gradient_mse": "Temporal Δ",
}
RESPONSE_FAMILY = "inelastic"


@dataclass(frozen=True)
class StudioAddress:
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT

    def validate(self) -> None:
        if self.host not in LOOPBACK_HOSTS:
            raise ValueError("Studio is local-only; --host must be a loopback address")
        if not 0 <= self.port <= 65535:
            raise ValueError("--port must be between 0 and 65535")


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _calibration_view(result: dict[str, Any], *, source: str) -> dict[str, Any]:
    summary = result["summary"]
    candidates = summary["candidates"]
    rows: list[dict[str, Any]] = []
    for name, entry in candidates.items():
        if name in {"correct", "random"}:
            continue
        rows.append(
            {
                "name": name,
                "family": entry["family"],
                "violation": entry["expected_violation"],
                "physicsDetection": float(entry["physics_detection_rate"]),
                "lowSensitivity": {
                    metric: float(entry["low_sensitivity_rate"][metric])
                    for metric in METRICS
                },
            }
        )
    response_series: list[dict[str, Any]] = []
    for metric in METRICS:
        points = sorted(
            (
                {
                    "candidate": name,
                    "severity": float(entry["severity"]),
                    "value": float(entry["mean_metrics"][metric]),
                }
                for name, entry in candidates.items()
                if entry["family"] == RESPONSE_FAMILY
            ),
            key=lambda point: point["severity"],
        )
        response_series.append(
            {"metric": metric, "metricLabel": METRIC_LABELS[metric], "points": points}
        )
    return {
        "source": source,
        "protocol": result["protocol_id"],
        "caseCount": int(result["config"]["cases"]),
        "recordCount": int(summary["record_count"]),
        "candidateCount": int(summary["candidate_count"]),
        "oraclesValid": bool(summary["all_oracles_validated"]),
        "violationsDetected": bool(summary["all_expected_violations_detected"]),
        "metricLabels": METRIC_LABELS,
        "severityResponse": {
            "family": RESPONSE_FAMILY,
            "severityLabel": "Injected energy-loss severity",
            "aggregation": f"Mean over {int(result['config']['cases'])} seeded cases",
            "normalization": "Each metric divided by its maximum measured response",
            "series": response_series,
        },
        "rows": rows,
    }


def _learned_study_view(result: dict[str, Any]) -> dict[str, Any]:
    summary = result["summary"]
    decision = summary["decision"]
    seeds: list[dict[str, Any]] = []
    for seed, assessment in decision["seed_assessments"].items():
        candidate = summary["candidates"][f"learned-seed-{seed}"]
        seeds.append(
            {
                "seed": int(seed),
                "classification": assessment["classification"],
                "partialErrorRate": float(assessment["partial_error_rate"]),
                "collisionAccuracy": float(candidate["collision_event_accuracy"]),
                "positionRmse": float(candidate["median_position_rmse"]),
            }
        )
    across = summary["across_model_seeds"]
    return {
        "protocol": result["protocol_id"],
        "outcome": decision["outcome"],
        "classification": decision["consensus_classification"],
        "dryRunValid": bool(decision["dry_run_valid"]),
        "experimentValid": bool(decision["experiment_valid"]),
        "seedCount": int(across["seed_count"]),
        "partialErrorMean": float(across["metrics"]["partial_error_rate"]["mean"]),
        "collisionAccuracyMean": float(
            across["metrics"]["collision_event_accuracy"]["mean"]
        ),
        "seeds": seeds,
    }


def load_committed_evidence(root: Path | None = None) -> dict[str, Any]:
    repo = root or _repository_root()
    v1_path = repo / "docs/evidence/v1.0.0/results.json"
    learned_path = repo / "docs/evidence/r2/results.json"
    if not v1_path.is_file() or not learned_path.is_file():
        return json.loads(
            files("physgauge")
            .joinpath("assets/evidence/studio-v1.json")
            .read_text(encoding="utf-8")
        )
    v1 = json.loads(
        v1_path.read_text(encoding="utf-8")
    )
    learned = json.loads(
        learned_path.read_text(encoding="utf-8")
    )
    return {
        "calibration": _calibration_view(v1, source="Committed v1 evidence"),
        "learnedStudy": _learned_study_view(learned),
    }


def _asset_bytes(relative: str) -> bytes:
    payload = files("physgauge").joinpath(relative).read_bytes()
    if hashlib.sha256(payload).hexdigest() != ASSET_SHA256[relative]:
        raise RuntimeError(f"bundled AlvenX asset failed integrity check: {relative}")
    return payload


def _validated_smoke_config(cases: object, seed: object) -> tuple[int, int]:
    if isinstance(cases, bool) or not isinstance(cases, int) or not 1 <= cases <= 12:
        raise ValueError("cases must be an integer from 1 to 12")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 999_999:
        raise ValueError("seed must be an integer from 0 to 999999")
    return cases, seed


def run_smoke_calibration(*, cases: int = 4, seed: int = 7) -> dict[str, Any]:
    cases, seed = _validated_smoke_config(cases, seed)
    result = run_suite(SuiteConfig(cases=cases, frames=16, seed=seed))
    return _calibration_view(result, source="Fresh local smoke check")


INDEX_HTML = """<!doctype html>
<html lang="en" class="ax-glass-system">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="color-scheme" content="light">
  <meta name="theme-color" content="#EEF6FF">
  <title>PhysGauge · AlvenX</title>
  <link rel="icon" href="/assets/monogram.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/studio.css">
  <link rel="stylesheet" href="/assets/alvenx-glass-controls.css">
  <script src="/studio.js" defer></script>
</head>
<body>
  <div class="page-frame">
    <header class="site-header liquid-surface ax-product-header ax-glass-chrome">
      <button class="brand-link" type="button" data-alvenx-home aria-label="AlvenX — Back to top" data-zh-label="AlvenX — 返回顶部">
        <img class="ax-product-header__wordmark" src="/assets/wordmark.svg" alt="AlvenX">
      </button>
      <nav aria-label="Evidence views" data-zh-label="证据视图" role="tablist">
        <button class="nav-button active ax-glass-nav-item" id="calibration-tab" type="button" role="tab"
          aria-controls="calibration-view" aria-selected="true" data-view="calibration">Calibration</button>
        <button class="nav-button ax-glass-nav-item" id="learned-tab" type="button" role="tab"
          aria-controls="learned-view" aria-selected="false" data-view="learned">Learned-model study</button>
      </nav>
      <details class="view-menu" data-view-menu>
        <summary class="ax-glass-nav-item" aria-label="Choose evidence view">Views <span aria-hidden="true">⌄</span></summary>
        <div class="view-menu__panel ax-glass-menu" aria-label="Evidence views" data-zh-label="证据视图">
          <button class="ax-glass-nav-item" type="button" data-view="calibration" aria-current="true"><span class="ax-glass-nav-label">Calibration</span></button>
          <button class="ax-glass-nav-item" type="button" data-view="learned" aria-current="false"><span class="ax-glass-nav-label">Learned-model study</span></button>
        </div>
      </details>
      <span class="local-badge"><i aria-hidden="true"></i>Studio v1.1.2 · Calibration evidence v1.0.0</span>
    </header>

    <main id="top">
      <section class="hero">
        <div class="hero-copy">
          <h1>Calibrate a metric<br><em>against known violations.</em></h1>
          <p class="lede">Inject known violations into an analytically verified collision world,
            compare visual similarity with state-grounded checks, and expose the cases a metric
            treats as harmless.</p>
          <!-- Browser controls -->
          <div class="hero-actions">
            <button class="liquid-button ax-glass-action" id="run-smoke" type="button">
              <span class="link-label">Run local smoke check</span><span class="link-arrow" aria-hidden="true">↗</span>
            </button>
            <label class="smoke-control" for="smoke-cases"><span data-zh="案例数">Cases</span>
              <select id="smoke-cases" aria-describedby="run-status">
                <option value="2">2</option><option value="4" selected>4</option>
                <option value="8">8</option><option value="12">12</option>
              </select>
            </label>
            <label class="smoke-control seed-control" for="smoke-seed"><span data-zh="种子">Seed</span>
              <input id="smoke-seed" type="number" min="0" max="999999" step="1" value="7"
                inputmode="numeric" aria-describedby="run-status">
            </label>
            <button class="text-button" type="button" data-view="learned"><span class="link-label" data-zh="查看学习动力学记录">Open learned-model study</span></button>
          </div>
          <p class="run-status" id="run-status" role="status" aria-live="polite">
            4 seeded cases · 40 candidate trajectories · in-memory result
          </p>
        </div>
        <aside class="hero-visual" aria-labelledby="response-title">
          <div class="visual-label"><strong id="oracle-status">—</strong></div>
          <div class="response-heading">
            <div><span id="response-family" data-zh="非弹性碰撞">Inelastic collisions</span><h2 id="response-title" data-zh="指标响应与扰动强度">Metric response by severity</h2></div>
            <span id="response-scope">—</span>
          </div>
          <div class="response-plot" id="response-plot" aria-live="polite">
            <p data-zh="正在加载指标响应…">Loading metric response…</p>
          </div>
          <p class="visual-explainer" id="response-caption"></p>
        </aside>
      </section>

      <section class="view-panel active" id="calibration-view" data-panel="calibration"
        role="tabpanel" aria-labelledby="calibration-tab" tabindex="-1">
        <header class="section-heading">
          <h2 data-zh="碰撞校准结果">Collision calibration results</h2>
          <code id="calibration-protocol">loading protocol…</code>
        </header>
        <div class="metric-grid">
          <article><strong id="metric-cases">—</strong><span data-zh="碰撞案例">seeded collision cases</span></article>
          <article><strong id="metric-candidates">—</strong><span data-zh="候选轨迹">candidate trajectories</span></article>
          <article><strong id="metric-records">—</strong><span data-zh="测量记录">measured records</span></article>
          <article><strong id="metric-oracles">—</strong><span data-zh="参考轨迹检查">oracle checks</span></article>
        </div>
        <div class="matrix-wrap">
          <header><h3 data-zh="视觉指标的低灵敏度比例">Visual metric sensitivity</h3><span id="calibration-source">—</span></header>
          <div class="matrix" id="sensitivity-matrix"><p data-zh="正在加载归档证据…">Loading recorded evidence…</p></div>
        </div>
      </section>

      <section class="view-panel" id="learned-view" data-panel="learned"
        role="tabpanel" aria-labelledby="learned-tab" tabindex="-1" hidden>
        <header class="section-heading">
          <h2 data-zh="学习动力学研究">Learned dynamics study</h2>
        </header>
        <div class="study-summary">
          <article class="study-callout">
            <strong id="study-outcome">—</strong>
            <p data-zh="三个预测器的部分误差率均超出预注册目标范围。视觉指标与状态检查的分歧仅作诊断记录。">The three predictors fell outside the preregistered partial-error range. Visual disagreements are reported as diagnostics.</p>
          </article>
          <div class="study-metrics">
            <article><span data-zh="平均部分误差率">Mean partial-error rate</span><strong id="study-error">—</strong></article>
            <article><span data-zh="平均碰撞准确率">Mean collision accuracy</span><strong id="study-collision">—</strong></article>
            <article><span data-zh="训练种子">Training seeds</span><strong id="study-seeds">—</strong></article>
          </div>
        </div>
        <div class="seed-grid" id="seed-grid"></div>
        <details class="protocol-details">
          <summary>Technical protocol identifier</summary>
          <code id="learned-protocol">—</code>
          <p data-zh="R2 是学习动力学研究的预注册阶段。此处展示已归档的结果。"><span>R2 · research milestone:</span> The preregistered learned dynamics study.</p>
        </details>
      </section>
    </main>
    <footer><img src="/assets/monogram.svg" alt=""><span data-zh="PhysGauge · AlvenX 开源项目">PhysGauge · AlvenX open source</span></footer>
  </div>
</body>
</html>
"""


STUDIO_CSS = r"""@font-face{font-family:"Instrument Sans";src:url("/assets/font.woff2") format("woff2");font-style:normal;font-weight:400 700;font-display:swap}
:root{color-scheme:light;--canvas:#eef6ff;--primary:#0b1731;--reading:#334155;--muted:#52647a;--blue:#2563eb;--indigo:#4f46e5;--violet:#7c3aed;--glass:rgb(255 255 255 / 28%);--glass-hover:rgb(255 255 255 / 35%);--edge:rgb(255 255 255 / 68%);--highlight:rgb(255 255 255 / 72%);--ease:cubic-bezier(.22,1,.36,1)}
*{box-sizing:border-box}html{scroll-behavior:smooth;background:var(--canvas)}body{margin:0;min-width:1080px;background:radial-gradient(circle at 12% 2%,#fff 0,transparent 35%),radial-gradient(circle at 90% 11%,rgb(147 197 253 / 42%),transparent 33%),linear-gradient(145deg,#fbfdff 0%,#f1f7ff 49%,#e7f1ff 100%);color:var(--primary);font-family:"Instrument Sans",Arial,sans-serif;text-rendering:optimizeLegibility}.page-frame{width:min(100%,1480px);margin:auto;padding:clamp(18px,3vw,44px) clamp(18px,5vw,74px) 30px}.site-header{position:fixed;z-index:100;top:14px;left:50%;display:flex;width:calc(min(100%,1480px) - 2 * clamp(18px,5vw,74px));min-height:70px;align-items:center;gap:28px;padding:12px 18px 12px 22px;border-radius:26px;transform:translateX(-50%)}.liquid-surface{border:1px solid var(--edge);background:rgb(255 255 255 / 26%);box-shadow:inset 0 1px 0 var(--highlight),inset 0 -1px 0 rgb(79 70 229 / 6%),0 24px 72px rgb(71 105 148 / 12%);-webkit-backdrop-filter:blur(18px) saturate(148%);backdrop-filter:blur(18px) saturate(148%)}.brand-link{display:flex;width:160px;margin:0;padding:0;border:0;border-radius:12px;-webkit-appearance:none;appearance:none;background:transparent;color:inherit;font:inherit;cursor:pointer}.brand-link img{display:block;width:100%;height:auto}.site-header nav{display:flex;gap:5px;margin-left:auto;padding:0;border-radius:999px;background:rgb(255 255 255 / 28%)}.nav-button{padding:9px 13px;border:0;border-radius:999px;background:transparent;color:var(--muted);font:620 .73rem/1 "Instrument Sans";letter-spacing:.07em;text-transform:uppercase;cursor:pointer;transition:300ms var(--ease)}.nav-button.active,.nav-button:hover{background:rgb(255 255 255 / 72%);color:var(--primary);box-shadow:0 8px 20px rgb(71 105 148 / 8%)}.local-badge{display:flex;align-items:center;gap:8px;padding:9px 12px;border-radius:999px;background:rgb(255 255 255 / 42%);color:var(--muted);font-size:.74rem;font-weight:620}.local-badge i{width:7px;height:7px;border-radius:50%;background:var(--blue);box-shadow:0 0 12px rgb(37 99 235 / 35%)}.hero{display:grid;min-height:min(760px,calc(100vh - 104px));grid-template-columns:minmax(0,1.35fr) minmax(340px,.65fr);align-items:center;gap:clamp(50px,7vw,110px);padding:clamp(80px,11vh,140px) 0}.eyebrow{margin:0 0 24px;color:var(--muted);font-size:.76rem;font-weight:650;letter-spacing:.13em;text-transform:uppercase}.hero .eyebrow{display:flex;align-items:center;gap:10px}.hero .eyebrow span{width:7px;height:7px;border-radius:50%;background:var(--blue)}h1,h2,h3,p{font-variation-settings:"wdth" 100}.hero h1{margin:0;font-size:clamp(3.3rem,6.7vw,7rem);font-weight:570;letter-spacing:-.04em;line-height:.95}.hero h1 em{display:block;margin-top:.14em;background:linear-gradient(100deg,var(--blue),var(--indigo) 48%,var(--violet));background-clip:text;-webkit-background-clip:text;color:transparent;font-style:normal}.lede{max-width:700px;margin:36px 0 0;color:var(--reading);font-size:clamp(1.02rem,1.45vw,1.25rem);line-height:1.7}.hero-actions{display:flex;align-items:center;flex-wrap:wrap;gap:24px;margin-top:40px}.liquid-button{position:relative;display:inline-flex;min-height:58px;align-items:center;gap:14px;padding:0 25px 0 27px;overflow:hidden;border:1px solid var(--edge);border-radius:999px;outline:0;background-color:var(--glass);background-image:radial-gradient(circle at 24% -12%,rgb(255 255 255 / 76%),transparent 43%),linear-gradient(118deg,rgb(255 255 255 / 18%),transparent 58%,rgb(255 255 255 / 12%));box-shadow:inset 0 1px 0 var(--highlight),inset 0 -1px 0 rgb(79 70 229 / 8%),0 24px 72px rgb(71 105 148 / 14%);-webkit-backdrop-filter:blur(24px) saturate(148%);backdrop-filter:blur(24px) saturate(148%);color:var(--primary);font:620 .98rem/1 "Instrument Sans";cursor:pointer;transition:420ms var(--ease)}.liquid-button::before{content:"";position:absolute;inset:-2px auto -2px -45%;width:40%;background:linear-gradient(105deg,transparent 22%,rgb(255 255 255 / 58%) 49%,transparent 70%);transform:skewX(-16deg);transition:transform 620ms var(--ease)}.liquid-button:hover{border-color:rgb(255 255 255 / 84%);background-color:var(--glass-hover);transform:translateY(-3px);box-shadow:inset 0 1px 0 rgb(255 255 255 / 80%),0 30px 80px rgb(71 105 148 / 17%)}.liquid-button:hover::before{transform:translateX(380%) skewX(-16deg)}.liquid-button:active{transform:translateY(-1px) scale(.985)}.liquid-button:focus-visible,.text-button:focus-visible,.nav-button:focus-visible,.brand-link:focus-visible,a:focus-visible{outline:3px solid rgb(37 99 235 / 45%);outline-offset:4px}.liquid-button:disabled{cursor:wait;opacity:.62;transform:none}.text-button{border:0;background:transparent;color:var(--reading);font:600 .98rem "Instrument Sans";cursor:pointer}.run-status{min-height:1.5em;margin:18px 0 0;color:var(--muted);font-size:.82rem}.hero-visual{padding:30px;border:1px solid rgb(255 255 255 / 82%);border-radius:32px;background:rgb(255 255 255 / 48%);box-shadow:inset 0 1px 0 #fff,0 30px 90px rgb(71 105 148 / 12%)}.visual-label{display:flex;justify-content:space-between;color:var(--muted);font-size:.72rem;font-weight:650;letter-spacing:.1em}.visual-label strong{padding:7px 10px;border-radius:999px;background:rgb(147 197 253 / 28%);color:var(--blue);letter-spacing:0}.collision-field{position:relative;min-height:260px;margin:24px 0;overflow:hidden;border-radius:20px;background:linear-gradient(145deg,rgb(255 255 255 / 45%),rgb(147 197 253 / 20%))}.track{position:absolute;top:50%;height:1px;background:rgb(79 70 229 / 18%);transform-origin:center}.track.one{left:8%;width:84%;transform:rotate(20deg)}.track.two{left:9%;width:82%;transform:rotate(-20deg)}.disc{position:absolute;top:50%;width:74px;aspect-ratio:1;border-radius:50%;transform:translateY(-50%)}.disc.blue{left:19%;background:radial-gradient(circle at 28% 22%,#93c5fd,var(--blue) 62%,var(--indigo));box-shadow:0 18px 40px rgb(37 99 235 / 22%)}.disc.violet{right:19%;background:radial-gradient(circle at 28% 22%,#a78bfa,var(--violet) 68%,#6d28d9);box-shadow:0 18px 40px rgb(124 58 237 / 22%)}.contact{position:absolute;top:50%;left:50%;width:17px;height:17px;border:2px solid rgb(79 70 229 / 35%);border-radius:50%;transform:translate(-50%,-50%);box-shadow:0 0 28px rgb(79 70 229 / 28%)}.visual-scale{display:flex;align-items:center;gap:12px;color:var(--muted);font-size:.7rem}.visual-scale i{height:2px;flex:1;background:linear-gradient(90deg,var(--blue),var(--violet))}.view-panel{padding:clamp(70px,9vw,126px) 0}.view-panel[hidden]{display:none}.section-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:30px;margin-bottom:38px}.section-heading .eyebrow{margin-bottom:12px}.section-heading h2{max-width:790px;margin:0;font-size:clamp(2.1rem,4.2vw,4.5rem);font-weight:560;letter-spacing:-.035em;line-height:1.02}.section-heading code{max-width:360px;padding:9px 12px;border-radius:10px;background:rgb(255 255 255 / 42%);color:var(--muted);font-size:.72rem;overflow-wrap:anywhere}.metric-grid{display:grid;grid-template-columns:repeat(4,1fr);border-top:1px solid rgb(71 105 148 / 18%);border-bottom:1px solid rgb(71 105 148 / 18%)}.metric-grid article{min-height:165px;padding:30px 26px;border-right:1px solid rgb(71 105 148 / 18%)}.metric-grid article:last-child{border:0}.metric-grid strong{display:block;font-size:clamp(2.5rem,4vw,4.3rem);font-weight:560;letter-spacing:-.04em}.metric-grid span{color:var(--muted);font-size:.88rem}.matrix-wrap{margin-top:80px;padding:clamp(22px,3vw,38px);border:1px solid rgb(255 255 255 / 78%);border-radius:28px;background:rgb(255 255 255 / 46%);box-shadow:inset 0 1px 0 #fff,0 16px 48px rgb(71 105 148 / 8%);overflow:hidden}.matrix-wrap>header{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:28px}.matrix-wrap .eyebrow{margin-bottom:8px}.matrix-wrap h3{margin:0;font-size:clamp(1.35rem,2.3vw,2.1rem);font-weight:570}.matrix-wrap>header>span{color:var(--muted);font-size:.76rem}.matrix{display:grid;grid-template-columns:minmax(175px,1.35fr) repeat(5,minmax(90px,1fr));overflow:auto}.matrix-cell{min-height:58px;padding:14px 12px;border-top:1px solid rgb(71 105 148 / 12%);display:flex;align-items:center}.matrix-cell.heading{min-height:44px;border:0;color:var(--muted);font-size:.69rem;font-weight:650;letter-spacing:.06em;text-transform:uppercase}.matrix-cell.name{font-size:.78rem;font-weight:620}.matrix-cell.value{justify-content:center;margin:4px;border:0;border-radius:12px;background:rgb(124 58 237 / var(--matrix-alpha));font-size:.78rem;font-weight:650}.outcome-pill{padding:9px 12px;border-radius:999px;background:#ede9fe;color:#6d28d9;font-size:.76rem;font-weight:650}.study-summary{display:grid;grid-template-columns:1.2fr .8fr;gap:18px}.study-callout,.study-metrics article,.seed-card{border:1px solid rgb(255 255 255 / 78%);background:rgb(255 255 255 / 46%);box-shadow:inset 0 1px 0 #fff,0 16px 48px rgb(71 105 148 / 8%)}.study-callout{padding:clamp(28px,4vw,54px);border-radius:28px}.study-callout>span{color:#6d28d9;font-size:.72rem;font-weight:700;letter-spacing:.1em}.study-callout>strong{display:block;margin-top:20px;font-size:clamp(2.5rem,5vw,5.5rem);font-weight:560;letter-spacing:-.045em}.study-callout p{max-width:690px;margin:28px 0 0;color:var(--reading);line-height:1.7}.study-metrics{display:grid;gap:12px}.study-metrics article{display:flex;align-items:center;justify-content:space-between;padding:24px;border-radius:20px}.study-metrics span{max-width:130px;color:var(--muted);font-size:.8rem}.study-metrics strong{font-size:1.7rem;font-weight:570}.seed-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-top:18px}.seed-card{padding:24px;border-radius:22px}.seed-card>span{color:var(--muted);font-size:.72rem;font-weight:650;letter-spacing:.08em}.seed-card h3{margin:36px 0 22px;font-size:1.5rem}.seed-facts{display:grid;gap:10px}.seed-facts div{display:flex;justify-content:space-between;padding-top:10px;border-top:1px solid rgb(71 105 148 / 12%);color:var(--muted);font-size:.76rem}.seed-facts strong{color:var(--primary)}.protocol-details{margin-top:22px;padding:20px 24px;border-radius:20px;background:rgb(255 255 255 / 40%);color:var(--reading)}.protocol-details summary{cursor:pointer;font-weight:620}.protocol-details code{display:block;margin-top:16px;overflow-wrap:anywhere}.protocol-details p{max-width:800px;line-height:1.65}footer{display:flex;align-items:center;gap:14px;padding:24px 0;color:var(--muted);font-size:.78rem}footer img{width:34px;height:34px;border-radius:9px}
body{line-height:1.62}.hero h1{overflow:visible;line-height:1.02}.hero h1 em{margin-top:.12em;padding-bottom:.08em}.hero-actions{gap:18px}.smoke-control{display:grid;gap:5px;color:var(--muted);font-size:.72rem;font-weight:620}.smoke-control select,.smoke-control input{min-height:44px;padding:0 12px;border:1px solid rgb(71 105 148 / 18%);border-radius:14px;background:rgb(255 255 255 / 68%);color:var(--primary);font:600 .86rem/1.55 "Instrument Sans",sans-serif}.smoke-control select{min-width:82px}.smoke-control input{width:104px}.smoke-control select:focus-visible,.smoke-control input:focus-visible{outline:3px solid rgb(37 99 235 / 45%);outline-offset:3px}.view-panel{scroll-margin-top:112px;opacity:1;transform:translateY(0);transition:opacity 420ms var(--ease),transform 420ms var(--ease)}.view-panel.view-enter{opacity:0;transform:translateY(14px)}.metric-grid{border:1px solid rgb(71 105 148 / 18%)}.metric-grid article:last-child{border-right:0}
.matrix-cell.value.v0{--matrix-alpha:0%}.matrix-cell.value.v1{--matrix-alpha:1.6%}.matrix-cell.value.v2{--matrix-alpha:3.2%}.matrix-cell.value.v3{--matrix-alpha:4.8%}.matrix-cell.value.v4{--matrix-alpha:6.4%}.matrix-cell.value.v5{--matrix-alpha:8%}.matrix-cell.value.v6{--matrix-alpha:9.6%}.matrix-cell.value.v7{--matrix-alpha:11.2%}.matrix-cell.value.v8{--matrix-alpha:12.8%}.matrix-cell.value.v9{--matrix-alpha:14.4%}.matrix-cell.value.v10{--matrix-alpha:16%}
body{background:radial-gradient(circle at 12% 5%,rgb(147 197 253 / 42%),transparent 34%),radial-gradient(circle at 84% 7%,rgb(167 139 250 / 28%),transparent 36%),radial-gradient(circle at 68% 88%,rgb(79 70 229 / 14%),transparent 38%),linear-gradient(145deg,#fbfdff 0%,#f1f7ff 49%,#e7f1ff 100%);background-attachment:fixed}
body{min-width:0}.brand-link{min-height:44px;align-items:center;flex:0 0 auto}.nav-button{min-height:44px;transition:background-color 300ms var(--ease),color 300ms var(--ease),box-shadow 300ms var(--ease)}.view-menu{position:relative;display:none;margin-left:auto}.view-menu summary{display:flex;min-width:64px;min-height:44px;align-items:center;justify-content:center;gap:5px;padding:0 10px;border:1px solid transparent;border-radius:999px;background:transparent;color:var(--muted);font:620 .7rem/1 "Instrument Sans";letter-spacing:.05em;text-transform:uppercase;cursor:pointer;list-style:none;transition:background-color 300ms var(--ease),border-color 300ms var(--ease),color 300ms var(--ease)}.view-menu summary::-webkit-details-marker{display:none}.view-menu summary:hover,.view-menu[open] summary{border-color:rgb(255 255 255 / 82%);background:rgb(255 255 255 / 35%);color:var(--primary)}.view-menu summary:focus-visible,.view-menu__panel button:focus-visible{outline:3px solid rgb(37 99 235 / 45%);outline-offset:4px}.view-menu__panel{position:absolute;top:calc(100% + 12px);right:0;display:grid;min-width:210px;gap:4px;padding:6px;border:1px solid var(--edge);border-radius:18px;background:rgb(251 253 255 / 92%);box-shadow:inset 0 1px 0 var(--highlight),0 18px 50px rgb(71 105 148 / 16%);-webkit-backdrop-filter:blur(18px) saturate(148%);backdrop-filter:blur(18px) saturate(148%)}.view-menu__panel button{min-height:44px;padding:9px 12px;border:1px solid transparent;border-radius:12px;background:transparent;color:var(--muted);font:620 .76rem/1.2 "Instrument Sans";text-align:left;cursor:pointer}.view-menu__panel button:hover{border-color:rgb(255 255 255 / 82%);background:rgb(255 255 255 / 35%);color:var(--primary)}.view-menu__panel button[aria-current="true"]{background:rgb(255 255 255 / 72%);color:var(--primary)}.liquid-button{transition:transform 420ms var(--ease),border-color 420ms var(--ease),background-color 420ms var(--ease),box-shadow 420ms var(--ease)}.liquid-button,.text-button{text-decoration:none}.text-button{display:inline-flex;min-height:44px;align-items:center;gap:.35em;padding:8px 4px}.text-button .link-label{text-decoration:underline;text-underline-offset:.14em}.link-arrow{display:inline-block;flex:0 0 auto;text-decoration:none}.liquid-button .link-arrow{font-weight:700}.liquid-button:focus-visible,.text-button:focus-visible,.nav-button:focus-visible,.brand-link:focus-visible,a:focus-visible{outline:3px solid rgb(37 99 235 / 45%)!important;outline-offset:4px!important}.hero-visual{min-width:0}.response-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin:28px 0 14px}.response-heading span{color:var(--muted);font-size:.72rem}.response-heading h2{margin:4px 0 0;font-size:clamp(1.45rem,2.4vw,2.25rem);font-weight:570;letter-spacing:-.025em}.response-plot{min-height:270px;padding:12px;border-radius:20px;background:linear-gradient(145deg,rgb(255 255 255 / 45%),rgb(147 197 253 / 20%));color:var(--muted)}.response-plot svg{display:block;width:100%;height:auto;overflow:visible}.response-grid{stroke:rgb(71 105 148 / 15%);stroke-width:1}.response-axis{stroke:rgb(71 105 148 / 32%);stroke-width:1.2}.response-line{fill:none;stroke:var(--violet);stroke-width:4;stroke-linecap:round;stroke-linejoin:round}.response-dot{fill:white;stroke:var(--violet);stroke-width:4}.response-value{fill:var(--primary);font:650 12px "Instrument Sans"}.response-tick{fill:var(--muted);font:600 11px "Instrument Sans"}.response-points{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:12px}.response-points span{display:grid;gap:2px;padding:8px 10px;border-radius:12px;background:rgb(255 255 255 / 52%);color:var(--muted);font-size:.68rem;overflow-wrap:anywhere}.response-points strong{color:var(--primary);font-size:.78rem}.visual-explainer{margin:18px 0 0;color:var(--reading);font-size:.82rem;line-height:1.55}
.response-line.s0{stroke:#2563eb}.response-line.s1{stroke:#4f46e5;stroke-dasharray:24 12}.response-line.s2{stroke:#7c3aed;stroke-dasharray:4 12}.response-line.s3{stroke:#3b82f6;stroke-dasharray:24 12 4 12}.response-dot.s0{stroke:#2563eb}.response-dot.s1{stroke:#4f46e5}.response-dot.s2{stroke:#7c3aed}.response-dot.s3{stroke:#3b82f6}.response-points{grid-template-columns:repeat(2,minmax(0,1fr))}.response-points strong{display:flex;align-items:center;gap:7px}.response-points strong i{width:18px;height:3px;border-radius:999px;background:#2563eb}.response-points strong i.s1{background:#4f46e5}.response-points strong i.s2{background:#7c3aed}.response-points strong i.s3{background:#3b82f6}.response-points small{color:var(--muted);font-size:.62rem;line-height:1.45}
@media(min-width:1101px){.hero{grid-template-columns:minmax(0,1.3fr) minmax(400px,.7fr);gap:clamp(40px,5vw,76px)}}
@media(max-width:1100px){.local-badge{display:none}.hero{min-height:auto;grid-template-columns:minmax(0,1fr);gap:44px;padding:140px 0 72px}.hero-copy{max-width:880px}.hero-visual{width:100%}.metric-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.metric-grid article:nth-child(2){border-right:0}.study-summary{grid-template-columns:1fr}.section-heading,.matrix-wrap>header{align-items:flex-start;flex-direction:column}.section-heading code{max-width:100%}}
@media(max-width:760px){.site-header nav{display:none}.view-menu{display:block}.hero h1{font-size:clamp(2.7rem,12vw,4.7rem)}.metric-grid,.seed-grid{grid-template-columns:1fr}.metric-grid article{border-right:0;border-bottom:1px solid rgb(71 105 148 / 18%)}.metric-grid article:last-child{border-bottom:0}.response-heading{align-items:flex-start;flex-direction:column}.response-points{grid-template-columns:1fr}.matrix-wrap{overflow-x:auto}}
@media(max-width:360px){.site-header{gap:16px}.view-menu summary{min-width:44px;padding-inline:6px}.view-menu summary span{display:none}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}.liquid-button,.liquid-button::before,.nav-button,.view-menu summary{transition:none}}

.liquid-button.ax-glass-action{overflow:visible;border-radius:var(--ax-glass-corner,16px)}
.liquid-button.ax-glass-action::before{width:auto;transform:none}

/* BEGIN AlvenX cubic surface contours */
:is(.ax-product-header, .ax-cubic-surface, #alvenx-header,
    .ax-cubic-fields :is(select, textarea, input:not([type=range], [type=file], [type=checkbox], [type=radio]))) {
  --ax-cubic-r: var(--ax-corner-size, 26px);
  --ax-cubic-unit-a: .18;
  --ax-cubic-unit-b: .28;
  --ax-cubic-unit-c: .54;
  --ax-cubic-unit-d: .64;
  --ax-cubic-unit-e: .82;
  --ax-cubic-a: calc(var(--ax-cubic-unit-a) * var(--ax-cubic-r));
  --ax-cubic-b: calc(var(--ax-cubic-unit-b) * var(--ax-cubic-r));
  --ax-cubic-c: calc(var(--ax-cubic-unit-c) * var(--ax-cubic-r));
  --ax-cubic-d: calc(var(--ax-cubic-unit-d) * var(--ax-cubic-r));
  --ax-cubic-e: calc(var(--ax-cubic-unit-e) * var(--ax-cubic-r));
  --ax-surface-curve:
    hline to calc(100% - var(--ax-cubic-r)),
    curve by var(--ax-cubic-e) var(--ax-cubic-a) with var(--ax-cubic-b) 0 / var(--ax-cubic-d) 0,
    curve by var(--ax-cubic-a) var(--ax-cubic-e) with var(--ax-cubic-a) var(--ax-cubic-a) / var(--ax-cubic-a) var(--ax-cubic-c),
    vline to calc(100% - var(--ax-cubic-r)),
    curve by calc(-1 * var(--ax-cubic-a)) var(--ax-cubic-e) with 0 var(--ax-cubic-b) / 0 var(--ax-cubic-d),
    curve by calc(-1 * var(--ax-cubic-e)) var(--ax-cubic-a) with calc(-1 * var(--ax-cubic-a)) var(--ax-cubic-a) / calc(-1 * var(--ax-cubic-c)) var(--ax-cubic-a),
    hline to var(--ax-cubic-r),
    curve by calc(-1 * var(--ax-cubic-e)) calc(-1 * var(--ax-cubic-a)) with calc(-1 * var(--ax-cubic-b)) 0 / calc(-1 * var(--ax-cubic-d)) 0,
    curve by calc(-1 * var(--ax-cubic-a)) calc(-1 * var(--ax-cubic-e)) with calc(-1 * var(--ax-cubic-a)) calc(-1 * var(--ax-cubic-a)) / calc(-1 * var(--ax-cubic-a)) calc(-1 * var(--ax-cubic-c)),
    vline to var(--ax-cubic-r),
    curve by var(--ax-cubic-a) calc(-1 * var(--ax-cubic-e)) with 0 calc(-1 * var(--ax-cubic-b)) / 0 calc(-1 * var(--ax-cubic-d)),
    curve by var(--ax-cubic-e) calc(-1 * var(--ax-cubic-a)) with var(--ax-cubic-a) calc(-1 * var(--ax-cubic-a)) / var(--ax-cubic-c) calc(-1 * var(--ax-cubic-a)),
    close;
  --ax-surface-cubic: shape(from var(--ax-cubic-r) 0, var(--ax-surface-curve));
}

:is(.ax-product-header, #alvenx-header) {
  --ax-cubic-r: 30.4px;
  --ax-cubic-unit-a: .24;
  --ax-cubic-unit-b: .04;
  --ax-cubic-unit-c: .72;
  --ax-cubic-unit-d: .52;
  --ax-cubic-unit-e: .76;
}

@supports (clip-path: shape(evenodd from 0 0, hline to 100%, close)) and
    ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  @media (forced-colors: none) {
    :is(.ax-product-header, #alvenx-header) {
      border-color: transparent;
      background-color: transparent;
      box-shadow: 0 24px 72px rgb(71 105 148 / 12%);
      -webkit-backdrop-filter: none;
      backdrop-filter: none;
    }

    :is(.ax-product-header, #alvenx-header)::before,
    :is(.ax-product-header, #alvenx-header)::after {
      position: absolute;
      z-index: -1;
      inset: -1px;
      pointer-events: none;
      content: "";
    }

    :is(.ax-product-header, #alvenx-header)::before {
      background-color: var(--ax-product-header-fill, rgb(255 255 255 / 26%));
      box-shadow: inset 0 1.75px 2.5px rgb(255 255 255 / 14%),
        inset 0 -1.5px 3px rgb(79 70 229 / 7.5%);
      -webkit-backdrop-filter: blur(18px) saturate(148%);
      backdrop-filter: blur(18px) saturate(148%);
      clip-path: var(--ax-surface-cubic);
    }

    :is(.ax-product-header, #alvenx-header)::after {
      /* The inner copy has the same profile, inset one CSS pixel along the straight sides. */
      --ax-rim-r: calc(var(--ax-cubic-r) - 1px);
      --ax-rim-a: calc(var(--ax-cubic-unit-a) * var(--ax-rim-r));
      --ax-rim-b: calc(var(--ax-cubic-unit-b) * var(--ax-rim-r));
      --ax-rim-c: calc(var(--ax-cubic-unit-c) * var(--ax-rim-r));
      --ax-rim-d: calc(var(--ax-cubic-unit-d) * var(--ax-rim-r));
      --ax-rim-e: calc(var(--ax-cubic-unit-e) * var(--ax-rim-r));
      background: linear-gradient(
        rgb(255 255 255 / 62.5%), transparent 26%,
        transparent 74%, rgb(79 70 229 / 18%)
      ), rgb(255 255 255 / 68%);
      clip-path: shape(evenodd from var(--ax-cubic-r) 0, var(--ax-surface-curve),
        move to var(--ax-cubic-r) 1px,
        hline to calc(100% - var(--ax-cubic-r)),
        curve by var(--ax-rim-e) var(--ax-rim-a) with var(--ax-rim-b) 0 / var(--ax-rim-d) 0,
        curve by var(--ax-rim-a) var(--ax-rim-e) with var(--ax-rim-a) var(--ax-rim-a) / var(--ax-rim-a) var(--ax-rim-c),
        vline to calc(100% - var(--ax-cubic-r)),
        curve by calc(-1 * var(--ax-rim-a)) var(--ax-rim-e) with 0 var(--ax-rim-b) / 0 var(--ax-rim-d),
        curve by calc(-1 * var(--ax-rim-e)) var(--ax-rim-a) with calc(-1 * var(--ax-rim-a)) var(--ax-rim-a) / calc(-1 * var(--ax-rim-c)) var(--ax-rim-a),
        hline to var(--ax-cubic-r),
        curve by calc(-1 * var(--ax-rim-e)) calc(-1 * var(--ax-rim-a)) with calc(-1 * var(--ax-rim-b)) 0 / calc(-1 * var(--ax-rim-d)) 0,
        curve by calc(-1 * var(--ax-rim-a)) calc(-1 * var(--ax-rim-e)) with calc(-1 * var(--ax-rim-a)) calc(-1 * var(--ax-rim-a)) / calc(-1 * var(--ax-rim-a)) calc(-1 * var(--ax-rim-c)),
        vline to var(--ax-cubic-r),
        curve by var(--ax-rim-a) calc(-1 * var(--ax-rim-e)) with 0 calc(-1 * var(--ax-rim-b)) / 0 calc(-1 * var(--ax-rim-d)),
        curve by var(--ax-rim-e) calc(-1 * var(--ax-rim-a)) with var(--ax-rim-a) calc(-1 * var(--ax-rim-a)) / var(--ax-rim-c) calc(-1 * var(--ax-rim-a)),
        close
      );
    }
  }

  @media (forced-colors: none) and (prefers-contrast: more) {
    :is(.ax-product-header, #alvenx-header)::before { background-color: rgb(248 251 255 / 78%); }
    :is(.ax-product-header, #alvenx-header)::after { background: rgb(15 23 42 / 42%); }
  }
}
/* END AlvenX cubic surface contours */
"""


STUDIO_JS = r"""const $=s=>document.querySelector(s),$$=s=>document.querySelectorAll(s),pct=v=>`${Math.round(v*100)}%`;
const tr=(en,zh)=>document.documentElement.lang==='zh-CN'?zh:en;
const metricNames={'MSE':'均方误差','SSIM error':'SSIM 误差','Pixel Fréchet':'像素 Fréchet 距离','Temporal Δ':'时序梯度均方误差'};
const metricLabel=label=>tr(label,metricNames[label]||label);
let shownCalibration, shownStudy, freshCalibration=false, evidenceUnavailable=false;
let statusCopy=()=>tr('Choose cases and a seed to run a calibration.','选择案例数和种子后运行校准。');
function setStatus(copy){
  statusCopy=copy;
  $('#run-status').textContent=copy();
}
function backToTop(){if(window.scrollY===0)return;window.scrollTo({top:0,left:window.scrollX,behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});}
function show(name,{scroll=true,updateHash=true}={}){const target=$(`#${name}-view`);if(!target)return;$$('[data-panel]').forEach(panel=>{const active=panel===target;panel.hidden=!active;panel.classList.toggle('active',active);if(active){panel.classList.add('view-enter');requestAnimationFrame(()=>requestAnimationFrame(()=>panel.classList.remove('view-enter')));}});$$('[data-view]').forEach(button=>{const active=button.dataset.view===name;if(button.matches('[role="tab"]')){button.classList.toggle('active',active);button.setAttribute('aria-selected',String(active));}else{button.setAttribute('aria-current',String(active));}});$('[data-view-menu]').removeAttribute('open');if(updateHash)history.replaceState(null,'',`#${name}-view`);if(scroll)target.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});}
function valueCell(v){const band=Math.max(0,Math.min(10,Math.round(v*10)));return `<div class="matrix-cell value v${band}">${pct(v)}</div>`;}
function renderResponse(r){const raw=v=>v<.001?v.toExponential(2):v.toFixed(4),ordered=r.series.map(s=>({...s,points:[...s.points].sort((a,b)=>a.severity-b.severity)})),maxSeverity=Math.max(...ordered[0].points.map(p=>p.severity)),series=ordered.map((s,i)=>{const maxValue=Math.max(...s.points.map(p=>p.value)),coords=s.points.map(p=>({x:48+(p.severity/maxSeverity)*270,y:166-(p.value/maxValue)*116,...p})),line=coords.map(p=>`${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '),dots=coords.map(p=>`<circle class="response-dot s${i}" cx="${p.x}" cy="${p.y}" r="5"><title>${metricLabel(s.metricLabel)} · ${pct(p.severity)} ${tr('severity','扰动强度')} · ${raw(p.value)}</title></circle>`).join('');return {markup:`<polyline class="response-line s${i}" points="${line}"></polyline>${dots}`,legend:`<span><strong><i class="s${i}"></i>${metricLabel(s.metricLabel)}</strong><small>${s.points.map(p=>`${pct(p.severity)} ${raw(p.value)}`).join(' · ')}</small></span>`};}),ticks=ordered[0].points.map(p=>`<text class="response-tick" x="${48+(p.severity/maxSeverity)*270}" y="190" text-anchor="middle">${pct(p.severity)}</text>`).join('');$('#response-plot').innerHTML=`<svg viewBox="0 0 360 210" role="img" aria-label="${tr('Four normalized metric response curves','四条归一化指标响应曲线')}"><line class="response-grid" x1="48" y1="50" x2="326" y2="50"></line><line class="response-grid" x1="48" y1="108" x2="326" y2="108"></line><line class="response-axis" x1="48" y1="166" x2="326" y2="166"></line><line class="response-axis" x1="48" y1="40" x2="48" y2="166"></line><text class="response-tick" x="39" y="54" text-anchor="end">100%</text><text class="response-tick" x="39" y="112" text-anchor="end">50%</text><text class="response-tick" x="39" y="170" text-anchor="end">0</text>${series.map(s=>s.markup).join('')}${ticks}<text class="response-tick" x="187" y="207" text-anchor="middle">${tr(r.severityLabel,'扰动强度')}</text></svg><div class="response-points">${series.map(s=>s.legend).join('')}</div>`;$('#response-family').textContent=tr(r.family+' collisions','非弹性碰撞');
$('#response-title').textContent=tr('Metric response by severity','指标响应与扰动强度');
$('#response-scope').textContent=tr(r.series.length+' metrics · '+r.aggregation,r.series.length+' 项指标');
$('#response-caption').textContent=tr('Each metric is divided by its own observed maximum. Lines connect the measured levels.','各指标按自身观测最大值归一化。折线连接实际测量点。');}
function renderCalibration(data, fresh=false){
  if(!data?.severityResponse?.series?.length || !data.metricLabels || !Array.isArray(data.rows))
    throw new Error('Calibration evidence is incomplete');
  const valid=data.oraclesValid&&data.violationsDetected;
  $('#metric-cases').textContent=data.caseCount;
  $('#metric-candidates').textContent=data.candidateCount;
  $('#metric-records').textContent=data.recordCount;
  $('#metric-oracles').textContent=valid?'100%':tr('Check failed','检查未通过');
  $('#oracle-status').textContent=valid
    ? fresh ? tr('Fresh checks passed','本次检查通过') : tr('Recorded checks passed','归档检查通过')
    : tr('Check failed','检查未通过');
  $('#calibration-protocol').textContent=data.protocol;
  $('#calibration-source').textContent=fresh
    ? tr('Computed in this session','本次会话实算')
    : tr('Recorded calibration · v1.0.0','归档校准 · v1.0.0');
  renderResponse(data.severityResponse);
  const headers=[tr('Candidate','候选轨迹'),tr('State check caught','状态检查检出'),...Object.values(data.metricLabels).map(metricLabel)];
  let html=headers.map(h=>`<div class="matrix-cell heading">${h}</div>`).join('');
  for(const row of data.rows){
    html+=`<div class="matrix-cell name" lang="en">${row.name}</div>${valueCell(row.physicsDetection)}`;
    for(const key of Object.keys(data.metricLabels)) html+=valueCell(row.lowSensitivity[key]);
  }
  $('#sensitivity-matrix').innerHTML=html;
  shownCalibration=data;
  freshCalibration=fresh;
}

function renderStudy(data){
  if(!Array.isArray(data?.seeds)) throw new Error('Learned dynamics evidence is incomplete');
  $('#study-outcome').textContent=data.outcome==='inconclusive-model'
    ? tr('Inconclusive','尚无定论') : tr('Review result','查看结果');
  $('#study-error').textContent=pct(data.partialErrorMean);
  $('#study-collision').textContent=pct(data.collisionAccuracyMean);
  $('#study-seeds').textContent=data.seedCount;
  $('#learned-protocol').textContent=data.protocol;
  $('#seed-grid').innerHTML=data.seeds.map(seed=>`<article class="seed-card">
    <h3>${tr('Seed','种子')} ${seed.seed}</h3>
    <p>${seed.classification==='too-weak' ? tr('Below the capability threshold','未达到能力门槛') : seed.classification}</p>
    <div class="seed-facts">
      <div><span>${tr('Partial-error rate','部分误差率')}</span><strong>${pct(seed.partialErrorRate)}</strong></div>
      <div><span>${tr('Collision accuracy','碰撞准确率')}</span><strong>${pct(seed.collisionAccuracy)}</strong></div>
      <div><span>${tr('Median position RMSE','位置均方根误差中位数')}</span><strong>${seed.positionRmse.toFixed(4)}</strong></div>
    </div></article>`).join('');
  shownStudy=data;
}

function showUnavailableEvidence(){
  const missing=tr('Recorded evidence could not load.','无法加载归档证据。');
  if(!shownCalibration) {
    for(const id of ['metric-cases','metric-candidates','metric-records','metric-oracles','oracle-status','calibration-source','calibration-protocol'])
      $(`#${id}`).textContent='—';
    $('#sensitivity-matrix').textContent=missing;
    $('#response-plot').textContent=missing;
  }
  if(!shownStudy) $('#study-outcome').textContent=missing;
}

async function load(){
  const response=await fetch('/api/evidence');
  if(!response.ok)throw new Error('Evidence unavailable');
  const data=await response.json();
  if(!shownCalibration) renderCalibration(data.calibration);
  renderStudy(data.learnedStudy);
}

function runtimeCopy(phase,cases){
  switch(phase){
    case 'loading-runtime': return tr('Loading the browser engine…','正在加载浏览器运行时…');
    case 'loading-packages': return tr('Loading numerical and image libraries…','正在加载数值与图像库…');
    case 'loading-source': return tr('Loading the collision calibration code…','正在加载碰撞校准代码…');
    default: return tr(`Running ${cases} seeded cases and ${cases*10} candidate trajectories…`,`正在运行 ${cases} 个碰撞案例和 ${cases*10} 条候选轨迹…`);
  }
}

const runErrors={
  'invalid-cases':'案例数必须为 1 到 12 的整数。',
  'invalid-seed':'种子必须为 0 到 999999 的整数。',
  busy:'已有校准在运行。',
  'startup-timeout':'浏览器运行时加载超时。请检查连接后重试。',
  'calculation-timeout':'校准计算超时。请减少案例数后重试。',
  'startup-failed':'浏览器运行时启动失败。请重试。',
  'result-unreadable':'无法读取浏览器返回的结果。',
  'calculation-failed':'校准计算失败。请减少案例数后重试。',
  'page-closed':'页面已关闭，校准已停止。',
};

async function run(){
  const button=$('#run-smoke'),cases=Number($('#smoke-cases').value),seed=$('#smoke-seed').valueAsNumber;
  const onProgress=phase=>setStatus(()=>runtimeCopy(phase,cases));
  button.disabled=true;
  onProgress('calculating');
  try{
    const response=await fetch('/api/smoke',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({cases,seed})});const data=await response.json();if(!response.ok)throw new Error(data.error||'Smoke check failed');
    renderCalibration(data,true);
    const passed=data.oraclesValid&&data.violationsDetected;
    setStatus(()=>passed
      ? tr(`PASS · ${data.recordCount} fresh records · seed ${seed} · all oracle contracts and injected violations verified`,`校准通过 · 实算 ${data.recordCount} 条记录 · 种子 ${seed}`)
      : tr(`Checks did not pass · ${data.recordCount} fresh records · seed ${seed}`,`检查未通过 · 实算 ${data.recordCount} 条记录 · 种子 ${seed}`));
    show('calibration');
  }catch(error){
    setStatus(()=>tr(`Unable to run: ${error.message}`,`无法运行。${runErrors[error.code]||'请重试。'}`));
  }finally{
    button.disabled=false;
  }
}

window.addEventListener('physgauge-language',()=>{
  if(shownCalibration) renderCalibration(shownCalibration,freshCalibration);
  if(shownStudy) renderStudy(shownStudy);
  if(evidenceUnavailable) showUnavailableEvidence();
  setStatus(statusCopy);
});

window.addEventListener('DOMContentLoaded',()=>{
  const menu=$('[data-view-menu]');
  $('[data-alvenx-home]').addEventListener('click',backToTop);
  setStatus(statusCopy);
  load().catch(()=>{
    evidenceUnavailable=true;
    showUnavailableEvidence();
  });
  const initial=location.hash==='#learned-view'?'learned':'calibration';
  show(initial,{scroll:false,updateHash:false});
  $$('[data-view]').forEach(button=>button.addEventListener('click',()=>show(button.dataset.view)));
  menu.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&menu.open){
      menu.removeAttribute('open');
      menu.querySelector('summary').focus();
    }
  });
  document.addEventListener('click',event=>{
    if(menu.open&&!menu.contains(event.target)) menu.removeAttribute('open');
  });
  window.addEventListener('hashchange',()=>{
    if(location.hash==='#learned-view'||location.hash==='#calibration-view')
      show(location.hash==='#learned-view'?'learned':'calibration',{scroll:true,updateHash:false});
  });
  $('#run-smoke').addEventListener('click',run);
});
"""


class _StudioHandler(BaseHTTPRequestHandler):
    server: StudioHTTPServer

    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _send(self, payload: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self'; font-src 'self'; "
            "style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, value: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(payload, "application/json; charset=utf-8", status)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        routes = {
            "/": (INDEX_HTML.encode(), "text/html; charset=utf-8"),
            "/studio.css": (STUDIO_CSS.encode(), "text/css; charset=utf-8"),
            "/studio.js": (STUDIO_JS.encode(), "text/javascript; charset=utf-8"),
        }
        if self.path in routes:
            self._send(*routes[self.path])
            return
        assets = {
            "/assets/wordmark.svg": ("assets/brand/alvenx-wordmark.svg", "image/svg+xml"),
            "/assets/monogram.svg": ("assets/brand/alvenx-monogram.svg", "image/svg+xml"),
            "/assets/font.woff2": ("assets/fonts/InstrumentSans-wdth-wght.woff2", "font/woff2"),
            "/assets/alvenx-glass-controls.css": (
                "assets/alvenx-glass-controls.css", "text/css; charset=utf-8"
            ),
        }
        if self.path in assets:
            relative, content_type = assets[self.path]
            self._send(_asset_bytes(relative), content_type)
            return
        if self.path == "/api/evidence":
            self._json(self.server.committed_evidence)
            return
        self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path != "/api/smoke":
            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 1_024:
                raise ValueError("request body is too large")
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
            cases, seed = _validated_smoke_config(
                payload.get("cases", 4), payload.get("seed", 7)
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if not self.server.run_lock.acquire(blocking=False):
            self._json({"error": "a smoke check is already running"}, HTTPStatus.CONFLICT)
            return
        try:
            self._json(run_smoke_calibration(cases=cases, seed=seed))
        except Exception as exc:  # UI boundary: return a concise local error.
            self._json({"error": " ".join(str(exc).split())[:500]}, HTTPStatus.INTERNAL_SERVER_ERROR)
        finally:
            self.server.run_lock.release()


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: StudioAddress, root: Path | None = None) -> None:
        address.validate()
        self.committed_evidence = load_committed_evidence(root)
        self.run_lock = threading.Lock()
        super().__init__((address.host, address.port), _StudioHandler)


def serve_studio(
    *, host: str = "127.0.0.1", port: int = DEFAULT_PORT, open_browser: bool = True
) -> int:
    server = StudioHTTPServer(StudioAddress(host, port))
    actual_port = int(server.server_address[1])
    display_host = "127.0.0.1" if host == "::1" else host
    url = f"http://{display_host}:{actual_port}/"
    print(f"PhysGauge Studio: {url}")
    print("Local-only interface. Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
