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
    show("ending", Boolean(state.view?.ending) && !line); // le bilan attend la dernière phrase de l'épilogue
    if (line?.speaker) stage.heard(line.speaker, now);
    stage.update(line, now);
    chart.step(now);
    const text = line ? pageAt(line, now) : "";
    const key = line ? `${line.speaker?.id || ""}|${text}` : "";
    if (key === shown) return;
    shown = key;
    show("words", Boolean(text));
    $("said").textContent = text;
    show("who", Boolean(line?.speaker));
    $("whoName").textContent = line?.speaker?.name || "";
    $("whoRole").textContent = line?.speaker?.role || "";
    document.body.classList.toggle("speaking", Boolean(line?.speaker));
    if (line?.speaker) document.body.style.setProperty("--voice", line.speaker.color || "#d9aa52");
    music.duck(Boolean(line));
  }

  // ===================== PERSONNAGES PRÉSENTS =====================
  // Le moteur dit qui est là ; ils restent à l'écran tant qu'il ne les fait pas partir, qu'ils parlent ou non.
  const HOLD = 4; // secondes pendant lesquelles celui qui se tait garde le premier plan
  const CALL = 60; // un appel sans un mot depuis une minute est fini, même si personne n'a raccroché
  const MOST = { heroes: 8, npcs: 6 };
  const stage = {
    actors: new Map(), // identifiant → figure affichée
    guests: new Map(), // figurants que le récit fait parler sans que le moteur les ait placés
    spoke: new Map(), // identifiant → dernier instant de parole
    focus: "", focusAt: -99, hero: "", place: "", key: "",

    find(person) {
      const { heroes = [], npcs = [] } = state.view?.cast || {};
      const all = [...heroes, ...npcs];
      return all.find((p) => p.id === person.id) || all.find((p) => p.name === person.name)
        || [...this.guests.values()].find((g) => g.person.name === person.name)?.person;
    },

    heard(person, now) {
      let known = this.find(person);
      if (!known) {
        // Celui que le moteur vient de faire sortir finit sa phrase puis part ; un figurant reste jusqu'au prochain lieu.
        const leaving = this.actors.has(person.id);
        this.guests.set(person.id, { person, leaving });
        if (this.guests.size > 3) this.guests.delete(this.guests.keys().next().value);
        known = person;
      }
      known.name = person.name; // il s'est fait connaître en parlant
      this.focus = known.id;
      this.focusAt = now;
      this.spoke.set(known.id, now);
    },

    /** On a raccroché : l'appareil quitte l'écran une fois la dernière phrase dite. */
    hangUp() {
      for (const g of this.guests.values()) if (g.person.call) g.leaving = true;
    },

    /** Au-delà de quelques têtes, on garde ceux qui ont parlé le plus récemment, sans changer l'ordre des autres. */
    keep(list, most) {
      if (list.length <= most) return list;
      const rank = (p) => (p.id === this.focus || p.id === this.hero ? 1e9 : this.spoke.get(p.id) || 0);
      const best = new Set([...list].sort((a, b) => rank(b) - rank(a)).slice(0, most));
      return list.filter((p) => best.has(p));
    },

    update(line, now) {
      const view = state.view;
      if (!view) return;
      const pending = new Set(lines.filter((l) => l.speaker).map((l) => this.find(l.speaker)?.id));
      const place = `${view.campaign.id}|${view.place.id}`;
      for (const [id, g] of this.guests) {
        const moved = place !== this.place || (now - this.spoke.get(id) > (g.leaving ? HOLD : g.person.call ? CALL : Infinity));
        const back = view.cast.npcs.some((p) => p.id === id || p.name === g.person.name);
        if (back || (moved && !pending.has(id))) this.guests.delete(id);
      }
      if (!pending.size) this.place = place;

      // Le narrateur ne met personne en avant ; un silence laisse le dernier interlocuteur en place un instant.
      const talking = line ? Boolean(line.speaker) : now - this.focusAt < HOLD;
      const focus = talking ? this.focus : line ? "" : this.waiting ? this.hero : "";
      const fight = document.body.classList.contains("fighting");
      const heroes = this.keep(view.cast.heroes, MOST.heroes);
      const everyone = [...view.cast.npcs, ...[...this.guests.values()].map((g) => g.person)];
      const npcs = this.keep(everyone, MOST.npcs);
      const key = JSON.stringify([fight, focus, this.hero, state.options.show, sceneKey,
        [...heroes, ...npcs].map((p) => [p.id, p.name, p.cutout, p.image, p.out])]);
      if (key === this.key) return;
      this.key = key;
      const hidden = everyone.length - npcs.length;
      show("more", hidden > 0 && !fight);
      $("more").textContent = `et ${hidden} autre${hidden > 1 ? "s" : ""}`;
      this.arrange(heroes, npcs, focus, fight);
    },

    arrange(heroes, npcs, focus, fight) {
      const total = heroes.length + npcs.length;
      const crowd = Math.max(heroes.length, npcs.length);
      const size = crowd <= 2 ? 1 : crowd === 3 ? 0.92 : crowd === 4 ? 0.86 : 0.8;
      const wide = 28 * size; // largeur d'une image, en centièmes de la largeur de l'écran
      const share = !npcs.length ? 1 : !heroes.length ? 0 : Math.max(0.36, Math.min(0.64, heroes.length / total));
      const sides = [[heroes, 3, 3 + 94 * share], [npcs, 3 + 94 * share, 97]];
      const gone = new Set(this.actors.keys());
      for (const [list, from, to] of sides) {
        const step = list.length > 1 ? Math.min(20 * size, (to - from - wide * 0.62) / (list.length - 1)) : 0;
        const first = (from + to) / 2 - (step * (list.length - 1)) / 2;
        list.forEach((p, i) => {
          gone.delete(p.id);
          const main = p.id === focus;
          // En dialogue, le héros qui vient d'agir reste éclairé face à celui qui lui répond.
          const lit = !focus || main || p.id === this.hero;
          const at = fight ? { x: 84, y: -15, s: 0.4 } : { x: first + step * i, y: 0, s: size * (main ? 1.16 : 1) };
          // En combat, les autres s'effacent sur place : seul celui qui parle passe au coin de la carte.
          const a = this.actor(p, at, fight && !main);
          a.el.style.zIndex = main ? 40 : lit && focus ? 30 : 20 - Math.abs(i - (list.length - 1) / 2);
          a.el.style.setProperty("--tag", `${Math.max(6, Math.min(16, step || 16))}vw`);
          a.el.classList.toggle("on", !fight || (main && state.options.show !== "carte"));
          a.el.classList.toggle("dim", !lit);
          a.el.classList.toggle("focus", main);
          a.el.classList.toggle("out", Boolean(p.out));
          a.tag.textContent = p.name;
          this.paint(a, p, total > 5 ? 512 : 672);
        });
      }
      for (const id of gone) {
        const a = this.actors.get(id);
        this.actors.delete(id);
        a.el.classList.remove("on");
        setTimeout(() => a.el.remove(), 700);
      }
    },

    actor(p, at, stay = false) {
      let a = this.actors.get(p.id);
      const place = (el) => {
        el.style.setProperty("--x", `${at.x.toFixed(2)}vw`);
        el.style.setProperty("--y", `${at.y}vh`);
        el.style.setProperty("--s", at.s.toFixed(3));
      };
      if (!a) {
        const el = document.createElement("figure");
        el.className = "actor";
        const [dark, lit] = [document.createElement("canvas"), document.createElement("canvas")];
        lit.className = "lit";
        const tag = document.createElement("figcaption");
        el.append(dark, lit, tag);
        a = { el, dark, lit, tag, painted: "" };
        this.actors.set(p.id, a);
        place(el);
        $("stage").append(el);
        void el.offsetWidth; // l'entrée se fait en fondu, depuis sa place
      }
      if (stay) return a;
      const unseen = !a.el.classList.contains("on");
      if (unseen) a.el.style.transition = "none"; // invisible : il réapparaît à sa place, sans traverser l'écran
      place(a.el);
      if (unseen) { void a.el.offsetWidth; a.el.style.transition = ""; }
      return a;
    },

    /** Les images se décodent une par une : le Fire Stick n'a qu'un gigaoctet. L'ancienne reste visible en attendant. */
    paint(a, p, width) {
      const key = `${p.call ? `${p.call}${p.name}` : p.cutout || p.image || JSON.stringify(p.look)}|${sceneKey}|${width}`;
      if (a.painted === key) return;
      a.painted = key;
      this.work = (this.work || Promise.resolve()).then(async () => {
        if (a.painted !== key || !a.el.isConnected) return;
        const light = await placeLight();
        for (const [src, cut] of [[p.cutout, true], [p.image, false], ["", false]]) {
          if (!src && src !== "") continue;
          const url = src || svgUrl(p.call ? window.TvArt.device(p.call, p.name) : window.TvArt.portrait(p.look, p.color));
          try {
            const img = new Image();
            img.src = url;
            await img.decode();
            if (a.painted === key) (p.call ? this.device : cut ? this.standing : this.medal).call(this, a, img, width, light, p.color);
            return;
          } catch { /* image absente ou illisible : on essaie la suivante */ }
          finally { if (!src) URL.revokeObjectURL(url); }
        }
      }).catch(() => {});
    },

    /** Personnage détouré, teinté par la lumière du lieu, le bas fondu dans l'ombre. */
    standing(a, img, w, light) {
      const h = Math.round((w * 9) / 7);
      const g = this.sheet(a.lit, w, h);
      const k = Math.min(w / img.width, h / img.height);
      const box = [(w - img.width * k) / 2, h - img.height * k, img.width * k, img.height * k];
      g.drawImage(img, ...box);
      g.globalCompositeOperation = "multiply";
      g.fillStyle = light;
      g.fillRect(0, 0, w, h);
      const ground = g.createLinearGradient(0, h * 0.55, 0, h);
      ground.addColorStop(0, "#fff");
      ground.addColorStop(1, "#59565e");
      g.fillStyle = ground;
      g.fillRect(0, 0, w, h);
      g.globalCompositeOperation = "destination-in";
      g.drawImage(img, ...box);
      const fade = g.createLinearGradient(0, h * 0.88, 0, h);
      fade.addColorStop(0, "#000");
      fade.addColorStop(1, "transparent");
      g.fillStyle = fade;
      g.fillRect(0, 0, w, h);
      this.shade(a, w, h);
      a.el.style.setProperty("--head", this.top(a.dark, w, h));
    },

    /** Sans silhouette, le portrait tient dans un médaillon à hauteur de visage. */
    medal(a, img, w, _light, color) {
      const h = Math.round((w * 9) / 7);
      const g = this.sheet(a.lit, w, h);
      const [r, cx, cy] = [w * 0.29, w / 2, w * 0.4];
      g.save();
      g.beginPath();
      g.arc(cx, cy, r, 0, 7);
      g.fillStyle = "#1b1d29";
      g.fill();
      g.clip();
      const k = (2 * r) / Math.min(img.width, img.height);
      g.drawImage(img, cx - (img.width * k) / 2, cy - r, img.width * k, img.height * k);
      g.restore();
      g.lineWidth = w * 0.014;
      g.strokeStyle = color || "#d9aa52";
      g.beginPath();
      g.arc(cx, cy, r, 0, 7);
      g.stroke();
      this.shade(a, w, h);
      a.el.style.setProperty("--head", (100 * (cy - r)) / h);
    },

    /** Une voix au téléphone ou dans un haut-parleur : l'appareil, sans cadre ni visage. */
    device(a, img, w) {
      const h = Math.round((w * 9) / 7);
      const side = w * 0.86;
      this.sheet(a.lit, w, h).drawImage(img, (w - side) / 2, h * 0.1, side, side);
      this.shade(a, w, h);
      a.el.style.setProperty("--head", 13);
    },

    sheet(canvas, w, h) {
      [canvas.width, canvas.height] = [w, h];
      return canvas.getContext("2d");
    },
    shade(a, w, h) {
      const g = this.sheet(a.dark, w, h);
      g.drawImage(a.lit, 0, 0);
      g.globalCompositeOperation = "source-atop";
      g.fillStyle = "#0a0b1299";
      g.fillRect(0, 0, w, h);
    },
    /** Hauteur du sommet du crâne, en pour cent : le nom se pose juste au-dessus. */
    top(canvas, w, h) {
      const c = document.createElement("canvas");
      const g = this.sheet(c, 28, 36);
      g.drawImage(canvas, 0, 0, 28, 36);
      const px = g.getImageData(0, 0, 28, 36).data;
      for (let y = 0; y < 36; y++) for (let x = 8; x < 20; x++) if (px[(y * 28 + x) * 4 + 3] > 90) return ((100 * y) / 36).toFixed(1);
      return 0;
    },
  };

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

  // ===================== CARTE DES LIEUX =====================
  // Elle s'ouvre seule quand un lieu s'ajoute ou que le groupe arrive quelque part, mais jamais pendant que quelqu'un parle.
  const chart = {
    known: null, campaign: "", place: "", fresh: new Set(), due: false, until: 0, quietSince: 0, on: false,
    SHOWN: 11, // secondes à l'écran
    note(view) {
      const places = view.atlas?.places || [];
      const ids = new Set(places.map((p) => p.id));
      if (this.campaign !== view.campaign.id || !this.known) {
        [this.campaign, this.due] = [view.campaign.id, false];
        this.fresh.clear();
      } else {
        const added = places.filter((p) => !this.known.has(p.id));
        added.forEach((p) => this.fresh.add(p.id));
        for (const id of this.fresh) if (!ids.has(id)) this.fresh.delete(id); // tour annulé
        if (added.length || view.place.id !== this.place) this.due = true;
        if (this.on) this.draw();
      }
      this.known = ids;
      this.place = view.place.id;
    },
    ask() { this.due = true; this.quietSince = 0; stage.waiting = false; },
    draw() {
      const atlas = state.view.atlas;
      const names = atlas.places.filter((p) => this.fresh.has(p.id)).map((p) => p.name);
      $("chartTitle").textContent = !names.length ? "Les lieux que vous connaissez"
        : names.length > 2 ? `${names.length} nouveaux lieux sur la carte` : `Sur la carte : ${names.join(" et ")}`;
      $("chartSheet").replaceChildren(window.Atlas.draw(atlas, { least: [5, 3], fresh: this.fresh }));
    },
    step(now) {
      const busy = lines.length > 0;
      if (busy) this.quietSince = now;
      const blocked = busy || !state.view?.atlas?.places.length || state.view.combat || state.view.ending;
      if (this.on) {
        if (!blocked && now < this.until) return;
        // Coupée trop tôt par une voix : elle reviendra au prochain silence.
        if (this.until - now < this.SHOWN - 4) { this.due = false; this.fresh.clear(); }
        this.on = false;
        $("chart").classList.remove("on");
        $("place").classList.remove("behind");
        return;
      }
      // Le MJ réfléchit encore après une action : on lui laisse le temps de répondre.
      if (!this.due || blocked || now - this.quietSince < (stage.waiting ? 25 : 2.5)) return;
      this.draw();
      this.until = now + this.SHOWN;
      this.on = true;
      $("chart").classList.add("on");
      $("place").classList.add("behind"); // Le but et les sorties se liraient à travers la carte.
    },
  };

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
    $("goal").textContent = view.goal ? `But : ${view.goal}` : "";
    show("goal", Boolean(view.goal));
    $("ways").textContent = view.ways?.length ? `On peut aller : ${[...view.ways, ...(view.more ? ["et ailleurs, demandez au MJ"] : [])].join(" · ")}`
      : view.more ? "Pour partir, demandez au MJ où l'on peut aller." : "";
    show("ways", Boolean(view.ways?.length || view.more));
    drawScene(view);
    setWeather(view);
    drawBattle(view);
    drawEnding(view.ending);
    shown = "";
    tick();
  }

  function drawEnding(end) {
    if (!end) return;
    $("endingHeadline").textContent = end.headline;
    $("endingStats").textContent = `${end.days} jour${end.days > 1 ? "s" : ""} · ${end.turns} tours · ${end.clues[0]} indices sur ${end.clues[1]} · `
      + `${end.places[0]} lieux sur ${end.places[1]}`;
    $("endingDeeds").textContent = end.deeds.length ? `Vos actes marquants : ${end.deeds.join(", ")}` : "";
    $("endingHeroes").textContent = end.heroes.map((h) => `${h.name}, niveau ${h.level}${h.alive ? "" : ", mort"}`).join(" · ");
  }

  function receive(evt) {
    if (evt.type === "hello") state.tracks = evt.music;
    else if (evt.type === "options") { state.options = evt; apply(); }
    else if (evt.type === "view") { state.view = evt.view; chart.quietSince = performance.now() / 1000; chart.note(evt.view); apply(); }
    else if (evt.type === "hero") { stage.hero = evt.id; stage.waiting = true; tick(); }
    else if (evt.type === "speech") { stage.waiting = false; hear(evt); if (evt.hangup) stage.hangUp(); tick(); }
    else if (evt.type === "hangup") stage.hangUp();
    else if (evt.type === "stop") { voice?.stop(); lines = []; tick(); }
    else if (evt.type === "rolls") rollDice(evt.rolls);
    else if (evt.type === "atlas") chart.ask();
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
  window.TvScreen = { receive, state, music, start, stage, chart }; // pour les essais
  join();
})();
