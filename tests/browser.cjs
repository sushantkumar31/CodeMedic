const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtemp, mkdir, rm, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const { join, relative, isAbsolute } = require('node:path');
const { once } = require('node:events');
const { setTimeout: delay } = require('node:timers/promises');

async function eventually(check, attempts = 100) {
  for (let attempt = 0; attempt < attempts; attempt++) {
    const result = await check().catch(() => false);
    if (result) return result;
    await delay(120);
  }
  throw new Error('Browser condition timed out');
}

async function main() {
  const profile = await mkdtemp(join(tmpdir(), 'codemedic-browser-'));
  const browser = spawn(process.env.CHROME_EXECUTABLE || 'google-chrome', [
    '--headless=new', '--disable-gpu', '--no-first-run',
    '--remote-debugging-port=9224', '--user-data-dir=' + profile, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true });
  const exit = once(browser, 'exit').catch(() => {});
  let socket;
  let errors = '';
  browser.stderr.on('data', data => { errors = (errors + data).slice(-3000); });
  try {
    const page = await eventually(async () => {
      const response = await fetch('http://127.0.0.1:9224/json/list');
      return (await response.json()).find(target => target.type === 'page');
    });
    socket = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener('open', resolve, { once: true });
      socket.addEventListener('error', reject, { once: true });
    });
    let next = 0;
    const pending = new Map();
    socket.addEventListener('message', event => {
      const message = JSON.parse(event.data);
      const handler = pending.get(message.id);
      if (!handler) return;
      pending.delete(message.id);
      if (message.error) handler.reject(Error(message.error.message));
      else handler.resolve(message.result);
    });
    const command = (method, params = {}) => new Promise((resolve, reject) => {
      const id = ++next;
      pending.set(id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
    async function evaluate(expression) {
      const result = await command('Runtime.evaluate', { expression, returnByValue: true });
      if (result.exceptionDetails) throw Error(result.exceptionDetails.text);
      return result.result.value;
    }

    await command('Page.navigate', { url: process.env.CODEMEDIC_URL || 'http://127.0.0.1:8765' });
    await eventually(() => evaluate("document.querySelectorAll('#cases button').length === 8"));
    assert.equal(await evaluate("document.querySelector('#run').hidden"), false);
    await evaluate("document.querySelector('#run').click()");
    await eventually(() => evaluate("document.querySelector('#outcome').textContent === 'Independently validated' && !document.querySelector('#run').disabled"));
    assert.match(await evaluate("document.querySelector('#diff').textContent"), /used <= limit/);
    assert.equal(await evaluate("document.querySelector('#download').disabled"), true);
    await evaluate("document.querySelector('#approve').click()");
    assert.equal(await evaluate("document.querySelector('#download').disabled"), false);
    await evaluate("document.querySelector('#candidate').selectedIndex=1; document.querySelector('#candidate').dispatchEvent(new Event('change'));");
    assert.equal(await evaluate("document.querySelector('#approval').hidden"), true);
    await evaluate("document.querySelector('#candidate').selectedIndex=0; document.querySelector('#candidate').dispatchEvent(new Event('change'));");
    await evaluate("document.querySelector('#cases button[data-fixture=boolean]').click()");
    assert.equal(await evaluate("document.querySelector('#title').textContent"), 'Boolean');
    await evaluate("document.querySelector('#cases button[data-fixture=capacity]').click()");

    assert.match(await evaluate("document.querySelector('#jobs').textContent"), /capacity|Capacity/);
    await evaluate("document.querySelector('#run').click()");
    await eventually(() => evaluate("!document.querySelector('#cancel').hidden"));
    await evaluate("document.querySelector('#cancel').click()");
    await eventually(() => evaluate("document.querySelector('#jobs').textContent.includes('cancelled')"));
    await eventually(() => evaluate("!document.querySelector('#run').disabled"));

    if (process.env.CODEMEDIC_SCREENSHOTS) await mkdir(process.env.CODEMEDIC_SCREENSHOTS, { recursive: true });
    for (const [name, width, height] of [['desktop', 1440, 1000], ['tablet', 820, 1024], ['mobile', 390, 844]]) {
      await command('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
      assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true, name);
      assert.equal(await evaluate("document.querySelectorAll('h1').length"), 1);
      assert.equal(await evaluate("document.querySelector('select').labels.length"), 1);
      if (process.env.CODEMEDIC_SCREENSHOTS) {
        const { data } = await command('Page.captureScreenshot', { format: 'png' });
        await writeFile(join(process.env.CODEMEDIC_SCREENSHOTS, name + '.png'), Buffer.from(data, 'base64'));
      }
    }
    console.log('Browser passed fixture execution, candidate review, approval and three viewport checks');
  } catch (error) {
    if (errors) console.error(errors);
    throw error;
  } finally {
    socket?.close();
    browser.kill();
    await exit;
    const relativeProfile = relative(tmpdir(), profile);
    assert.ok(relativeProfile.startsWith('codemedic-browser-') && !isAbsolute(relativeProfile));
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
