import {loadPyodide} from './runtime/pyodide.mjs';

let kernel;
async function loadKernel(report) {
  const pyodide = await loadPyodide({indexURL: new URL('./runtime/', import.meta.url).href});
  report('loading-packages');
  await pyodide.loadPackage(['numpy', 'pillow']);
  report('loading-source');
  const source = await fetch(new URL('./physgauge-kernel.zip', import.meta.url));
  if (!source.ok) throw new Error('The calibration source could not load.');
  pyodide.unpackArchive(await source.arrayBuffer(), 'zip');
  pyodide.runPython(`
import json
from physgauge.studio import run_smoke_calibration

def _run_physgauge_browser_smoke(cases, seed):
    return json.dumps(run_smoke_calibration(cases=cases, seed=seed), allow_nan=False)
`);
  return pyodide.globals.get('_run_physgauge_browser_smoke');
}

self.onmessage = async ({data: {cases, seed, progress}}) => {
  const report = (phase) => {
    if (progress) self.postMessage({phase});
  };
  let calculate;
  try {
    kernel ??= loadKernel(report);
    calculate = await kernel;
  } catch (error) {
    console.error('PhysGauge runtime failed', error);
    self.postMessage({
      code: 'startup-failed',
      error: 'The browser calibration engine could not start. Try again.',
      restart: true,
    });
    return;
  }
  report('calculating');
  try {
    const result = JSON.parse(calculate(cases, seed));
    self.postMessage({result});
  } catch (error) {
    console.error('PhysGauge calibration failed', error);
    self.postMessage({
      code: 'calculation-failed',
      error: 'The calibration could not complete. Try again with fewer cases.',
    });
  }
};
