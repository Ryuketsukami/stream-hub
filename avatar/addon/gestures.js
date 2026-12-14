// Plays gestures inside the avatar engine's page. The page server adds this script to the engine's page and
// patches four lines of the engine so that it calls in here (avatar/gestures.py, PATCHES):
//   frame(F, body, time)   once per drawn frame, after the engine copied its smoothed values into F
//   by                     pixels added to the target of the body's rise and sink (positive is down)
//   layer[name]            while set, the alpha of that layer, instead of the engine's own (a hidden layer shown)
//   fade[name]             while set, a factor on the engine's own alpha of that layer (a layer faded out)
//   angle[id]              while set, the angle in radians of that swinging part
// A gesture is data: {seconds, moves: [{move, ...}]}. The definitions come from /hub/gestures.json and the fired
// names from /hub/gestures/poll, both answered by the page server.
(() => {
  const model = new URLSearchParams(location.search).get('model') || '';
  const G = (window.__hubGesture = { by: 0, layer: {}, fade: {}, angle: {}, frames: 0, defs: {}, active: [], frame, fire });
  const TAU = Math.PI * 2, DEG = Math.PI / 180, FADE = 0.12;
  const clamp01 = (x) => Math.min(1, Math.max(0, x));
  const smooth = (x) => { x = clamp01(x); return x * x * (3 - 2 * x); };
  const hold = (u) => smooth(u / 0.22) * smooth((1 - u) / 0.28);   // rises, stays, falls back to 0
  const edge = (u) => smooth(u / 0.12) * smooth((1 - u) / 0.12);   // for swings: only the ends are softened
  let actLeft = 0, actAdded = 0;

  function fire(name) {
    const gesture = G.defs[name];
    if (!gesture) return false;
    G.active = G.active.filter((a) => a.name !== name);   // the same gesture again starts it over
    G.active.push({ name, gesture, t0: null });
    return true;
  }

  function frame(F, body, time) {
    const now = time / 1000;
    G.frames++;
    G.by = 0; G.layer = {}; G.fade = {}; G.angle = {};
    let act = 0;
    for (const a of G.active) {
      if (a.t0 === null) a.t0 = now;
      const t = now - a.t0, total = a.gesture.seconds;
      a.done = t >= total || t < 0;
      if (a.done) continue;
      for (const m of a.gesture.moves) {
        const s0 = m.start || 0, s1 = Math.min(m.end || total, total);
        if (t < s0 || t >= s1 || s1 <= s0) continue;
        const u = (t - s0) / (s1 - s0), n = m.times || 1;
        if (m.move === 'nod') F.pitch -= (m.degrees || 12) * (0.5 - 0.5 * Math.cos(TAU * n * u)) * Math.pow(0.8, Math.floor(n * u));
        else if (m.move === 'shake') F.yaw += (m.degrees || 12) * Math.sin(TAU * n * u) * edge(u);
        else if (m.move === 'tilt') F.roll += (m.degrees || 12) * (m.times ? Math.sin(TAU * n * u) * edge(u) : hold(u));   // with `times`: to one side, then the other
        else if (m.move === 'look') { F.yaw += (m.yaw || 0) * hold(u); F.pitch += (m.pitch || 0) * hold(u); }
        else if (m.move === 'lean') F.bodyX += (m.amount || 0.6) * Math.sin(TAU * n * u) * edge(u);
        else if (m.move === 'bounce') G.by += (m.pixels || 60) * (0.5 - 0.5 * Math.cos(TAU * n * u));
        else if (m.move === 'shrug') act += (m.pixels || 8) * Math.abs(Math.sin(Math.PI * n * u)) * edge(u);
        else if (m.move === 'show' || m.move === 'hide') {
          const w = smooth((t - s0) / FADE) * smooth((s1 - t) / FADE);
          // two gestures on one layer: the more shown wins for `show`, the fades multiply for `hide`
          for (const name of m.layers || []) {
            if (m.move === 'show') G.layer[name] = Math.max(G.layer[name] || 0, w);
            else G.fade[name] = (G.fade[name] === undefined ? 1 : G.fade[name]) * (1 - w);
          }
        } else if (m.move === 'swing' && m.part) G.angle[m.part] = ((m.offset || 0) + (m.degrees || 10) * Math.sin(TAU * n * u) * edge(u)) * DEG;
      }
    }
    G.active = G.active.filter((a) => !a.done);
    // body.act lifts the upper body. The engine writes it only in its demo mode, so take back what was added
    // last frame unless the engine has written a new value since.
    if (act || actAdded) {
      const base = body.act === actLeft ? body.act - actAdded : body.act;
      body.act = actLeft = base + act;
      actAdded = act;
    }
  }

  async function ask(path) {
    const answer = await fetch(path, { cache: 'no-store' });
    if (!answer.ok) throw new Error(path + ' ' + answer.status);
    return answer.json();
  }
  async function loadDefs() { G.defs = await ask('/hub/gestures.json?model=' + encodeURIComponent(model)); }

  // The server numbers the fired gestures and names its own start (epoch). A page sends back both, so a server
  // that started again knows the page's number is from before and answers with everything fired since its start.
  let seen = -1, epoch = '', busy = false;
  async function poll() {
    if (busy) return;
    busy = true;
    try {
      const news = await ask('/hub/gestures/poll?after=' + seen + '&epoch=' + epoch);
      seen = news.seq; epoch = news.epoch || '';
      for (const name of news.fired) {
        if (!G.defs[name]) await loadDefs().catch(() => {});   // a gesture added to character.toml while the page is open
        fire(name);
      }
    } catch (error) { /* the server is away; the next poll tries again */ }
    busy = false;
  }
  G.poll = poll;
  if (typeof fetch === 'function' && typeof location !== 'undefined' && /^https?:$/.test(location.protocol)) {
    loadDefs().catch(() => {});
    setInterval(poll, 150);
  }
})();
