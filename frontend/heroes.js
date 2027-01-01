// Choisir, prendre ou créer son héros, puis utiliser sa magie. Les règles viennent du serveur (backend/srd.py).
window.Heroes = (() => {
  const STATS = ["FOR", "DEX", "CON", "INT", "SAG", "CHA"];
  const COLORS = ["#d48a53", "#6da38c", "#7b9acc", "#e0c36a", "#a3563f", "#7fa650", "#c77bb0", "#9b8ad6"];
  const $ = (id) => document.getElementById(id);
  let app; // { api, state, toast, esc, playerMode, selected, joined, pick, send }
  let books = {}; // les règles de chaque monde : fantasy, cyberpunk et Trottemenus
  let rules;
  const WORDS = {
    species: "Votre espèce", class: "Votre classe", small: "Tours de magie, à volonté", spells: "Sorts", magic: "Magie et capacités",
    slots: "Emplacements de sorts : ils reviennent après une nuit", coin: "or", money: "pièces d'or", potion: "🧪 Potion soin", item: "potion",
    remedy: "Potion ou sort d'aide pour", drink: "Je bois une potion de soin !", give: "Je fais boire une potion de soin à", name_hint: "Ex : Goubix",
    look_hint: "Ex : petit et maigre, cheveux roux en bataille, cicatrice sur la joue, long manteau rouge, un corbeau sur l'épaule, sourire moqueur",
  };
  const world = () => {
    const genre = app.state.snapshot?.campaign?.genre || "";
    return /cyber\s?-?punk/i.test(genre) ? "cyber" : /trottemenus?|hommes?[- ]rats?/i.test(genre) ? "rats" : "fantasy";
  };
  const words = () => ({ ...WORDS, ...books[world()]?.words });
  let draft;

  const sign = (n) => (n >= 0 ? `+${n}` : `${n}`);
  const cls = () => rules.classes.find((c) => c.id === draft.class_id);
  const species = () => rules.species.find((s) => s.id === draft.species_id);
  const kit = () => cls().kits.find((k) => k.id === draft.kit);
  const post = (path, body = {}) =>
    app.api(`/api/campaigns/${app.state.campaignId}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  const hide = (id) => $(id).classList.add("hidden");
  const show = (id) => $(id).classList.remove("hidden");
  const everyone = () => [...(app.state.snapshot?.players || []), ...(app.state.snapshot?.idle_players || [])];

  function portrait(p, big = false) {
    const face = p.portrait || p.image;
    return face
      ? `<img class="hero-face ${big ? "big" : ""}" src="${app.esc(face)}" alt="Portrait de ${app.esc(p.name)}" />`
      : `<div class="avatar-dot ${big ? "big" : ""}" style="background:${app.esc(p.avatar_color || "#d4a853")}" aria-hidden="true">${app.esc(p.name.slice(0, 2).toUpperCase())}</div>`;
  }

  // Un seul envoi à la fois : deux appuis ne créent pas deux héros.
  let busy = false;
  async function once(work) {
    if (busy) return;
    busy = true;
    try {
      await work();
    } catch (err) {
      app.toast(err.message);
    } finally {
      busy = false;
    }
  }

  // ---------- Rejoindre la table ----------
  function renderJoin() {
    const list = everyone();
    $("joinPlayerGrid").innerHTML = list
      .map((p) => {
        const own = app.playerMode && p.id === app.state.selectedPlayerId;
        const taken = p.claimed && !own;
        return `<button type="button" class="hero-choice" data-pick-pj="${p.id}" ${taken ? "disabled" : ""}>
          ${portrait(p)}<span><strong>${app.esc(p.name)}</strong><small>${app.esc(p.race)} · ${app.esc(p.archetype)}${own ? " · vous" : taken ? " · déjà pris" : ""}</small></span></button>`;
      })
      .join("");
    $("joinExisting").hidden = !list.length;
    $("joinPlayerGrid").querySelectorAll("[data-pick-pj]").forEach((btn) => {
      btn.onclick = () => once(async () => {
        await app.claim(btn.dataset.pickPj);
        hide("playerJoinModal");
        app.toast(`Vous incarnez désormais ${app.selected()?.name || "ce héros"} !`);
      });
    });
  }

  async function renderOffers() {
    const campaign = app.state.campaignId;
    const { heroes } = await app.api(`/api/campaigns/${campaign}/heroes`);
    if (app.state.campaignId !== campaign) return;
    $("readyGrid").innerHTML = heroes
      .map((h) => `<button type="button" class="hero-choice" data-ready="${app.esc(h.name)}"><i aria-hidden="true">${h.icon}</i>
        <span><strong>${app.esc(h.name)}</strong><small>${app.esc(h.race)} · ${app.esc(h.archetype)}${h.scenario ? " · de ce scénario" : ""}</small><small>${app.esc(h.pitch)}</small></span></button>`)
      .join("");
    $("readyGrid").querySelectorAll("[data-ready]").forEach((btn) => (btn.onclick = () => takeReady(btn.dataset.ready)));
  }

  const takeReady = (name = "") => once(async () => arrive(await post("/players/ready", { name })));

  function arrive(res) {
    app.state.snapshot = res.state;
    hide("playerJoinModal");
    hide("heroModal");
    app.joined(res.player.id);
    app.toast(`🛡️ ${res.player.name} rejoint l'aventure !`);
  }

  function openJoin() {
    renderJoin();
    renderOffers().catch((err) => app.toast(err.message));
    show("playerJoinModal");
  }

  // ---------- Création guidée ----------
  function openCreate() {
    rules = books[world()];
    if (!rules) return app.toast("Les règles se chargent encore. Réessayez dans un instant.");
    draft = { step: 1, species_id: "", class_id: "", kit: "", name: "", gender: "", look: "", backstory: "",
              avatar_color: COLORS[everyone().length % COLORS.length] };
    hide("playerJoinModal");
    show("heroModal");
    render();
    post("/players/prepare").catch(() => {}); // le peintre s'installe pendant que la fiche se remplit
  }

  // Tout ce que le joueur ne touche pas garde la valeur conseillée pour sa classe.
  function advise(kitId) {
    const c = cls();
    draft.kit = kitId || c.kits[0].id;
    draft.base = { ...kit().stats };
    const by = Object.entries(kit().bonus).sort((a, b) => b[1] - a[1]);
    [draft.two, draft.one] = by.map(([k]) => k);
    draft.cantrips = c.small.slice(0, c.small_count).map((p) => p.id);
    draft.spells = c.spells.slice(0, c.spell_count).map((p) => p.id);
    draft.skills = c.advice.slice(0, skillMax());
  }

  const skillMax = () => cls().pick + rules.free_skills + (species().skills || 0);
  const spent = () => STATS.reduce((sum, k) => sum + Number(rules.cost[draft.base[k]] || 0), 0);
  const total = (k) => draft.base[k] + (k === draft.two ? 2 : 0) + (k === draft.one ? 1 : 0);

  const choice = (kind, x, on) => `<button type="button" class="hero-choice ${on ? "active" : ""}" data-${kind}="${x.id}" aria-pressed="${on}">
    <i aria-hidden="true">${x.icon}</i><span><strong>${app.esc(x.name)}</strong><small>${app.esc(x.pitch)}</small></span></button>`;
  const chips = (kind, list, picked) => `<div class="preset-chips">${list
    .map((p) => `<button type="button" class="chip ${picked.includes(p.id) ? "active" : ""}" data-toggle="${kind}" data-id="${app.esc(p.id)}" aria-pressed="${picked.includes(p.id)}">${app.esc(p.name)}</button>`)
    .join("")}</div>`;
  const told = (list, picked) => list.filter((p) => picked.includes(p.id))
    .map((p) => `<li><strong>${app.esc(p.name)}</strong> : ${app.esc(p.text)}</li>`).join("");

  function render() {
    const box = $("heroSteps");
    const titles = ["", words().species, words().class, "Votre héros"];
    $("heroTitle").textContent = `${draft.step}/3 · ${titles[draft.step]}`;
    $("heroBack").textContent = draft.step === 1 ? "Annuler" : "Retour";
    $("heroGo").hidden = draft.step !== 3;
    if (draft.step === 1) box.innerHTML = `<div class="hero-grid">${rules.species.map((s) => choice("species", s, s.id === draft.species_id)).join("")}</div>`;
    if (draft.step === 2) box.innerHTML = `<div class="hero-grid">${rules.classes.map((c) => choice("class", c, c.id === draft.class_id)).join("")}</div>`;
    if (draft.step === 3) box.innerHTML = last();
    bind(box);
  }

  function last() {
    const c = cls();
    const left = rules.points - spent();
    const stat = (k) => `<div class="hero-stat"><span>${app.esc(rules.stats[k])}</span>
      <button type="button" class="btn btn-sm btn-outline" data-stat="${k}" data-by="-1" aria-label="Baisser ${app.esc(rules.stats[k])}">−</button>
      <strong>${total(k)} <small>(${sign(Math.floor((total(k) - 10) / 2))})</small></strong>
      <button type="button" class="btn btn-sm btn-outline" data-stat="${k}" data-by="1" aria-label="Monter ${app.esc(rules.stats[k])}">+</button></div>`;
    const bonus = (key, label) => `<label>${label}<select data-bonus="${key}">${STATS
      .map((k) => `<option value="${k}" ${draft[key] === k ? "selected" : ""}>${app.esc(rules.stats[k])}</option>`).join("")}</select></label>`;
    const magic = c.small_count || c.spell_count;
    return `
      <p class="hero-sum">${species().icon} ${app.esc(species().name)} · ${c.icon} ${app.esc(c.name)}</p>
      <label>Son nom<input type="text" data-text="name" maxlength="60" autocomplete="off" value="${app.esc(draft.name)}" placeholder="${words().name_hint}" /></label>
      <label>À quoi il ressemble (facultatif)<textarea data-text="look" rows="3" maxlength="500" placeholder="${words().look_hint}">${app.esc(draft.look)}</textarea>
        <small class="muted">Son portrait est peint d'après ces mots. Séparez les détails par des virgules : corps, visage, tenue, objet en main, humeur.</small></label>
      ${c.kits.length > 1 ? `<div><div class="section-mini-title">Son équipement</div><div class="preset-chips">${c.kits
        .map((k) => `<button type="button" class="chip ${k.id === draft.kit ? "active" : ""}" data-kit="${k.id}" aria-pressed="${k.id === draft.kit}">${app.esc(k.name)}</button>`).join("")}</div></div>` : ""}
      <div class="muted">🎒 ${kit().items.map(app.esc).join(", ")}</div>
      ${c.powers.length || magic ? `<div><div class="section-mini-title">Ce qu'il sait faire</div><ul class="hero-powers">
        ${told(c.powers, c.powers.map((p) => p.id))}${told(c.small, draft.cantrips)}${told(c.spells, draft.spells)}</ul></div>` : ""}
      <div class="preset-chips">${[["homme", "Homme"], ["femme", "Femme"], ["", "Sans préciser"]]
        .map(([v, t]) => `<button type="button" class="chip ${draft.gender === v ? "active" : ""}" data-gender="${v}" aria-pressed="${draft.gender === v}">${t}</button>`).join("")}</div>
      <details ${draft.open ? "open" : ""} id="heroMore"><summary>Régler les détails (déjà remplis pour vous)</summary>
        <div class="section-mini-title">Caractéristiques</div>
        <div class="muted ${left < 0 ? "over-budget" : ""}" role="status">${left < 0 ? `${-left} point(s) de trop` : `${left} point(s) à répartir`}. Monter coûte plus cher au-delà de 13.</div>
        <div class="hero-stats">${STATS.map(stat).join("")}</div>
        <div class="form-row-2">${bonus("two", "Bonus de +2")}${bonus("one", "Bonus de +1")}</div>
        <div class="section-mini-title">Compétences (${draft.skills.length}/${skillMax()}, dont ${c.pick} parmi celles marquées ★)</div>
        ${chips("skills", rules.skills.map((s) => ({ id: s, name: (c.skills.includes(s) ? "★ " : "") + s })), draft.skills)}
        ${c.small_count ? `<div class="section-mini-title">${words().small} (${draft.cantrips.length}/${c.small_count})</div>${chips("cantrips", c.small, draft.cantrips)}` : ""}
        ${c.spell_count ? `<div class="section-mini-title">${words().spells} (${draft.spells.length}/${c.spell_count})</div>${chips("spells", c.spells, draft.spells)}` : ""}
        <label>Son histoire<textarea data-text="backstory" rows="2" maxlength="2000">${app.esc(draft.backstory)}</textarea></label>
        <label>Sa couleur<input type="color" data-text="avatar_color" value="${draft.avatar_color}" /></label>
      </details>`;
  }

  const limits = () => ({ skills: skillMax(), cantrips: cls().small_count, spells: cls().spell_count });

  function bind(box) {
    const on = (name, work) => box.querySelectorAll(`[data-${name}]`).forEach((el) => (el.onclick = () => { work(el.dataset); render(); }));
    on("species", (d) => { draft.species_id = d.species; draft.step = 2; if (draft.class_id) advise(); scrollTop(); });
    on("class", (d) => { draft.class_id = d.class; advise(); draft.step = 3; scrollTop(); });
    on("kit", (d) => advise(d.kit));
    on("gender", (d) => { draft.gender = d.gender; });
    on("stat", (d) => {
      const next = draft.base[d.stat] + Number(d.by);
      if (next >= 8 && next <= 15) draft.base[d.stat] = next;
    });
    on("toggle", (d) => {
      const list = draft[d.toggle];
      if (list.includes(d.id)) draft[d.toggle] = list.filter((x) => x !== d.id);
      else if (list.length < limits()[d.toggle]) list.push(d.id);
      else app.toast(`${limits()[d.toggle]} au plus : retirez-en un d'abord.`);
    });
    box.querySelectorAll("[data-bonus]").forEach((el) => {
      el.onchange = () => {
        const other = el.dataset.bonus === "two" ? "one" : "two";
        if (draft[other] === el.value) draft[other] = draft[el.dataset.bonus]; // les deux bonus échangent leur place
        draft[el.dataset.bonus] = el.value;
        render();
      };
    });
    box.querySelectorAll("[data-text]").forEach((el) => (el.oninput = () => (draft[el.dataset.text] = el.value)));
    if ($("heroMore")) $("heroMore").ontoggle = (ev) => (draft.open = ev.target.open);
  }

  const scrollTop = () => ($("heroModal").querySelector(".modal-card").scrollTop = 0);

  const create = () => once(async () => {
    if (!draft.name.trim()) {
      $("heroSteps").querySelector('[data-text="name"]').focus();
      return app.toast("Donnez-lui un nom.");
    }
    const { class_id, species_id, name, gender, look, backstory, avatar_color, base, cantrips, spells, skills } = draft;
    arrive(await post("/players", { class_id, species_id, kit: draft.kit, name, gender, look, backstory, avatar_color, base,
                                    bonus: { [draft.two]: 2, [draft.one]: 1 }, cantrips, spells, proficient_skills: skills }));
  });

  // ---------- Avant de commencer ----------
  function renderStart() {
    const snap = app.state.snapshot;
    const bar = $("startBar");
    bar.hidden = Boolean(snap.started);
    if (bar.hidden) return;
    const ready = snap.players.filter((p) => p.claimed);
    const me = app.playerMode ? app.selected() : null;
    bar.innerHTML = `<div>${ready.length ? `Autour de la table : <strong>${ready.map((p) => app.esc(p.name)).join(", ")}</strong>` : "Chaque joueur choisit son héros sur son téléphone."}</div>
      <div class="start-actions">${me ? "" : `<button type="button" class="btn ${app.playerMode ? "btn-gold" : "btn-outline"}" id="startPick">${app.playerMode ? "Choisir mon héros" : "Jouer un héros sur ce PC"}</button>`}
      ${ready.length && (me || !app.playerMode) ? '<button type="button" class="btn btn-gold" id="startGo">Tout le monde est là : commencer</button>' : ""}</div>`;
    if ($("startPick")) $("startPick").onclick = openJoin;
    if ($("startGo")) $("startGo").onclick = () => once(() => post("/start"));
  }

  // ---------- PC : héros que personne ne joue ----------
  function renderIdle() {
    const box = $("idleHeroes");
    const list = app.playerMode ? [] : app.state.snapshot.idle_players || [];
    const open = box.querySelector("details")?.open;
    box.innerHTML = list.length
      ? `<details><summary>Sans joueur, hors de l'histoire (${list.length})</summary>${list.map((p) => `<div class="idle-hero"><span>${app.esc(p.name)} <small class="muted">${app.esc(p.archetype)}</small></span>
          <button type="button" class="btn btn-sm btn-outline" data-play="${p.id}">Jouer ici</button>
          <button type="button" class="btn btn-sm btn-outline" data-remove="${p.id}">Retirer</button></div>`).join("")}</details>`
      : "";
    if (open && list.length) box.querySelector("details").open = true;
    box.querySelectorAll("[data-play]").forEach((btn) => (btn.onclick = () => once(() => app.claim(btn.dataset.play))));
    box.querySelectorAll("[data-remove]").forEach((btn) => (btn.onclick = () => remove(btn.dataset.remove)));
  }

  function remove(id) {
    const hero = everyone().find((p) => p.id === id);
    if (!hero || !confirm(`Retirer ${hero.name} de cette partie ? Sa fiche sera effacée.`)) return;
    once(() => app.api(`/api/campaigns/${app.state.campaignId}/players/${id}`, { method: "DELETE" }));
  }

  // ---------- Magie ----------
  const dots = (s) => `Niveau ${s.level} ${"●".repeat(s.left)}${"○".repeat(s.max - s.left)}`;

  function sheet(p, mine) {
    const m = p.magic;
    if (!m || (!m.powers.length && !m.traits.length)) return "";
    const fighting = Boolean(app.state.snapshot.combat?.active);
    const row = (x) => `<div class="power ${x.ready ? "" : "spent"}"><div><strong>${app.esc(x.name)}</strong> <small>${app.esc(x.cost)}</small>
      <div class="pj-sub">${app.esc(x.text)}</div></div>
      ${mine && !fighting && x.ready && !x.auto && ["friend", "self"].includes(x.who) ? `<button type="button" class="btn btn-sm btn-outline" data-sheet-cast="${x.id}">Utiliser</button>` : ""}</div>`;
    return `<div class="section-mini-title">${m.caster ? words().magic : "Capacités"}</div>
      ${m.slots.length ? `<div class="slots" title="${words().slots}">${m.slots.map(dots).join(" · ")}</div>` : ""}
      ${m.focus ? `<div class="muted">Concentré sur ${app.esc(m.focus)}</div>` : ""}
      ${m.powers.map(row).join("")}
      ${m.traits.length ? `<ul class="hero-powers">${m.traits.map((t) => `<li>${app.esc(t)}</li>`).join("")}</ul>` : ""}`;
  }

  function cast(power, target) {
    const other = target && target.id !== app.state.selectedPlayerId;
    app.send(`J'utilise ${power.name}${other ? ` sur ${target.name}` : ""}.`, "cast", target?.id || null, power.id);
  }

  async function castFromSheet(id) {
    const hero = app.selected();
    const power = hero?.magic.powers.find((x) => x.id === id);
    if (!power) return;
    const party = app.state.snapshot.players;
    if (power.who !== "friend" || party.length < 2) return cast(power, power.who === "friend" ? hero : null);
    const target = await app.askWho(`${power.name} : sur qui ?`, party);
    if (target) cast(power, target);
  }

  function combatButtons(locked) {
    const powers = (app.selected()?.magic?.powers || []).filter((x) => !x.auto && x.who !== "scene");
    if (!powers.length) return "";
    const slots = app.selected().magic.slots;
    return `<div class="section-mini-title" style="margin-top:10px;">${words().magic} ${slots.length ? `<small class="slots">${slots.map(dots).join(" · ")}</small>` : ""}</div>
      <div class="combat-actions-box">${powers
        .map((x) => `<button type="button" class="btn btn-outline btn-sm" data-cast="${x.id}" title="${app.esc(x.text)}" ${locked || !x.ready ? "disabled" : ""}>${x.who === "foe" ? "🎯" : "✨"} ${app.esc(x.name)}${x.bonus ? " (en plus)" : ""}</button>`)
        .join("")}</div>`;
  }

  function bindCombat(box, foe, ally) {
    box.querySelectorAll("[data-cast]").forEach((btn) => {
      btn.onclick = () => {
        const power = app.selected()?.magic.powers.find((x) => x.id === btn.dataset.cast);
        if (power) cast(power, power.who === "foe" ? foe() : power.who === "friend" ? ally() : null);
      };
    });
  }

  function init(given) {
    app = given;
    $("readyAnyBtn").onclick = () => takeReady();
    $("joinCreateNewBtn").onclick = openCreate;
    $("heroGo").onclick = create;
    $("heroBack").onclick = () => {
      if (draft.step === 1) return hide("heroModal");
      draft.step -= 1;
      render();
    };
  }

  return { init, words, setRules: (fantasy, cyber, rats) => (books = { fantasy, cyber, rats }), openJoin, openCreate, renderJoin, renderStart, renderIdle, remove, portrait,
           sheet, castFromSheet, combatButtons, bindCombat };
})();
