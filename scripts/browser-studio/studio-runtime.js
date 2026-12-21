(() => {
  const startupTimeout = 180_000;
  const calculationTimeout = 60_000;
  let worker;
  let ready = false;
  let pending;

  function failure(code, message) {
    return Object.assign(new Error(message), {code});
  }

  function takePending() {
    const request = pending;
    pending = undefined;
    clearTimeout(request?.timeout);
    return request;
  }

  function stop(error) {
    worker?.terminate();
    worker = undefined;
    ready = false;
    takePending()?.reject(error);
  }

  function showProgress(phase) {
    try {
      pending?.onProgress?.(phase);
    } catch (error) {
      console.error('PhysGauge could not display calibration progress', error);
    }
  }

  function startWorker() {
    const instance = new Worker(new URL('./smoke-worker.mjs', document.baseURI), {type: 'module'});
    instance.onmessage = ({data}) => {
      if (worker !== instance || !pending) return;
      if (data.phase) {
        if (data.phase === 'calculating') {
          ready = true;
          clearTimeout(pending.timeout);
          pending.timeout = setTimeout(() => stop(failure(
            'calculation-timeout', 'The calibration took too long. Try fewer cases.',
          )), calculationTimeout);
        }
        showProgress(data.phase);
        return;
      }

      const request = takePending();
      if (data.error) {
        if (data.restart) stop();
        request.reject(failure(data.code ?? (data.restart ? 'startup-failed' : 'calculation-failed'), data.error));
      } else {
        ready = true;
        request.resolve(data.result);
      }
    };
    instance.onerror = (event) => {
      if (worker !== instance) return;
      if (event.message) console.error('PhysGauge worker failed', event.message);
      stop(ready
        ? failure('calculation-failed', 'The calibration could not complete. Try again with fewer cases.')
        : failure('startup-failed', 'The browser calibration engine could not start. Try again.'));
    };
    instance.onmessageerror = () => {
      if (worker === instance) {
        stop(failure('result-unreadable', 'The browser could not read the calibration result.'));
      }
    };
    return instance;
  }

  window.physGaugeStudioRun = (cases, seed, onProgress) => {
    if (!Number.isInteger(cases) || cases < 1 || cases > 12) {
      return Promise.reject(failure('invalid-cases', 'Cases must be a whole number from 1 to 12.'));
    }
    if (!Number.isInteger(seed) || seed < 0 || seed > 999999) {
      return Promise.reject(failure('invalid-seed', 'Seed must be a whole number from 0 to 999999.'));
    }
    if (pending) {
      return Promise.reject(failure('busy', 'A smoke calibration is already running.'));
    }

    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => stop(failure(
        'startup-timeout', 'Starting the browser calibration engine took too long. Check the connection and try again.',
      )), startupTimeout);
      pending = {resolve, reject, timeout, onProgress};
      try {
        worker ??= startWorker();
        worker.postMessage({cases, seed, progress: true});
      } catch (error) {
        console.error('PhysGauge worker did not start', error);
        stop(failure('startup-failed', 'The browser calibration engine could not start. Try again.'));
        return;
      }
      if (!ready) showProgress('loading-runtime');
    });
  };

  window.addEventListener('pagehide', () => stop(failure('page-closed', 'Calibration ended when the page closed.')));
})();
