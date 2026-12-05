import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { inflateSync } from 'node:zlib';

const require = createRequire(import.meta.url);
const QUICK = process.argv.includes('--quick');
const HTML_FILE = process.argv[2];
const SHOT_PREFIX = process.argv[3];
const WAIT_FIRST = QUICK ? 1200 : 2500;
const WAIT_FPS = QUICK ? 1000 : 2000;
const WAIT_SECOND = QUICK ? 300 : 400;
const WAIT_THIRD = QUICK ? 300 : 1300;
const LOAD_TIMEOUT = QUICK ? 12000 : 20000;

let AXE_SOURCE = '';
try {
  AXE_SOURCE = readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
} catch {
  AXE_SOURCE = '';
}

const INSTRUMENTATION_SOURCE = `
window.__frames = 0;
window.__llmbenchLongTasks = [];
window.__llmbenchFrameTimes = [];
try {
  new PerformanceObserver(function(list) {
    for (var i = 0; i < list.getEntries().length; i++) {
      var entry = list.getEntries()[i];
      window.__llmbenchLongTasks.push({ start: entry.startTime, duration: entry.duration });
    }
  }).observe({ entryTypes: ['longtask'] });
} catch (e) {}
(function() {
  var raf = window.requestAnimationFrame.bind(window);
  var last = 0;
  window.requestAnimationFrame = function(cb) {
    return raf(function(t) {
      if (last) {
        window.__llmbenchFrameTimes.push(t - last);
        if (window.__llmbenchFrameTimes.length > 600) window.__llmbenchFrameTimes.shift();
      }
      last = t;
      window.__frames++;
      cb(t);
    });
  };
})();
`;

function findBrowser() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const candidates = [];
  const cacheRoots = [
    path.join(homedir(), 'Library', 'Caches', 'ms-playwright'),
    path.join(homedir(), '.cache', 'ms-playwright')
  ];
  for (const root of cacheRoots) {
    let entries = [];
    try { entries = readdirSync(root); } catch { continue; }
    for (const name of entries.sort().reverse()) {
      if (name.startsWith('chromium_headless_shell-')) {
        candidates.push(path.join(root, name, 'chrome-mac', 'headless_shell'));
        candidates.push(path.join(root, name, 'chrome-mac-arm64', 'headless_shell'));
        candidates.push(path.join(root, name, 'chrome-linux', 'headless_shell'));
      }
      if (name.startsWith('chromium-')) {
        candidates.push(path.join(root, name, 'chrome-mac', 'Chromium.app', 'Contents', 'MacOS', 'Chromium'));
        candidates.push(path.join(root, name, 'chrome-linux', 'chrome'));
      }
    }
  }
  candidates.push('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
  candidates.push('/Applications/Chromium.app/Contents/MacOS/Chromium');
  candidates.push('/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge');
  candidates.push('/usr/bin/chromium');
  candidates.push('/usr/bin/chromium-browser');
  candidates.push('/usr/bin/google-chrome-stable');
  candidates.push('/usr/bin/google-chrome');
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

function launchBrowser(bin, userDataDir) {
  const args = [
    '--headless',
    '--remote-debugging-port=0',
    `--user-data-dir=${userDataDir}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--hide-scrollbars',
    '--window-size=960,600',
    '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding',
    '--disable-dev-shm-usage',
    'about:blank'
  ];
  if (process.getuid && process.getuid() === 0) args.push('--no-sandbox');
  const proc = spawn(bin, args, { stdio: ['ignore', 'pipe', 'pipe'], detached: true });
  return new Promise((resolve, reject) => {
    let stderr = '';
    const timer = setTimeout(() => reject(new Error('Browser-Start Timeout: ' + stderr.slice(-500))), 20000);
    proc.stderr.on('data', chunk => {
      stderr += chunk.toString();
      const match = stderr.match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) {
        clearTimeout(timer);
        resolve({ proc, wsUrl: match[1] });
      }
    });
    proc.on('exit', code => {
      clearTimeout(timer);
      reject(new Error('Browser beendet mit Code ' + code + ': ' + stderr.slice(-500)));
    });
  });
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
    ws.addEventListener('message', event => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      } else if (msg.method) {
        for (const cb of this.listeners.get(msg.method) || []) cb(msg.params);
      }
    });
  }
  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  on(method, cb) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(cb);
  }
}

function openWebSocket(url) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    ws.addEventListener('open', () => resolve(ws));
    ws.addEventListener('error', () => reject(new Error('WebSocket-Verbindung fehlgeschlagen: ' + url)));
  });
}

function decodePng(buffer) {
  let pos = 8;
  let width = 0, height = 0, bitDepth = 0, colorType = 0, interlace = 0;
  const idat = [];
  while (pos < buffer.length) {
    const length = buffer.readUInt32BE(pos);
    const type = buffer.toString('ascii', pos + 4, pos + 8);
    const data = buffer.subarray(pos + 8, pos + 8 + length);
    if (type === 'IHDR') {
      width = data.readUInt32BE(0);
      height = data.readUInt32BE(4);
      bitDepth = data[8];
      colorType = data[9];
      interlace = data[12];
    } else if (type === 'IDAT') {
      idat.push(data);
    } else if (type === 'IEND') break;
    pos += 12 + length;
  }
  if (bitDepth !== 8 || interlace !== 0 || (colorType !== 6 && colorType !== 2)) {
    throw new Error('Nicht unterstuetztes PNG-Format');
  }
  const channels = colorType === 6 ? 4 : 3;
  const raw = inflateSync(Buffer.concat(idat));
  const stride = width * channels;
  const pixels = Buffer.alloc(height * stride);
  let src = 0;
  for (let y = 0; y < height; y++) {
    const filter = raw[src++];
    const row = pixels.subarray(y * stride, (y + 1) * stride);
    const prev = y > 0 ? pixels.subarray((y - 1) * stride, y * stride) : null;
    for (let x = 0; x < stride; x++) {
      const a = x >= channels ? row[x - channels] : 0;
      const b = prev ? prev[x] : 0;
      const c = prev && x >= channels ? prev[x - channels] : 0;
      let value = raw[src + x];
      if (filter === 1) value += a;
      else if (filter === 2) value += b;
      else if (filter === 3) value += (a + b) >> 1;
      else if (filter === 4) {
        const p = a + b - c;
        const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
        value += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      }
      row[x] = value & 255;
    }
    src += stride;
  }
  return { width, height, channels, pixels };
}

function analyzeImages(bufA, bufB) {
  let distinct = -1;
  let diffRatio = bufA.equals(bufB) ? 0 : 1;
  try {
    const a = decodePng(bufA);
    const b = decodePng(bufB);
    const colors = new Set();
    let sampled = 0, changed = 0;
    const sameSize = a.width === b.width && a.height === b.height;
    for (let y = 0; y < a.height; y += 4) {
      for (let x = 0; x < a.width; x += 4) {
        const ia = (y * a.width + x) * a.channels;
        colors.add((a.pixels[ia] << 16) | (a.pixels[ia + 1] << 8) | a.pixels[ia + 2]);
        if (sameSize) {
          const ib = (y * b.width + x) * b.channels;
          const delta = Math.abs(a.pixels[ia] - b.pixels[ib])
            + Math.abs(a.pixels[ia + 1] - b.pixels[ib + 1])
            + Math.abs(a.pixels[ia + 2] - b.pixels[ib + 2]);
          if (delta > 24) changed++;
        }
        sampled++;
      }
    }
    distinct = colors.size;
    diffRatio = sameSize ? changed / sampled : 1;
  } catch {
    distinct = bufA.length > 20000 ? 100 : 1;
  }
  return { distinct, diffRatio };
}

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function metricsMap(result) {
  const map = {};
  for (const metric of result.metrics || []) map[metric.name] = metric.value;
  return map;
}

function percentile(values, p) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
  return Math.round(sorted[index] * 100) / 100;
}

function round(value, digits = 1) {
  if (!Number.isFinite(value)) return null;
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

async function runAxe(cdp) {
  if (!AXE_SOURCE) return null;
  const expression = `(async () => {
    if (!window.axe) return null;
    const result = await window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] },
      resultTypes: ['violations']
    });
    return result.violations.map(function(item) {
      return {
        id: item.id,
        impact: item.impact || 'minor',
        help: item.help,
        description: item.description,
        nodes: item.nodes.length
      };
    });
  })()`;
  const response = await cdp.send('Runtime.evaluate', {
    expression,
    awaitPromise: true,
    returnByValue: true,
    timeout: 20000
  });
  if (response.exceptionDetails) {
    throw new Error(response.exceptionDetails.text || 'Axe-Auswertung fehlgeschlagen');
  }
  return response.result.value;
}

function a11ySummary(violations) {
  const summary = { critical: 0, serious: 0, moderate: 0, minor: 0, violations: [] };
  for (const violation of violations || []) {
    if (summary[violation.impact] !== undefined) summary[violation.impact]++;
    else summary.minor++;
  }
  summary.violations = (violations || []).slice(0, 12);
  return summary;
}

async function collectPerformance(cdp, before, after) {
  const longTasks = (await cdp.send('Runtime.evaluate', {
    expression: 'window.__llmbenchLongTasks || []',
    returnByValue: true
  })).result.value || [];
  const frameTimes = (await cdp.send('Runtime.evaluate', {
    expression: 'window.__llmbenchFrameTimes || []',
    returnByValue: true
  })).result.value || [];
  const delta = name => Math.max(0, (after[name] || 0) - (before[name] || 0));
  return {
    long_tasks: longTasks.length,
    long_task_ms: round(longTasks.reduce((sum, task) => sum + (task.duration || 0), 0)),
    frame_ms: {
      p50: percentile(frameTimes, 50),
      p95: percentile(frameTimes, 95),
      p99: percentile(frameTimes, 99)
    },
    heap_mb: round((after.JSHeapUsedSize || 0) / 1048576),
    nodes: Math.round(after.Nodes || 0),
    layouts: Math.round(delta('LayoutCount')),
    style_recalcs: Math.round(delta('RecalcStyleCount')),
    script_ms: round(delta('ScriptDuration') * 1000),
    task_ms: round(delta('TaskDuration') * 1000)
  };
}

let activeCleanup = null;

async function main() {
  const bin = findBrowser();
  if (!bin) throw new Error('Kein Chromium/Chrome gefunden. CHROME_PATH setzen oder Playwright-Browser installieren.');
  const userDataDir = path.join(path.dirname(SHOT_PREFIX), '.chrome-profile-' + process.pid);
  mkdirSync(userDataDir, { recursive: true });
  mkdirSync(path.dirname(SHOT_PREFIX), { recursive: true });
  const { proc, wsUrl } = await launchBrowser(bin, userDataDir);
  const cleanup = () => {
    try { process.kill(-proc.pid, 'SIGKILL'); } catch { try { proc.kill('SIGKILL'); } catch {} }
    try { rmSync(userDataDir, { recursive: true, force: true }); } catch {}
  };
  activeCleanup = cleanup;
  try {
    const port = new URL(wsUrl).port;
    const targetRes = await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' });
    if (!targetRes.ok) throw new Error('Target-Erstellung fehlgeschlagen: HTTP ' + targetRes.status);
    const target = await targetRes.json();
    const ws = await openWebSocket(target.webSocketDebuggerUrl);
    const cdp = new CDP(ws);
    const errors = [];
    const warnings = [];
    const requestUrls = new Map();
    cdp.on('Runtime.exceptionThrown', params => {
      const d = params.exceptionDetails;
      const text = d.exception && d.exception.description ? d.exception.description : d.text;
      errors.push(String(text).slice(0, 400));
    });
    cdp.on('Runtime.consoleAPICalled', params => {
      if (params.type === 'error') {
        errors.push(params.args.map(a => a.value ?? a.description ?? a.type).join(' ').slice(0, 400));
      }
    });
    cdp.on('Network.requestWillBeSent', params => requestUrls.set(params.requestId, params.request.url));
    cdp.on('Network.loadingFailed', params => {
      if (!params.canceled) {
        warnings.push(`${params.errorText} :: ${requestUrls.get(params.requestId) || 'unbekannte URL'}`.slice(0, 300));
      }
    });
    cdp.on('Page.javascriptDialogOpening', () => {
      cdp.send('Page.handleJavaScriptDialog', { accept: true }).catch(() => {});
    });
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');
    await cdp.send('Performance.enable');
    await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: INSTRUMENTATION_SOURCE });
    if (AXE_SOURCE) {
      await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: AXE_SOURCE });
    } else {
      warnings.push('axe-core nicht gefunden, Barrierefreiheit wird nicht gemessen');
    }
    let loaded = false;
    cdp.on('Page.loadEventFired', () => { loaded = true; });
    const started = Date.now();
    await cdp.send('Page.navigate', { url: pathToFileURL(path.resolve(HTML_FILE)).href });
    const loadDeadline = Date.now() + LOAD_TIMEOUT;
    while (!loaded && Date.now() < loadDeadline) await sleep(100);
    if (!loaded) warnings.push('Load-Event nicht innerhalb des Timeouts ausgelöst');
    const loadMs = Date.now() - started;
    await sleep(WAIT_FIRST);
    const perfBefore = metricsMap(await cdp.send('Performance.getMetrics'));
    const shotA = Buffer.from((await cdp.send('Page.captureScreenshot', { format: 'png' })).data, 'base64');
    writeFileSync(SHOT_PREFIX + '_a.png', shotA);
    const frames1 = (await cdp.send('Runtime.evaluate', { expression: 'window.__frames||0', returnByValue: true })).result.value;
    await sleep(WAIT_FPS);
    const frames2 = (await cdp.send('Runtime.evaluate', { expression: 'window.__frames||0', returnByValue: true })).result.value;
    await sleep(WAIT_SECOND);
    const shotB = Buffer.from((await cdp.send('Page.captureScreenshot', { format: 'png' })).data, 'base64');
    writeFileSync(SHOT_PREFIX + '_b.png', shotB);
    await sleep(WAIT_THIRD);
    const shotC = Buffer.from((await cdp.send('Page.captureScreenshot', { format: 'png' })).data, 'base64');
    const perfAfter = metricsMap(await cdp.send('Performance.getMetrics'));
    let a11y = a11ySummary([]);
    let performance = null;
    try {
      performance = await collectPerformance(cdp, perfBefore, perfAfter);
    } catch (err) {
      warnings.push('Performance-Messung fehlgeschlagen: ' + String(err.message || err).slice(0, 200));
    }
    try {
      const violations = await runAxe(cdp);
      if (violations !== null) a11y = a11ySummary(violations);
    } catch (err) {
      warnings.push('Axe-Check fehlgeschlagen: ' + String(err.message || err).slice(0, 200));
    }
    const fps = Math.max(0, (frames2 - frames1) / (WAIT_FPS / 1000));
    const ab = analyzeImages(shotA, shotB);
    const bc = analyzeImages(shotB, shotC);
    const ac = analyzeImages(shotA, shotC);
    const diffRatio = Math.max(ab.diffRatio, bc.diffRatio, ac.diffRatio);
    const distinct = Math.max(ab.distinct, bc.distinct, ac.distinct);
    const checks = {
      no_errors: errors.length === 0,
      has_content: distinct >= 12,
      animating: diffRatio > 0.002
    };
    ws.close();
    cleanup();
    console.log(JSON.stringify({
      ok: true,
      checks,
      fps: Math.round(fps * 10) / 10,
      diff_ratio: Math.round(diffRatio * 10000) / 10000,
      distinct_colors: distinct,
      a11y,
      performance,
      errors: errors.slice(0, 8),
      warnings: warnings.slice(0, 8),
      load_ms: loadMs
    }));
  } catch (err) {
    cleanup();
    throw err;
  }
}

const watchdog = setTimeout(() => {
  if (activeCleanup) activeCleanup();
  console.log(JSON.stringify({ ok: false, error: 'Checker-Timeout nach 90s' }));
  process.exit(1);
}, 90000);

main().then(() => {
  clearTimeout(watchdog);
  process.exit(0);
}).catch(err => {
  clearTimeout(watchdog);
  console.log(JSON.stringify({ ok: false, error: String(err.message || err) }));
  process.exit(1);
});
