"use strict";

// The dev panel. Everything from a donation is written with textContent, never as HTML.

const RECONNECT_MS = 1000;
const PRESET_PEOPLE = ["sam", "alex", "jo", "mika", "robin", "kim"];
const PRESET_MESSAGES = [
  "thanks for the stream",
  "love the stream, keep it up!",
  "that last round was amazing, this one is for the pizza fund",
  "you have made my evenings better for a whole year. thank you!",
];
const STATE_LABELS = { playing: "on screen", waiting: "waiting", played: "played", skipped: "skipped", cleared: "cleared", timeout: "timed out" };

const byId = (id) => document.getElementById(id);
const form = byId("donation-form");
let state = null;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setOptions(select, values) {
  const keep = select.value;
  if ([...select.options].map((option) => option.value).join() === values.join()) return;
  select.replaceChildren(...values.map((value) => new Option(value, value)));
  select.value = values.includes(keep) ? keep : values.includes("test") ? "test" : values[0];
}

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws?role=panel`);
  socket.addEventListener("open", () => setPill(byId("connection"), true, "connected"));
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "state") render(message);
  });
  socket.addEventListener("close", () => {
    setPill(byId("connection"), false, "not connected");
    setTimeout(connect, RECONNECT_MS);
  });
}

function setPill(node, on, text) {
  node.textContent = text;
  node.classList.toggle("on", on);
  node.classList.toggle("off", !on);
}

async function post(path, body) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error || `HTTP ${response.status}`);
  return answer;
}

async function send(donation) {
  const result = byId("result");
  try {
    const answer = await post("/api/donations", donation);
    result.className = "note";
    result.textContent = `Queued: ${answer.headline}. Tier ${answer.tier.name}, ${answer.tier.effect}. Speech: ${answer.reason}.`;
  } catch (error) {
    result.className = "error";
    result.textContent = `Refused: ${error.message}`;
  }
}

function render(next) {
  state = next;
  setPill(byId("obs"), state.overlays > 0, state.overlays > 0 ? `OBS overlay: connected (${state.overlays})` : "OBS overlay: not connected");
  byId("session").textContent = state.session
    ? `Donations are logged to session ${state.session}.`
    : "No open session, so donations are not logged. Start one with: hub session new <title>";
  byId("sound-warning").hidden = !(state.overlays > 0 && byId("sound").checked);

  setOptions(form.elements.platform, Object.keys(state.platform_kinds));
  renderKinds();
  renderPresets();
  renderQueue();
  renderRules();

  byId("engine-name").textContent = state.engine.active;
  byId("engine-setting").textContent = state.engine.setting;
  byId("engine-note").textContent = state.engine.note;

  const pause = byId("pause");
  pause.dataset.action = state.paused ? "resume" : "pause";
  pause.textContent = state.paused ? "Resume" : "Pause";
  pause.classList.toggle("primary", state.paused);
}

function renderKinds() {
  if (!state) return;
  setOptions(form.elements.kind, state.platform_kinds[form.elements.platform.value]);
  const unit = state.unit_kinds[form.elements.kind.value];
  form.elements.currency.disabled = Boolean(unit);
  form.elements.currency.title = unit ? `${form.elements.kind.value} are counted, not paid in a currency` : "";
}

function presetAmount(tiers, index) {
  if (tiers[index].min_usd > 0) return tiers[index].min_usd;
  const ceiling = index + 1 < tiers.length ? tiers[index + 1].min_usd : Infinity;
  const speaks = state.rules.speak_min_usd;
  if (speaks > 0 && speaks < ceiling) return speaks;
  return ceiling === Infinity ? 1 : ceiling / 2;
}

function renderPresets() {
  const tiers = state.rules.tiers;
  const signature = JSON.stringify([tiers, state.rules.speak_min_usd]);
  const holder = byId("presets");
  if (holder.dataset.signature === signature) return;
  holder.dataset.signature = signature;
  holder.replaceChildren(...tiers.map((tier, index) => {
    const amount = presetAmount(tiers, index);
    const button = element("button", `preset ${tier.effect}`, `${tier.name} · $${amount}`);
    button.type = "button";
    button.dataset.tier = tier.name;
    button.title = `${tier.effect}, ${tier.seconds} s`;
    button.addEventListener("click", () => send({
      platform: "test",
      kind: "tip",
      amount,
      currency: "USD",
      user: PRESET_PEOPLE[index % PRESET_PEOPLE.length],
      message: PRESET_MESSAGES[index % PRESET_MESSAGES.length],
    }));
    return button;
  }));
}

function entryItem(entry) {
  const item = element("li", `entry ${entry.state}`);
  const top = element("div", "entry-top");
  top.append(element("span", `badge ${entry.state}`, STATE_LABELS[entry.state] || entry.state), element("strong", "", entry.headline));
  item.append(top);
  if (entry.message) item.append(element("div", "entry-message", entry.message));
  if (entry.message_hidden) item.append(element("div", "entry-message hidden-message", "message hidden: it has a blocked word"));
  const value = entry.value_usd === null ? "no dollar estimate" : `about $${entry.value_usd.toFixed(2)}`;
  item.append(element("div", "entry-facts", `${entry.donation.platform} ${entry.donation.kind} · ${value} · ${entry.tier.name} tier, ${entry.tier.effect} · speech: ${entry.reason}`));
  return item;
}

function renderQueue() {
  const live = (state.current ? [state.current] : []).concat(state.waiting);
  const queue = byId("queue");
  queue.replaceChildren(...live.map(entryItem));
  if (live.length === 0) queue.append(element("li", "empty", state.paused ? "Paused. Nothing is waiting." : "Nothing is playing or waiting."));
  const history = byId("history");
  history.replaceChildren(...state.history.map(entryItem));
  if (state.history.length === 0) history.append(element("li", "empty", "No alerts yet."));
}

function renderRules() {
  const rules = state.rules;
  byId("tiers").tBodies[0].replaceChildren(...rules.tiers.map((tier) => {
    const row = element("tr");
    row.append(
      element("td", "", tier.name),
      element("td", "", `$${tier.min_usd}`),
      element("td", "", tier.effect),
      element("td", "", String(tier.seconds)),
      element("td", "", tier.speak ? "yes" : "no"),
    );
    return row;
  }));
  const facts = [
    ["Speaks from", `$${rules.speak_min_usd}`],
    ["Longest spoken text", `${rules.max_spoken_chars} characters`],
    ["Voice", rules.voice || "the engine default"],
    ["Cooldown per person", `${rules.cooldown_seconds} s`],
    ["Blocked words", rules.blocked_words.length ? rules.blocked_words.join(", ") : "none"],
    ["Name shown for a blocked name", rules.hidden_name],
    ["Spoken", rules.spoken],
  ].concat(Object.entries(rules.headlines).map(([kind, template]) => [`Headline, ${kind}`, template]));
  byId("rules").replaceChildren(...facts.flatMap(([name, value]) => [element("dt", "", name), element("dd", "", value)]));

  const file = state.rules_file;
  byId("rules-path").textContent = file.path;
  byId("rules-missing").textContent = file.exists ? "" : "(not there yet: run `hub data init`, or copy data.example/alerts/rules.toml.example to this path)";
  byId("rules-default").textContent = file.default;
  const error = byId("rules-error");
  error.hidden = !file.error;
  error.textContent = file.error ? `Your rules file has a mistake, so the last good rules stay in effect. ${file.error}` : "";
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = form.elements;
  const donation = {
    platform: fields.platform.value,
    kind: fields.kind.value,
    amount: Number(fields.amount.value),
    user: fields.user.value,
    message: fields.message.value,
    count: Number(fields.count.value),
  };
  if (!fields.currency.disabled) donation.currency = fields.currency.value;
  send(donation);
});
form.elements.platform.addEventListener("change", renderKinds);
form.elements.kind.addEventListener("change", renderKinds);

document.querySelectorAll("button[data-action]").forEach((button) => {
  button.addEventListener("click", () => post("/api/control", { action: button.dataset.action }).catch((error) => {
    byId("result").className = "error";
    byId("result").textContent = `Refused: ${error.message}`;
  }));
});

// The preview is the real overlay page in a frame, scaled down from 1920x1080.
const frame = byId("overlay-frame");
const sound = byId("sound");
function loadPreview() {
  frame.src = `/overlay?preview=1&sound=${sound.checked ? 1 : 0}`;
  if (state) byId("sound-warning").hidden = !(state.overlays > 0 && sound.checked);
}
sound.checked = localStorage.getItem("alerts-preview-sound") !== "0";
sound.addEventListener("change", () => {
  localStorage.setItem("alerts-preview-sound", sound.checked ? "1" : "0");
  loadPreview();
});
new ResizeObserver(([box]) => frame.style.setProperty("--scale", String(box.contentRect.width / 1920))).observe(byId("preview"));

loadPreview();
connect();
