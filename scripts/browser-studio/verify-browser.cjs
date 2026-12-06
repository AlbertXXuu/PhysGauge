const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {performance} = require('node:perf_hooks');
const {chromium} = require(process.env.AX_PLAYWRIGHT_MODULE || 'playwright');

const origin = process.env.AX_PHYS_BROWSER || 'http://127.0.0.1:5201/demos/physgauge/run/';
const fixtures = JSON.parse(fs.readFileSync(process.argv[2], 'utf8').replace(/^\uFEFF/, ''));
const output = process.argv[3];
const report = {url:origin, status:'pending', cases:[], resources:[], errors:[], consoleErrors:[]};

function compare(actual, expected, summary, location = '$') {
  if (typeof expected==='number') {
    assert.ok(Number.isFinite(actual), location);
    const error=Math.abs(actual-expected);
    if (Number.isInteger(expected)) assert.equal(actual,expected,location);
    else assert.ok(error <= 1e-10 + Math.abs(expected)*3e-6, `${location}: ${actual} != ${expected}`);
    summary.checkedValues++;
    if (error>summary.maxAbsoluteError) {
      summary.maxAbsoluteError=error;
      summary.maxErrorField=location;
    }
    return;
  }
  if (expected && typeof expected==='object') {
    assert.deepEqual(Object.keys(actual).sort(), Object.keys(expected).sort(), location);
    for(const key of Object.keys(expected)) compare(actual[key],expected[key],summary,`${location}.${key}`);
    return;
  }
  assert.equal(actual,expected,location);
}

async function attach(page) {
  page.on('pageerror', error => report.errors.push(error.message));
  page.on('console', message => {
    if (message.type()==='error') report.consoleErrors.push(message.text());
  });
  page.on('response', response => {
    const url=new URL(response.url());
    report.resources.push({file:url.pathname,status:response.status(),sameOrigin:url.origin===new URL(origin).origin});
  });
  await page.goto(origin,{waitUntil:'networkidle'});
  await page.evaluate(() => {
    const run=window.physGaugeStudioRun;
    window.__physGaugeActual=[];
    window.physGaugeStudioRun=async (cases, seed, onProgress) => {
      const result=await run(cases,seed,onProgress);
      window.__physGaugeActual.push(result);
      return result;
    };
  });
}

async function run(page, fixture) {
  const {cases,seed,result}=fixture;
  await page.locator('#smoke-cases').selectOption(String(cases));
  await page.locator('#smoke-seed').fill(String(seed));
  const start=performance.now();
  await page.getByRole('button',{name:'Run collision calibration',exact:true}).click();
  await page.waitForFunction(()=>/^(PASS|Unable to run)/.test(document.querySelector('#run-status').textContent),undefined,{timeout:245000});
  const status=await page.locator('#run-status').textContent();
  assert.match(status,new RegExp(`PASS · ${cases*10} fresh records · seed ${seed}`));
  assert.equal(await page.locator('#calibration-source').textContent(),'Computed in this session');
  const actual=await page.evaluate(()=>window.__physGaugeActual.at(-1));
  const comparison={checkedValues:0,maxAbsoluteError:0};
  compare(actual,result,comparison);
  return {cases,seed,records:actual.recordCount,...comparison,milliseconds:Math.round(performance.now()-start),status};
}

(async () => {
  const browser=await chromium.launch({executablePath:process.env.AX_CHROMIUM_PATH});
  report.browser=browser.version();
  try {
    const desktop=await browser.newPage({viewport:{width:1366,height:920}});
    await attach(desktop);
    assert.ok(!report.resources.some(item=>item.file.includes('/runtime/')),'Python runtime must load on demand');
    await desktop.screenshot({path:path.join(output,'physgauge-desktop-entry.png')});
    const sharedHeader=await desktop.locator('[data-ax-header-optics]').count()>0;
    if (sharedHeader) {
      const tab=desktop.getByRole('tab',{name:'Collision calibration',exact:true});
      await tab.hover();
      await desktop.waitForFunction(()=>document.querySelector('[data-ax-header-ink="linear"]')!==null);
      assert.equal(await tab.getAttribute('aria-selected'),'true');
      await desktop.screenshot({path:path.join(output,'physgauge-desktop-header-hover.png')});
      await desktop.mouse.move(6,165);
      await desktop.waitForFunction(()=>document.querySelector('[data-ax-header-ink="linear"]')===null);
    }
    for (const fixture of fixtures.slice(0, 2)) report.cases.push(await run(desktop,fixture));
    await desktop.locator('#calibration-view').evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    await desktop.screenshot({path:path.join(output,'physgauge-desktop-fresh-physics.png')});
    await desktop.getByRole('tab',{name:'Learned dynamics'}).click();
    assert.equal(await desktop.locator('#learned-tab').getAttribute('aria-selected'),'true');
    await desktop.waitForFunction(()=>getComputedStyle(document.querySelector('#learned-view')).opacity==='1');
    await desktop.locator('#learned-view').evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    await desktop.screenshot({path:path.join(output,'physgauge-desktop-learned.png')});
    await desktop.close();

    const narrow=await browser.newPage({viewport:{width:390,height:844},reducedMotion:'reduce'});
    await attach(narrow);
    await narrow.screenshot({path:path.join(output,'physgauge-narrow-entry.png')});
    if (sharedHeader) {
      const summary=narrow.locator('.view-menu summary');
      await summary.click();
      assert.equal(await narrow.locator('.view-menu').evaluate(el=>el.open),true);
      assert.equal(await narrow.getByRole('button',{name:'Learned dynamics',exact:true}).count(),1);
      await narrow.screenshot({path:path.join(output,'physgauge-narrow-menu.png')});
      await narrow.keyboard.press('Escape');
      assert.equal(await narrow.locator('.view-menu').evaluate(el=>el.open),false);
      report.sharedHeader={responsiveMenu:true,hoverLinear:true,labelsNative:true};
    }
    report.cases.push(await run(narrow,fixtures[2]));
    await narrow.locator('#calibration-view').evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    await narrow.screenshot({path:path.join(output,'physgauge-narrow-fresh-physics.png')});
    assert.equal(await narrow.evaluate(()=>document.documentElement.scrollWidth),390);
    await narrow.close();

    assert.deepEqual(report.errors,[]);
    assert.deepEqual(report.consoleErrors,[]);
    assert.ok(report.resources.every(item=>item.sameOrigin && item.status<400));
    const retry=await browser.newPage({viewport:{width:1366,height:920}});
    await retry.goto(origin,{waitUntil:'networkidle'});
    await retry.route('**/smoke-worker.mjs',route=>route.abort());
    const action=retry.getByRole('button',{name:'Run collision calibration',exact:true});
    await action.click();
    await retry.waitForFunction(()=>document.querySelector('#run-status').textContent.startsWith('Unable to run'));
    assert.ok(await action.isEnabled());
    assert.equal(await retry.locator('#calibration-source').textContent(),'Recorded calibration · v1.0.0');
    await retry.unroute('**/smoke-worker.mjs');
    await action.click();
    await retry.waitForFunction(()=>document.querySelector('#run-status').textContent.startsWith('PASS'));
    report.failureRecovery={blockedModuleVisible:true, originalEvidenceAvailable:true, realRetryPassed:true};
    await retry.close();
    report.status='passed';
  } catch (error) {
    report.status='failed';
    report.failure=String(error);
    throw error;
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(output,'physgauge-browser.json'),JSON.stringify(report,null,2)+'\n');
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
