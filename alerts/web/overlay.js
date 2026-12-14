"use strict";

// The overlay shows whatever the server calls `current` and reports when it has finished.
// Donation text only ever reaches the page through textContent.

const LEAVE_MS = 450;
const SOUND_DELAY_MS = 400;
const RECONNECT_MS = 1000;
const CONFETTI_PIECES = 90;
const CONFETTI_COLOURS = ["#ff5fd2", "#ffd75e", "#38d6ff", "#7dff8a", "#ffffff", "#ff7a1a"];
const SMALLEST_HEADLINE_PX = 28;
const SMALLEST_MESSAGE_PX = 24;

const query = new URLSearchParams(location.search);
const role = query.has("preview") ? "preview" : "overlay";
const muted = query.get("sound") === "0";
const stage = document.getElementById("stage");

let socket = null;
let showing = null;
let finishedKey = null;

function connect() {
  socket = new WebSocket(`ws://${location.host}/ws?role=${role}`);
  // A report that could not be sent while the connection was down goes out now. An old one changes nothing.
  socket.addEventListener("open", () => { if (finishedKey) reportDone(finishedKey); });
  socket.addEventListener("message", (event) => {
    const state = JSON.parse(event.data);
    if (state.type === "state") sync(state.current);
  });
  socket.addEventListener("close", () => setTimeout(connect, RECONNECT_MS));
}

function sync(current) {
  if (showing && (!current || current.key !== showing.key)) stop();
  if (current && !showing && current.key !== finishedKey) start(current);
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function start(entry) {
  const effect = entry.tier.effect;
  const root = element("section", "alert");
  root.dataset.effect = effect;
  root.dataset.platform = entry.donation.platform;
  root.dataset.key = entry.key;
  if (effect === "spotlight") root.append(element("div", "dim"), element("div", "rays"));
  if (effect === "confetti") root.append(confetti());

  const card = element("div", "card");
  const labels = element("div", "labels");
  labels.append(element("span", "platform", entry.donation.platform), element("span", "tier", entry.tier.name));
  const headline = element("h1", "headline", entry.headline);
  const message = entry.message ? element("p", "message", entry.message) : null;
  card.append(labels, headline);
  if (message) card.append(message);
  root.append(card);
  stage.replaceChildren(root);
  fit(headline, SMALLEST_HEADLINE_PX);
  if (message) fit(message, SMALLEST_MESSAGE_PX);

  const run = { key: entry.key, root, timers: [], audio: null, seen: false, heard: false, leaving: false };
  showing = run;
  document.documentElement.dataset.showing = entry.key;
  const check = () => {
    if (showing === run && run.seen && run.heard && !run.leaving) leave(run);
  };
  run.timers.push(setTimeout(() => { run.seen = true; check(); }, Math.max(entry.tier.seconds * 1000 - LEAVE_MS, 0)));
  run.timers.push(setTimeout(() => sound(entry, run, () => { run.heard = true; check(); }), SOUND_DELAY_MS));
}

// Long text gets smaller letters until it fits the height the stylesheet allows.
function fit(node, smallestPx) {
  let size = parseFloat(getComputedStyle(node).fontSize);
  while (node.scrollHeight > node.clientHeight + 1 && size > smallestPx) {
    size = Math.max(size * 0.94, smallestPx);
    node.style.fontSize = `${size}px`;
  }
}

function confetti() {
  const layer = element("div", "confetti");
  for (let index = 0; index < CONFETTI_PIECES; index += 1) {
    const piece = element("i", "piece");
    piece.style.setProperty("--x", `${Math.random() * 100}%`);
    piece.style.setProperty("--drift", `${Math.random() * 240 - 120}px`);
    piece.style.setProperty("--turn", `${Math.random() * 900 - 450}deg`);
    piece.style.setProperty("--fall", `${2.4 + Math.random() * 2.2}s`);
    piece.style.setProperty("--wait", `${Math.random() * -4}s`);
    piece.style.setProperty("--size", `${12 + Math.random() * 14}px`);
    piece.style.setProperty("--colour", CONFETTI_COLOURS[index % CONFETTI_COLOURS.length]);
    layer.append(piece);
  }
  return layer;
}

function sound(entry, run, done) {
  if (!entry.speak || muted) return done();
  if (entry.audio) {
    run.audio = new Audio(entry.audio);
    run.audio.addEventListener("ended", done);
    run.audio.addEventListener("error", done);
    run.audio.play().catch(done);
    return;
  }
  if (!("speechSynthesis" in window)) return done();
  const speech = new SpeechSynthesisUtterance(entry.spoken_text);
  const wanted = entry.voice.toLowerCase();
  const voice = wanted && speechSynthesis.getVoices().find((each) => each.name.toLowerCase().includes(wanted));
  if (voice) speech.voice = voice;
  speech.addEventListener("end", done);
  speech.addEventListener("error", done);
  speechSynthesis.speak(speech);
  // Some browsers never say that speech ended, so give up after the time it should have taken.
  run.timers.push(setTimeout(done, entry.spoken_text.length * 90 + 2000));
}

function silence(run) {
  run.timers.forEach(clearTimeout);
  if (run.audio) run.audio.pause();
  if ("speechSynthesis" in window) speechSynthesis.cancel();
}

function leave(run) {
  run.leaving = true;
  run.root.classList.add("leaving");
  run.timers.push(setTimeout(() => {
    finishedKey = run.key;
    stop();
    reportDone(run.key);
  }, LEAVE_MS));
}

function reportDone(key) {
  if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "done", key }));
}

function stop() {
  silence(showing);
  showing.root.remove();
  showing = null;
  document.documentElement.dataset.showing = "";
}

connect();
