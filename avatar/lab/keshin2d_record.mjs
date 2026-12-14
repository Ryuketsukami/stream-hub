// Plays a neutral face timeline through Keshin2D-Unlimited as if a webcam were tracking a face,
// and saves one screenshot per timeline frame.
//
//   node keshin2d_record.mjs <engine folder> <timeline.json> <frames folder> [--model name]
//                [--map keshin2d_expressions.json] [--keep 30,90,...] [--query "zoom=0.85&cy=830"]
//                [--width 720] [--height 960] [--bg #23262d] [--base-url http://127.0.0.1:8782]
//
// Without --base-url the engine's own tools/serve.py is started (hidden) and the model is read from the
// engine's models/ folder. With --base-url the page comes from a server that already runs, such as
// `hub avatar serve`, and the model is whatever that server hands out under /models/<name>/.
//
// How the values get in (nothing in the engine repo is modified):
//   - The page opens with mode=camera. The engine then calls getUserMedia, imports MediaPipe's
//     vision_bundle.mjs and asks the FaceLandmarker for a result on every step (js/input.js trackCamera).
//   - A script injected before the page loads replaces getUserMedia with an empty stream, and the request
//     for vision_bundle.mjs is answered (CDP Fetch) with a stand-in whose detectForVideo returns a result
//     built from the current timeline frame: a head rotation matrix plus the ARKit blendshape scores.
//   - So the engine's own trackCamera turns that into its targets, with its own clamps, smoothing, gaze
//     springs, body follow and hair physics. Expressions are the engine's named presets (the buttons a
//     streamer presses); the timeline label picks one through the page's own expression buttons.
//   - A timeline frame may carry "gesture": "<name>". The recorder then fires that gesture through the page
//     server's add-on as the frame starts (avatar/gestures.py); it plays on the same virtual clock.
//   - requestAnimationFrame and performance.now are replaced by a virtual clock: each video frame is
//     two 1/60 s engine steps, then a screenshot.
//
// Headless Chrome is started hidden and closed at the end, together with the server if this script started it.
import { spawn } from 'node:child_process';
import { readFile, mkdir, writeFile, rm } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const args = process.argv.slice(2);
const option = (name, fallback) => { const i = args.indexOf(name); if (i < 0) return fallback; const value = args[i + 1]; args.splice(i, 2); return value; };
const WIDTH = +option('--width', 720), HEIGHT = +option('--height', 960), BG = option('--bg', '#23262d');
const MAP_FILE = option('--map', ''), KEEP = option('--keep', ''), EXTRA_QUERY = option('--query', 'zoom=0.85&cy=830');
const MODEL = option('--model', 'usagi'), PORT = +option('--port', 8791), BASE_URL = option('--base-url', '').replace(/\/+$/, '');
const [repoRoot, timelineFile, outDir] = args;
if (!outDir) { console.log('usage: keshin2d_record.mjs <engine folder> <timeline.json> <frames folder> [options]'); process.exit(1); }
const ROOT = path.resolve(repoRoot);
const { closeChrome, CHROME, profDir, CHROME_FLAGS, RENDER_FLAGS, lowPriority } = await import(pathToFileURL(path.join(ROOT, 'partsgen', 'tools', 'chromeclose.mjs')).href);
lowPriority();
const timeline = JSON.parse(await readFile(timelineFile, 'utf8'));
const FPS = timeline.fps, frames = timeline.frames;
const exprMap = Object.assign({ neutral: '通常' }, MAP_FILE ? JSON.parse(await readFile(MAP_FILE, 'utf8')) : {});
const keep = KEEP ? new Set(KEEP.split(',').map(Number)) : null;
const model = BASE_URL
  ? await (await fetch(`${BASE_URL}/models/${encodeURIComponent(MODEL)}/model.json`)).json()
  : JSON.parse(await readFile(path.join(ROOT, 'models', MODEL, 'model.json'), 'utf8'));
const camMouth = model.camMouth && typeof model.camMouth === 'object' ? model.camMouth : null;
await rm(outDir, { recursive: true, force: true }); await mkdir(outDir, { recursive: true });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const killTree = (child) => new Promise((resolve) => {
  if (!child || child.exitCode !== null) return resolve();
  const killer = spawn('taskkill', ['/F', '/T', '/PID', String(child.pid)], { stdio: 'ignore', windowsHide: true });
  killer.once('exit', resolve); killer.once('error', resolve);
});

// ---- the engine's own server, hidden, never opening a browser
const venvPython = path.join(ROOT, '.venv', 'Scripts', 'python.exe');
const python = existsSync(venvPython) ? venvPython : 'python';
const server = BASE_URL ? null : spawn(python, [path.join(ROOT, 'tools', 'serve.py'), '--no-browser', '--model', MODEL, '--port', String(PORT), '--query', ''],
  { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
const baseUrl = BASE_URL || await new Promise((resolve) => {
  let buffer = ''; const timer = setTimeout(() => resolve(null), 15000);
  const onData = (data) => { buffer += data; const match = buffer.match(/(http:\/\/127\.0\.0\.1:\d+)\/index\.html/); if (match) { clearTimeout(timer); resolve(match[1]); } };
  server.stdout.on('data', onData); server.stderr.on('data', onData); server.once('exit', () => { clearTimeout(timer); resolve(null); });
});
if (!baseUrl) { console.log('NG serve.py did not start'); await killTree(server); process.exit(1); }

const chrome = spawn(CHROME, ['--headless=new', ...CHROME_FLAGS, ...RENDER_FLAGS, '--hide-scrollbars', `--window-size=${WIDTH},${HEIGHT}`,
  '--remote-debugging-port=0', '--user-data-dir=' + profDir('bakeoff'), 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true });
let socket = null, browserSocketUrl = '';
const finish = async (code) => {
  try { if (socket) socket.close(); } catch (error) { /* already closed */ }
  await closeChrome(chrome, browserSocketUrl); await killTree(server); process.exit(code);
};
browserSocketUrl = await new Promise((resolve, reject) => {
  let buffer = ''; const timer = setTimeout(() => reject(new Error('Chrome did not start')), 20000);
  chrome.stderr.on('data', (data) => { buffer += data; const match = buffer.match(/DevTools listening on (ws:\/\/\S+)/); if (match) { clearTimeout(timer); resolve(match[1]); } });
}).catch((error) => { console.log('NG ' + error.message); return null; });
if (!browserSocketUrl) await finish(1);
const debugBase = browserSocketUrl.replace('ws://', 'http://').replace(/\/devtools\/.*/, '');
const tabs = await (await fetch(debugBase + '/json')).json();
socket = new WebSocket(tabs.find((tab) => tab.type === 'page').webSocketDebuggerUrl);
await new Promise((resolve) => { socket.onopen = resolve; });
let sequence = 0; const waiting = new Map(); const listeners = new Map();
socket.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.id && waiting.has(message.id)) { waiting.get(message.id)(message); waiting.delete(message.id); }
  else if (message.method && listeners.has(message.method)) listeners.get(message.method)(message.params);
};
const cdp = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++sequence; const timer = setTimeout(() => { waiting.delete(id); reject(new Error('no answer: ' + method)); }, 30000);
  waiting.set(id, (message) => { clearTimeout(timer); message.error ? reject(new Error(message.error.message)) : resolve(message.result); });
  socket.send(JSON.stringify({ id, method, params }));
});
const evaluate = async (expression) => {
  const answer = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (answer.exceptionDetails) throw new Error('page error: ' + (answer.exceptionDetails.exception?.description || answer.exceptionDetails.text));
  return answer.result.value;
};

// ---- what the page gets before any of its own code runs
const INJECTED = `(() => {
  // virtual clock: the engine steps once per animation frame with the timestamp it is handed
  let now = 0; let queue = [];
  window.requestAnimationFrame = (callback) => { queue.push(callback); return queue.length; };
  window.cancelAnimationFrame = () => {};
  performance.now = () => now;
  window.__advance = (ms) => { now += ms; const due = queue; queue = []; for (const callback of due) callback(now); return now; };

  // stand-in webcam: an empty stream that "plays" at once; currentTime moves once per timeline frame,
  // which is what tells the engine a new camera picture has arrived
  let cameraFrame = 0;
  navigator.mediaDevices.getUserMedia = async () => new MediaStream();
  HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
  Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', { get() { return cameraFrame; }, set() {}, configurable: true });

  // the MediaPipe result for the current timeline frame (read by the stand-in FaceLandmarker)
  const DEG = Math.PI / 180, CAM_MOUTH = ${JSON.stringify(camMouth)};
  let result = null; window.__faceCalls = 0;
  window.__faceResult = () => { window.__faceCalls++; return result || {}; };
  window.__setFace = (f) => {
    // head: timeline -1..1 to the widest angles the camera path accepts (yaw 30, pitch 25, roll 25 degrees).
    // Built as Ry(a) Rx(b) Rz(c), the order the engine reads back (mirror on): yaw = -a, pitch = -b, roll = c.
    const a = -f.yaw * 30 * DEG, b = -f.pitch * 25 * DEG, c = f.roll * 25 * DEG;
    const ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b), cc = Math.cos(c), sc = Math.sin(c);
    const data = new Float32Array([
      ca * cc + sa * sb * sc, cb * sc, -sa * cc + ca * sb * sc, 0,
      -ca * sc + sa * sb * cc, cb * cc, sa * sc + ca * sb * cc, 0,
      sa * cb, -sb, ca * cb, 0,
      0, 0, -40, 1]);
    const scores = {};
    // eyes: the engine reads open = 1 - (blink - 0.12) / 0.45
    scores.eyeBlinkLeft = scores.eyeBlinkRight = 0.12 + 0.45 * (1 - f.eye_open);
    // gaze: engine gazeX = (inLeft - outLeft + outRight - inRight) * 0.8, right of screen positive
    const gx = f.gaze_x / 1.6;
    scores.eyeLookInLeft = scores.eyeLookOutRight = Math.max(gx, 0);
    scores.eyeLookOutLeft = scores.eyeLookInRight = Math.max(-gx, 0);
    // engine gazeY = (down - up, both eyes) * 0.7, down positive; the timeline has up positive
    const gy = f.gaze_y / 1.4;
    scores.eyeLookUpLeft = scores.eyeLookUpRight = Math.max(gy, 0);
    scores.eyeLookDownLeft = scores.eyeLookDownRight = Math.max(-gy, 0);
    // mouth: engine open = (jaw - dead) * gain, capped at max (the model's camMouth; 1.6 and 1 without it)
    scores.jawOpen = f.mouth <= 0 ? 0 : CAM_MOUTH
      ? (CAM_MOUTH.dead || 0) + f.mouth * (CAM_MOUTH.max ?? 1) / (CAM_MOUTH.gain ?? 1.6)
      : f.mouth / 1.6;
    result = {
      faceBlendshapes: [{ categories: Object.entries(scores).map(([categoryName, score]) => ({ categoryName, score })) }],
      facialTransformationMatrixes: [{ data }],
    };
    cameraFrame++;
  };
  let expression = null;
  window.__drive = (f, expressionName, steps, stepMs) => {
    window.__setFace(f);
    if (expressionName !== expression) {
      const button = [...document.querySelectorAll('#exprs button')].find((b) => b.dataset.name === expressionName);
      if (!button) throw new Error('no expression button: ' + expressionName);
      button.click(); expression = expressionName;
    }
    for (let i = 0; i < steps; i++) window.__advance(stepMs);
    const s = window.__state();
    return [+s.yaw.toFixed(2), +s.pitch.toFixed(2), s.expr, s.mode];
  };
  addEventListener('DOMContentLoaded', () => {
    const style = document.createElement('style');
    style.textContent = 'html, body { background: ${BG} !important; }';
    document.head.appendChild(style);
  });
})();`;
const FAKE_MEDIAPIPE = `// stand-in for MediaPipe tasks-vision: hands the engine the face result the recorder prepared
export const FilesetResolver = { forVisionTasks: async () => ({}) };
export const FaceLandmarker = { createFromOptions: async () => { window.__fakeCamera = true; return { detectForVideo: () => window.__faceResult() }; } };
`;
const STEPS_PER_FRAME = Math.max(1, Math.round(60 / FPS));   // the engine is tuned for 60 steps a second
const STEP_MS = 1000 / (FPS * STEPS_PER_FRAME);

try {
  await cdp('Page.enable'); await cdp('Runtime.enable');
  listeners.set('Fetch.requestPaused', (params) => {
    cdp('Fetch.fulfillRequest', { requestId: params.requestId, responseCode: 200,
      responseHeaders: [{ name: 'Content-Type', value: 'text/javascript' }, { name: 'Cache-Control', value: 'no-store' }],
      body: Buffer.from(FAKE_MEDIAPIPE, 'utf8').toString('base64') }).catch((error) => console.log('NG fulfil: ' + error.message));
  });
  await cdp('Fetch.enable', { patterns: [{ urlPattern: '*vision_bundle.mjs*' }] });
  await cdp('Page.addScriptToEvaluateOnNewDocument', { source: INJECTED });
  await cdp('Emulation.setDeviceMetricsOverride', { width: WIDTH, height: HEIGHT, deviceScaleFactor: 1, mobile: false });
  const url = `${baseUrl}/index.html?model=${MODEL}&ui=0&bg=dark&mode=camera${EXTRA_QUERY ? '&' + EXTRA_QUERY : ''}`;
  await cdp('Page.navigate', { url });
  for (let i = 0; i < 1500 && !(await evaluate('!!window.__ready && !!window.__fakeCamera')); i++) await sleep(100);
  if (!(await evaluate('!!window.__ready && !!window.__fakeCamera'))) throw new Error('the viewer did not reach camera mode: ' + JSON.stringify(await evaluate('({ready: !!window.__ready, cam: !!window.__fakeCamera, status: document.querySelector("#status")?.textContent})')));
  await sleep(300);   // lets startCamera finish its last awaits (they are promises, not timers)
  const expressionOf = (frame) => exprMap[frame.expression] || frame.expression;
  const drive = (frame, steps) => evaluate(`__drive(${JSON.stringify(frame)}, ${JSON.stringify(expressionOf(frame))}, ${steps}, ${STEP_MS})`);
  const settled = await drive(frames[0], 90);   // springs settle on the first frame's pose before recording starts
  const calls = await evaluate('window.__faceCalls');
  if (settled[3] !== 'camera' || !calls) throw new Error('the engine is not reading the stand-in camera: ' + JSON.stringify({ settled, calls }));
  console.log(`serving ${url}\ncamera mode on, ${calls} face results read while settling`);
  // A frame with "gesture": "<name>" fires that gesture as the frame starts. The gestures belong to the page
  // server (`hub avatar serve`), so this needs --base-url; the engine's own server knows none.
  if (frames.some((frame) => frame.gesture)) {
    for (let i = 0; i < 100 && !(await evaluate('!!window.__hubGesture && Object.keys(window.__hubGesture.defs).length > 0')); i++) await sleep(100);
    if (!(await evaluate('!!window.__hubGesture && Object.keys(window.__hubGesture.defs).length > 0'))) throw new Error('the timeline fires gestures, but the page has no gesture add-on: record through `hub avatar serve` with --base-url');
  }
  const driven = []; const startedAt = Date.now();
  for (let index = 0; index < frames.length; index++) {
    if (frames[index].gesture && !(await evaluate(`window.__hubGesture.fire(${JSON.stringify(frames[index].gesture)})`))) throw new Error('the character has no gesture ' + frames[index].gesture);
    driven.push(await drive(frames[index], STEPS_PER_FRAME));
    if (!keep || keep.has(index)) {
      const shot = await cdp('Page.captureScreenshot', { format: 'jpeg', quality: 95 });
      await writeFile(path.join(outDir, 'f' + String(index).padStart(5, '0') + '.jpg'), Buffer.from(shot.data, 'base64'));
    }
    if ((index + 1) % 150 === 0) console.log(`${index + 1}/${frames.length} frames (${((Date.now() - startedAt) / 1000).toFixed(0)} s)`);
  }
  await writeFile(path.join(outDir, 'driven.json'), JSON.stringify({ size: [WIDTH, HEIGHT], fps: FPS, url, expressions: exprMap, columns: ['yaw', 'pitch', 'expression', 'mode'], frames: driven }));
  console.log(`done: ${outDir}  ${frames.length} frames = ${(frames.length / FPS).toFixed(1)} s`);
  await finish(0);
} catch (error) { console.log('NG ' + error.message); await finish(1); }
