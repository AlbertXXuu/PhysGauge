(() => {
  let worker;
  let pending;

  function stop(error) {
    worker?.terminate();
    worker = undefined;
    if (pending) {
      clearTimeout(pending.timeout);
      pending.reject(error);
      pending = undefined;
    }
  }

  window.physGaugeStudioRun = (cases, seed) => {
    if (!Number.isInteger(cases) || cases < 1 || cases > 12) {
      return Promise.reject(new Error('Cases must be a whole number from 1 to 12.'));
    }
    if (!Number.isInteger(seed) || seed < 0 || seed > 999999) {
      return Promise.reject(new Error('Seed must be a whole number from 0 to 999999.'));
    }
    if (pending) return Promise.reject(new Error('A smoke calibration is already running.'));
    if (!worker) {
      worker = new Worker(new URL('./smoke-worker.mjs', document.baseURI), {type: 'module'});
      worker.onmessage = ({data}) => {
        if (!pending) return;
        const request = pending;
        pending = undefined;
        clearTimeout(request.timeout);
        if (data.error) {
          request.reject(new Error(data.error));
          if (data.restart) stop();
        }
        else request.resolve(data.result);
      };
      worker.onerror = (event) => {
        if (event.message) console.error('PhysGauge worker did not load', event.message);
        stop(new Error('The browser calibration engine could not start. Try again.'));
      };
      worker.onmessageerror = () => stop(new Error('The browser could not read the calibration result.'));
    }

    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => stop(new Error('The calibration took too long. Try fewer cases.')), 60000);
      pending = {resolve, reject, timeout};
      worker.postMessage({cases, seed});
    });
  };

  window.addEventListener('pagehide', () => stop(new Error('Calibration ended when the page closed.')));
})();
