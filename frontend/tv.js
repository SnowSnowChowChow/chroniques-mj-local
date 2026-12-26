/* Écran télé : reçoit la partie en direct et la met en scène. Aucune action de jeu ne part d'ici. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const show = (id, on) => $(id).classList.toggle("hidden", !on);
  const state = { view: null, options: { show: "auto", music: true, volume: 60 }, tracks: {}, ws: null, started: false };

  // ===================== PAROLES =====================
  // Une télé n'assume les voix qu'après le premier OK et le déblocage de Web Audio.
  let context = null, voice = null;
  const preview = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);

  function syncVoice() {
    const ready = context?.state === "running" && !document.hidden;
    if (state.ws?.readyState === 1) state.ws.send(ready ? "voice_on" : "voice_off");
    if (!ready) {
      voice?.stop();
      if (state.started && !preview && !document.hidden) {
        $("start").textContent = "Voix sur le PC · Appuyez sur OK pour les activer ici";
        show("start", true);
      }
    } else show("start", false);
  }

  function unlockVoice() {
    if (preview || context?.state === "running") return;
    try {
      if (!context || context.state === "closed") {
        context = new (window.AudioContext || window.webkitAudioContext)();
        voice = window.ChroniquesVoice.stream(context);
        context.onstatechange = syncVoice;
      }
      context.resume().then(syncVoice, syncVoice);
    } catch { syncVoice(); }
  }
  document.addEventListener("visibilitychange", syncVoice);
  const CHARS_PER_SECOND = 14;
  const PAGE = 210;
  let lines = [];
  let shown = "";

  function hear(evt) {
    if (evt.pcm_b64 && context?.state === "running" && !document.hidden) {
      try { evt.seconds = voice.play(evt); }
      catch {
        voice?.stop();
        context.close().catch(() => {});
        syncVoice();
      }
    }
    const now = performance.now() / 1000;
    const known = lines.find((l) => l.key === evt.key);
    if (known) {
      const late = lines.slice(lines.indexOf(known) + 1);
      known.end += evt.seconds;
      for (const l of late) { l.start += evt.seconds; l.end += evt.seconds; }
      return;
    }
    const start = Math.max(now, lines.length ? lines[lines.length - 1].end : 0);
    lines.push({ key: evt.key, speaker: evt.speaker, start, end: start + evt.seconds, pages: paginate(evt.text) });
  }

  function paginate(text) {
    const pages = [];
    for (const part of String(text || "").trim().split(/(?<=[.!?…»])\s+/)) {
      const words = part.length > PAGE ? part.split(/\s+/) : [part];
      for (const word of words) {
        const last = pages[pages.length - 1];
        if (last && last.length + word.length < PAGE) pages[pages.length - 1] = `${last} ${word}`;
        else pages.push(word);
      }
    }
    return pages.filter(Boolean);
  }

  function pageAt(line, now) {
    if (line.pages.length < 2) return line.pages[0] || "";
    const total = line.pages.reduce((n, p) => n + p.length, 0);
    const spoken = ((now - line.start) / Math.max(line.end - line.start, total / CHARS_PER_SECOND)) * total;
    let sum = 0;
    return line.pages.find((p) => (sum += p.length) > spoken) || line.pages[line.pages.length - 1];
  }

  function tick() {
    const now = performance.now() / 1000;
    lines = lines.filter((l) => l.end + 0.7 > now);
    const line = lines.find((l) => l.start <= now && l.end > now) || lines[0];
    const text = line ? pageAt(line, now) : "";
    const key = line ? `${line.speaker?.id || ""}|${text}` : "";
    if (key === shown) return;
    shown = key;
    show("words", Boolean(text));
    $("words").textContent = text;
    speakerFace(line?.speaker || null);
    music.duck(Boolean(line));
  }

  const faces = new Map();
  let faceId = "";
  function speakerFace(speaker) {
    const hide = !speaker || (state.options.show === "carte" && state.view?.combat);
    document.body.classList.toggle("speaking", !hide);
    show("face", !hide);
    if (hide) { faceId = ""; return; }
    if (faceId === speaker.id) return;
    faceId = speaker.id;
    standIn(speaker);
    const key = speaker.image || `${speaker.id}|${speaker.name}|${JSON.stringify(speaker.look)}`;
    if (!faces.has(key)) faces.set(key, speaker.image || svgUrl(window.TvArt.portrait(speaker.look, speaker.color)));
    const img = $("faceImg");
    img.onerror = () => { img.onerror = null; img.src = svgUrl(window.TvArt.portrait(speaker.look, speaker.color)); };
    img.src = faces.get(key);
    $("faceName").textContent = speaker.name;
    $("faceRole").textContent = speaker.role || "";
    document.body.style.setProperty("--voice", speaker.color || "#d9aa52");
    // Relance l'animation d'entrée quand la parole change de personnage.
    const box = $("face");
    box.style.animation = "none";
    void box.offsetWidth;
    box.style.animation = "";
  }

  // Personnage détouré : il se tient dans le décor du moment, teinté par la lumière du lieu.
  // Il est peint une fois dans un canvas, sans filtre permanent, pour ménager le Fire Stick.
  let bodyKey = "";
  function standIn(speaker) {
    const wanted = !state.view?.combat || state.options.show === "decor" ? speaker.cutout : "";
    const key = wanted ? `${wanted}|${sceneKey}` : "";
    if (key && key === bodyKey) return;
    bodyKey = key;
    const stand = (on) => {
      document.body.classList.toggle("standing", on);
      show("faceBody", on);
      show("faceImg", !on);
    };
    stand(false);
    if (!wanted) return;
    show("faceImg", false);
    const img = new Image();
    img.onerror = () => { if (bodyKey === key) { bodyKey = ""; stand(false); } };
    img.onload = async () => {
      const light = await placeLight();
      if (bodyKey !== key) return;
      const box = $("faceBody");
      const g = box.getContext("2d");
      const [w, h] = [(box.width = 672), (box.height = Math.round((672 * img.height) / img.width))];
      g.drawImage(img, 0, 0, w, h);
      g.globalCompositeOperation = "multiply";
      g.fillStyle = light;
      g.fillRect(0, 0, w, h);
      const ground = g.createLinearGradient(0, h * 0.55, 0, h);
      ground.addColorStop(0, "#fff");
      ground.addColorStop(1, "#59565e");
      g.fillStyle = ground;
      g.fillRect(0, 0, w, h);
      g.globalCompositeOperation = "destination-in";
      g.drawImage(img, 0, 0, w, h);
      g.globalCompositeOperation = "source-over";
      stand(true);
    };
    img.src = wanted;
  }

  /** Couleur moyenne du décor affiché, éclaircie : elle teinte sans noircir le visage. */
  let sceneImg = null;
  async function placeLight() {
    try {
      await sceneImg.decode();
      const c = document.createElement("canvas");
      [c.width, c.height] = [16, 9];
      const g = c.getContext("2d");
      g.drawImage(sceneImg, 0, 0, 16, 9);
      const px = g.getImageData(0, 0, 16, 9).data;
      const sum = [0, 0, 0];
      for (let i = 0; i < px.length; i += 4) for (let k = 0; k < 3; k++) sum[k] += px[i + k] / 144;
      const top = Math.max(...sum, 1);
      const bright = 0.72 + 0.28 * Math.min(1, top / 110);
      return `rgb(${sum.map((v) => Math.round(255 * bright * (0.55 + 0.45 * (v / top)))).join(",")})`;
    } catch { return "#ddd"; }
  }

  const svgUrl = (svg) => URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));

  // ===================== DÉCOR =====================
  const INDOORS = ["taverne", "forge", "salle", "grotte", "vaisseau"];
  let sceneKey = "";

  function drawScene(view) {
    const { place } = view;
    const indoors = INDOORS.includes(place.scene);
    const key = `${place.image}|${place.scene}|${place.name}|${indoors ? "" : view.light}`;
    if (key === sceneKey) return;
    sceneKey = key;
    const old = [...$("backdrop").children];
    const img = new Image();
    const drawn = () => svgUrl(window.TvArt.scene(place.scene, view.light, place.name));
    img.onload = () => requestAnimationFrame(() => {
      img.classList.add("on");
      setTimeout(() => old.forEach((el) => { if (el.src.startsWith("blob:")) URL.revokeObjectURL(el.src); el.remove(); }), 2000);
    });
    img.onerror = () => { img.onerror = null; img.src = drawn(); };
    img.src = place.image || drawn();
    sceneImg = img;
    $("backdrop").append(img);
  }

  // Pluie, neige et braises : peu de particules, 20 images par seconde, l'image du Fire Stick reste fluide.
  const sky = { kind: "", drops: [] };
  function setWeather(view) {
    const indoors = INDOORS.includes(view.place.scene);
    const kind = ["taverne", "forge"].includes(view.place.scene) ? "braises" : indoors || view.weather === "brume" ? "" : view.weather;
    show("mist", !indoors && view.weather === "brume");
    if (kind === sky.kind) return;
    sky.kind = kind;
    const n = { pluie: 110, neige: 80, braises: 26 }[kind] || 0;
    sky.drops = Array.from({ length: n }, () => ({ x: Math.random() * 960, y: Math.random() * 540, v: 0.5 + Math.random() }));
    $("weather").getContext("2d").clearRect(0, 0, 960, 540);
  }
  function drawWeather() {
    if (!sky.drops.length) return;
    const g = $("weather").getContext("2d");
    g.clearRect(0, 0, 960, 540);
    g.fillStyle = sky.kind === "braises" ? "#ffb35c" : "#eef3ff";
    g.strokeStyle = "#c9d8f0";
    g.globalAlpha = sky.kind === "pluie" ? 0.4 : 0.75;
    g.beginPath();
    for (const d of sky.drops) {
      if (sky.kind === "pluie") {
        d.y += 26 * d.v; d.x -= 4 * d.v;
        g.moveTo(d.x, d.y); g.lineTo(d.x + 3, d.y - 17 * d.v);
      } else if (sky.kind === "neige") {
        d.y += 1.8 * d.v; d.x += Math.sin(d.y / 26 + d.v * 9);
        g.moveTo(d.x + 2.4, d.y); g.arc(d.x, d.y, 1 + d.v * 1.2, 0, 7);
      } else {
        d.y -= 1.7 * d.v; d.x += Math.sin(d.y / 19 + d.v * 9) * 0.9;
        g.moveTo(d.x + 2, d.y); g.arc(d.x, d.y, 0.7 + d.v * 0.8, 0, 7);
      }
      if (d.y > 560) { d.y = -10; d.x = Math.random() * 1000; }
      if (d.y < -20) { d.y = 550; d.x = Math.random() * 960; }
    }
    if (sky.kind === "pluie") g.stroke(); else g.fill();
  }

  // ===================== CARTE DE COMBAT =====================
  function drawBattle(view) {
    const fight = state.options.show !== "decor" && view.combat;
    document.body.classList.toggle("fighting", Boolean(fight));
    show("battle", Boolean(fight));
    if (!fight) return;
    window.BattleMap.render($("battleMap"), fight, { canMove: false, big: true });
    $("round").textContent = fight.round;
    const now = Number(fight.turn_index || 0);
    // Dix lignes tiennent à l'écran : au-delà, les ennemis tombés laissent la place.
    const list = fight.combatants.map((c, i) => ({ ...c, now: i === now, out: !c.alive || c.hp <= 0 }));
    const rows = list.length > 10 ? list.filter((c) => !c.out).slice(0, 10) : list;
    $("order").replaceChildren(...rows.map((c) => {
      const pct = Math.max(0, Math.min(1, c.hp / Math.max(1, c.hp_max)));
      const li = document.createElement("li");
      li.className = `${c.now ? "now" : ""} ${c.out ? "out" : ""}`;
      const line = document.createElement("div");
      const name = document.createElement("span");
      name.textContent = `${c.kind === "player" ? "🛡️" : "⚔️"} ${c.name}`;
      const hp = document.createElement("span");
      hp.textContent = c.fled ? "En fuite" : `${c.yielded ? "Se rend · " : c.fleeing ? "Fuit · " : ""}${Math.max(0, c.hp)}/${c.hp_max}`;
      line.append(name, hp);
      const bar = document.createElement("div");
      bar.className = `bar ${pct <= 0.3 ? "low" : pct <= 0.6 ? "mid" : ""}`;
      bar.append(document.createElement("i"));
      bar.firstChild.style.width = `${pct * 100}%`;
      li.append(line, bar);
      return li;
    }));
  }

  function rollDice(rolls) {
    for (const r of rolls) {
      const good = r.is_critical_success || r.success === true;
      const bad = r.is_critical_failure || r.success === false;
      const box = document.createElement("div");
      box.className = good ? "good" : bad ? "bad" : "";
      const total = document.createElement("b");
      total.textContent = r.total;
      const verdict = r.is_critical_success ? "Critique !" : r.is_critical_failure ? "Échec critique" : good ? "Réussite" : bad ? "Échec" : "";
      const label = document.createElement("span");
      label.textContent = [verdict, r.label || r.expression].filter(Boolean).join(" · ");
      box.append(label, total);
      $("dice").append(box);
      setTimeout(() => box.remove(), 7000);
    }
    while ($("dice").children.length > 3) $("dice").firstChild.remove();
  }

  // ===================== MUSIQUE =====================
  const music = {
    mood: "", level: 1, now: null, last: "",
    wanted() { return state.started && state.options.music ? state.view?.music || "" : ""; },
    volume() { return (state.options.volume / 100) ** 1.6 * this.level; },
    duck(on) { this.level = on ? 0.32 : 1; },
    play(mood) {
      const list = state.tracks[mood] || [];
      if (!list.length) return null;
      const fresh = list.filter((u) => u !== this.last);
      const url = (fresh.length ? fresh : list)[Math.floor(Math.random() * (fresh.length || list.length))];
      this.last = url;
      const el = new Audio(url);
      el.volume = 0;
      const voice = { el, url, gain: 0, mood, ending: false, dead: false };
      el.onerror = () => { voice.dead = true; };
      el.play().catch(() => { voice.dead = true; });
      return voice;
    },
    voices: [],
    // Fondus à pas fixes : changement de lieu, reprise du morceau et baisse pendant les dialogues.
    step() {
      const want = this.wanted();
      const lead = this.voices[this.voices.length - 1];
      // Deux zones voisines peuvent partager un morceau : il continue sans coupure.
      if (lead && !lead.ending && (state.tracks[want] || []).includes(lead.url)) lead.mood = want;
      if (lead && (lead.mood !== want || lead.dead)) lead.ending = true;
      if (lead && !lead.ending && lead.el.duration && lead.el.duration - lead.el.currentTime < 3) lead.ending = true;
      const retry = lead?.dead ? performance.now() > (this.retryAt || 0) : true;
      if (want && (!lead || lead.ending) && retry) {
        const next = this.play(want);
        if (next) { this.voices.push(next); this.retryAt = performance.now() + 5000; }
      }
      const target = this.volume();
      for (const v of this.voices) {
        v.gain += ((v.ending ? 0 : 1) - v.gain) * 0.07;
        this.smooth = (this.smooth ?? target) + (target - (this.smooth ?? target)) * 0.08;
        v.el.volume = Math.max(0, Math.min(1, v.gain * this.smooth));
      }
      this.voices = this.voices.filter((v) => {
        const over = v.ending && (v.gain < 0.02 || v.dead || v.el.ended);
        if (over) { v.el.pause(); v.el.removeAttribute("src"); v.el.load(); }
        return !over;
      });
    },
  };

  function start() {
    unlockVoice();
    if (state.started) return;
    state.started = true;
    show("start", false);
    $("awake").play().catch(() => {});
    document.documentElement.requestFullscreen?.().catch(() => {});
    navigator.wakeLock?.request("screen").catch(() => {});
  }
  document.addEventListener("click", start);
  document.addEventListener("keydown", (ev) => { if (["Enter", " ", "MediaPlayPause"].includes(ev.key)) start(); });

  // ===================== LIAISON AVEC LE PC =====================
  function apply() {
    const view = state.view;
    if (!view) return;
    show("cover", false);
    show("start", !state.started || (!preview && context?.state !== "running"));
    $("placeName").textContent = view.place.name;
    $("clock").textContent = view.clock;
    drawScene(view);
    setWeather(view);
    drawBattle(view);
    faceId = "";
    shown = "";
    tick();
  }

  function receive(evt) {
    if (evt.type === "hello") state.tracks = evt.music;
    else if (evt.type === "options") { state.options = evt; apply(); }
    else if (evt.type === "view") { state.view = evt.view; apply(); }
    else if (evt.type === "speech") { hear(evt); tick(); }
    else if (evt.type === "stop") { voice?.stop(); lines = []; tick(); }
    else if (evt.type === "rolls") rollDice(evt.rolls);
  }

  function connect() {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws-tv`);
    state.ws = ws;
    ws.onopen = () => { show("lost", false); syncVoice(); };
    ws.onmessage = (ev) => receive(JSON.parse(ev.data));
    ws.onclose = () => { receive({type: "stop"}); show("lost", Boolean(state.view)); setTimeout(join, 2500); };
  }

  function cover(text, code = "", help = "") {
    show("cover", true);
    show("start", false);
    $("coverText").textContent = text;
    show("code", Boolean(code));
    $("code").textContent = code;
    $("coverHelp").textContent = help;
  }

  /** Demande un code tant que le MJ n'a pas autorisé cette télé, puis ouvre la liaison. */
  async function join() {
    try {
      const res = await fetch("/api/tv/pair", { method: "POST" });
      const info = await res.json();
      if (!res.ok) throw new Error(info.detail);
      if (info.approved) { connect(); return; }
      show("lost", false);
      cover("Sur le PC, cliquez sur 📺 Télé puis autorisez ce code :", info.code, "Une seule fois : la télé sera reconnue aux prochaines parties.");
      setTimeout(join, 2000);
    } catch (err) {
      if (!state.view) cover("Le PC de la table ne répond pas.", "", "Vérifiez que Chroniques est lancé. Nouvel essai automatique.");
      setTimeout(join, 4000);
    }
  }

  setInterval(tick, 120);
  setInterval(() => music.step(), 100);
  setInterval(drawWeather, 50);
  setInterval(() => { if (state.ws?.readyState === 1) state.ws.send("ping"); }, 20000);
  window.TvScreen = { receive, state, music, start }; // pour les essais
  join();
})();
