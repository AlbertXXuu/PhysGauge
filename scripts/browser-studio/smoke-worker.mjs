import {loadPyodide} from './runtime/pyodide.mjs';

let kernel;
async function loadKernel() {
  const pyodide = await loadPyodide({indexURL: new URL('./runtime/', import.meta.url).href});
  await pyodide.loadPackage(['numpy', 'pillow']);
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

self.onmessage = async ({data: {cases, seed}}) => {
  let calculate;
  try {
    kernel ??= loadKernel();
    calculate = await kernel;
  } catch (error) {
    console.error('PhysGauge runtime failed', error);
    self.postMessage({error: 'The browser calibration engine could not start. Try again.', restart: true});
    return;
  }
  try {
    const result = JSON.parse(calculate(cases, seed));
    self.postMessage({result});
  } catch (error) {
    console.error('PhysGauge calibration failed', error);
    self.postMessage({error: 'The calibration could not complete. Try again with fewer cases.'});
  }
};
