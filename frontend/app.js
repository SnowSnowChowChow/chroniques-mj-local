/* Chroniques — Client Temps Réel Multi-Appareils (Table PC + Téléphones Wi-Fi) */
(() => {
  const params = new URLSearchParams(window.location.search);
  const IS_PLAYER_MODE = params.get("mode") === "player" || window.innerWidth <= 980;
  const INITIAL_CAMPAIGN_PARAM = params.get("campaign") || "";

  const state = {
    system: null,
    campaigns: [],
    campaignId: "",
    snapshot: null,
    selectedPlayerId: localStorage.getItem("chroniques_player_id") || "",
    ws: null,
    localAudioEnabled: true,
    audioQueue: [],
    audioPlaying: false,
    currentAudioEl: null,
    pcmAudioCtx: null,
    pcmNextTime: 0,
    pcmActiveSources: new Set(),
    streamCards: {},
    isRecording: false,
    mediaRecorder: null,
    recordedChunks: [],
    activeStream: null,
    handsFree: false,
    vadRaf: null,
    vadCtx: null,
    vadSpeaking: false,
    vadSilenceSince: 0,
  };

  const UNIVERSE_PRESETS = {
    fantasy: {
      title: "La Couronne d'Obsidienne",
      genre: "Dark Fantasy Médiévale",
      tone: "Sombre, épique et plein d'intrigues politiques",
      pitch: "Le vieux roi est mort sans héritier légitime et une éclipse sanglante réveille les anciennes cryptes sous la cité de Val-Noir. Les joueurs se rencontrent dans une taverne assiégée par la garde.",
    },
    cyberpunk: {
      title: "Néo-Lutèce 2099",
      genre: "Cyberpunk / Noir Futuriste",
      tone: "Tendu, cinématique, néons et complots corporatistes",
      pitch: "Sous la pluie acide de Néo-Lutèce, une IA fugitive cachée dans un implant neural offre une fortune aux mercenaires capables de l'exfiltrer avant les tueurs de la mégacorporation Helios.",
    },
    scifi: {
      title: "Échos de la Nébuleuse d'Onyx",
      genre: "Space Opera / Exploration",
      tone: "Aventureux, mystérieux et dangereux",
      pitch: "L'équipage d'un cargo indépendant capte un signal de détresse provenant d'une station scientifique disparue depuis trente ans près d'un trou noir instable.",
    },
    lovecraft: {
      title: "Les Brumes d'Innsport 1925",
      genre: "Horreur Lovecraftienne & Enquête",
      tone: "Oppressant, mystérieux et psychologique",
      pitch: "En 1925, dans un port breton isolé par la tempête, un archéologue a disparu après avoir remonté une idole de basalte des fonds marins. Les habitants semblent tous cacher un pacte ancien.",
    },
    pirates: {
      title: "L'Archipel des Voiles Mortes",
      genre: "Pirates & Magie des Mers",
      tone: "Flamboyant, épique et surnaturel",
      pitch: "Une carte vivante tatouée sur le dos d'un prisonnier mène au trésor du capitaine fantôme Salazar, convoité par la Marine Royale et les corsaires de Port-Écume.",
    },
  };

  const $ = (id) => document.getElementById(id);

  function toast(msg) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        detail = j.detail || detail;
      } catch {}
      throw new Error(detail);
    }
    return res.json();
  }

  // ===================== AUDIO MULTI-VOIX EN FILE =====================

  function shouldPlayAudioHere() {
    if (!state.localAudioEnabled) return false;
    const mode = state.system?.settings?.audio_broadcast_mode || "host_only";
    if (mode === "all_clients") return true;
    // En mode host_only, le PC Table (non ?mode=player) joue le son par défaut
    return !IS_PLAYER_MODE;
  }

  function enqueueVoice(item) {
    if (!shouldPlayAudioHere()) return;
    state.audioQueue.push(item);
    if (!state.audioPlaying) playNextVoice();
  }

  function setSpeakingIndicator(speakerName) {
    const box = $("nowSpeaking");
    if (speakerName) {
      $("nowSpeakingName").textContent = speakerName;
      box.classList.remove("hidden");
    } else {
      box.classList.add("hidden");
    }
  }

  function playNextVoice() {
    if (!state.audioQueue.length) {
      state.audioPlaying = false;
      state.currentAudioEl = null;
      setSpeakingIndicator("");
      return;
    }
    state.audioPlaying = true;
    const item = state.audioQueue.shift();
    setSpeakingIndicator(item.speaker_name || "MJ");

    if (item.audio_url) {
      const audio = new Audio(item.audio_url);
      state.currentAudioEl = audio;
      audio.onended = () => playNextVoice();
      audio.onerror = () => playNextVoice();
      audio.play().catch(() => {
        // Autoplay bloqué avant première interaction utilisateur
        toast("🔊 Cliquez n'importe où puis sur 🔊 pour activer l'audio automatique.");
        playNextVoice();
      });
    } else if ("speechSynthesis" in window && item.text) {
      // Fallback Web Speech API si mode navigateur actif
      const utt = new SpeechSynthesisUtterance(item.text);
      utt.lang = "fr-FR";
      utt.pitch = item.speaker_id === "narrator" ? 0.9 : 1.05;
      utt.onend = () => playNextVoice();
      utt.onerror = () => playNextVoice();
      window.speechSynthesis.speak(utt);
    } else {
      playNextVoice();
    }
  }

  function getPcmAudioCtx() {
    if (!state.pcmAudioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) state.pcmAudioCtx = new AC();
    }
    if (state.pcmAudioCtx && state.pcmAudioCtx.state === "suspended") {
      state.pcmAudioCtx.resume().catch(() => {});
    }
    return state.pcmAudioCtx;
  }

  function decodeBase64Pcm16(b64) {
    const bin = atob(b64);
    const len = bin.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    const int16 = new Int16Array(bytes.buffer);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768.0;
    return float32;
  }

  function connectFxChain(ctx, src, fx) {
    const key = fx || "none";
    if (key === "narrator") {
      const eq = ctx.createBiquadFilter();
      eq.type = "lowshelf";
      eq.frequency.value = 130;
      eq.gain.value = 2.5;
      src.connect(eq);
      eq.connect(ctx.destination);
      return 1.0;
    }
    if (key === "deep") {
      src.playbackRate.value = 0.9;
      const eq = ctx.createBiquadFilter();
      eq.type = "lowshelf";
      eq.frequency.value = 110;
      eq.gain.value = 3.5;
      src.connect(eq);
      eq.connect(ctx.destination);
      return 0.9;
    }
    if (key === "monster") {
      src.playbackRate.value = 0.8;
      const eq = ctx.createBiquadFilter();
      eq.type = "lowshelf";
      eq.frequency.value = 95;
      eq.gain.value = 5.0;
      src.connect(eq);
      eq.connect(ctx.destination);
      return 0.8;
    }
    if (key === "goblin") {
      src.playbackRate.value = 1.16;
      src.connect(ctx.destination);
      return 1.16;
    }
    if (key === "radio") {
      const hp = ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = 450;
      const lp = ctx.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 3200;
      src.connect(hp);
      hp.connect(lp);
      lp.connect(ctx.destination);
      return 1.0;
    }
    if (key === "ethereal") {
      const hp = ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = 220;
      const delay = ctx.createDelay(0.3);
      delay.delayTime.value = 0.075;
      const wet = ctx.createGain();
      wet.gain.value = 0.28;
      src.connect(hp);
      hp.connect(ctx.destination);
      hp.connect(delay);
      delay.connect(wet);
      wet.connect(ctx.destination);
      return 1.0;
    }
    src.connect(ctx.destination);
    return 1.0;
  }

  function enqueuePcmChunk(evt) {
    if (!shouldPlayAudioHere() || !evt.pcm_b64) return;
    const ctx = getPcmAudioCtx();
    if (!ctx) return;

    try {
      const samples = decodeBase64Pcm16(evt.pcm_b64);
      if (!samples.length) return;
      const sr = evt.sr || 24000;
      const buf = ctx.createBuffer(1, samples.length, sr);
      buf.copyToChannel(samples, 0);

      const src = ctx.createBufferSource();
      src.buffer = buf;
      const rate = connectFxChain(ctx, src, evt.fx);
      const effDur = buf.duration / rate;

      const now = ctx.currentTime;
      const startAt = Math.max(now + 0.025, state.pcmNextTime || 0);
      state.pcmNextTime = startAt + effDur;
      state.pcmActiveSources.add(src);
      setSpeakingIndicator(evt.speaker_name || "MJ");

      src.onended = () => {
        state.pcmActiveSources.delete(src);
        if (state.pcmActiveSources.size === 0 && !state.audioPlaying) {
          setSpeakingIndicator("");
        }
      };
      src.start(startAt);
    } catch (err) {
      console.warn("Erreur lecture PCM stream:", err);
    }
  }

  function skipCurrentVoice() {
    if (state.currentAudioEl) {
      state.currentAudioEl.pause();
      state.currentAudioEl = null;
    }
    for (const src of Array.from(state.pcmActiveSources)) {
      try { src.stop(); } catch {}
    }
    state.pcmActiveSources.clear();
    state.pcmNextTime = 0;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    playNextVoice();
  }

  // ===================== WEBSOCKET TEMPS RÉEL =====================

  function connectWebSocket(campaignId) {
    if (state.ws) {
      try { state.ws.close(); } catch {}
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const role = IS_PLAYER_MODE ? "mobile" : "host";
    const p = getSelectedPlayer();
    const q = new URLSearchParams({
      role,
      player_id: p?.id || "",
      player_name: p?.name || (IS_PLAYER_MODE ? "Téléphone" : "Table PC"),
    });
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/${campaignId}?${q}`);
    state.ws = ws;

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        handleWsEvent(msg);
      } catch {}
    };
    ws.onclose = () => {
      setTimeout(() => {
        if (state.campaignId === campaignId) connectWebSocket(campaignId);
      }, 2500);
    };
  }

  function sendWsIdentity() {
    if (!state.ws || state.ws.readyState !== 1) return;
    const p = getSelectedPlayer();
    state.ws.send(JSON.stringify({
      type: "identify",
      role: IS_PLAYER_MODE ? "mobile" : "host",
      player_id: p?.id || "",
      player_name: p?.name || (IS_PLAYER_MODE ? "Joueur" : "Table PC"),
    }));
  }

  function handleWsEvent(evt) {
    switch (evt.type) {
      case "state_update":
        if (evt.state) {
          state.snapshot = evt.state;
          renderAll();
        }
        break;
      case "message":
        if (evt.message && state.snapshot) {
          const exists = state.snapshot.messages.some((m) => m.id === evt.message.id);
          if (!exists) {
            state.snapshot.messages.push(evt.message);
            appendMessageToFeed(evt.message);
            scrollFeedToBottom();
          }
        }
        break;
      case "message_stream_start":
        if (evt.message && state.snapshot) {
          const exists = state.snapshot.messages.some((m) => m.id === evt.message.id);
          if (!exists) {
            state.snapshot.messages.push(evt.message);
            const card = appendMessageToFeed(evt.message);
            state.streamCards[evt.message.id] = card;
            scrollFeedToBottom();
          }
        }
        break;
      case "message_stream_delta":
        if (evt.message_id && evt.delta) {
          const card = state.streamCards[evt.message_id];
          if (card) {
            const txtEl = card.querySelector(".msg-text");
            if (txtEl) txtEl.textContent += evt.delta;
          }
          if (state.snapshot) {
            const target = state.snapshot.messages.find((m) => m.id === evt.message_id);
            if (target) target.text = (target.text || "") + evt.delta;
          }
          scrollFeedToBottom();
        }
        break;
      case "message_stream_end":
        if (evt.message) {
          const card = state.streamCards[evt.message.id];
          if (card) {
            const txtEl = card.querySelector(".msg-text");
            if (txtEl) txtEl.textContent = evt.message.text || "";
            delete state.streamCards[evt.message.id];
          }
          if (state.snapshot) {
            const idx = state.snapshot.messages.findIndex((m) => m.id === evt.message.id);
            if (idx >= 0) {
              state.snapshot.messages[idx] = { ...state.snapshot.messages[idx], ...evt.message };
            } else {
              state.snapshot.messages.push(evt.message);
              appendMessageToFeed(evt.message);
            }
          }
          scrollFeedToBottom();
        }
        break;
      case "mechanics":
        appendMechanicsBanner(evt.rolls || [], evt.facts || []);
        scrollFeedToBottom();
        break;
      case "voice_pcm_chunk":
        enqueuePcmChunk(evt);
        break;
      case "voice_ready":
        if (state.snapshot) {
          const target = state.snapshot.messages.find((m) => m.id === evt.message_id);
          if (target && evt.audio_url) {
            if (!Array.isArray(target.audio_urls)) target.audio_urls = [];
            if (!target.audio_urls.includes(evt.audio_url)) target.audio_urls.push(evt.audio_url);
            if (!target.audio_url) target.audio_url = evt.audio_url;
          }
        }
        if (!evt.already_streamed) {
          enqueueVoice(evt);
        }
        break;
      case "gm_status":
        setGmStatus(evt.status, evt.detail);
        break;
      case "player_speaking":
        if (evt.active) {
          setGmStatus("busy", `🎙️ ${evt.player_name} est en train de parler...`);
        }
        break;
      case "presence":
        renderPresence(evt.clients || []);
        break;
      case "turn_complete":
        if (evt.state) {
          state.snapshot = evt.state;
          renderAll(false);
        }
        renderSuggestions(evt.suggested_actions || []);
        if (evt.timings && evt.timings.t_first_audio != null) {
          setGmStatus("idle", `Prêt (1re voix en ${evt.timings.t_first_audio}s)`);
        }
        refreshSystemInfo();
        break;
    }
  }

  function setGmStatus(status, detail) {
    const dot = $("gmStatusDot");
    dot.className = "dot " + (status === "idle" ? "idle" : "busy");
    $("gmStatusText").textContent = detail || "Prêt";
  }

  // ===================== RENDU UI =====================

  function getSelectedPlayer() {
    const players = state.snapshot?.players || [];
    if (!players.length) return null;
    return players.find((p) => p.id === state.selectedPlayerId) || players[0];
  }

  function selectPlayer(pid) {
    state.selectedPlayerId = pid;
    localStorage.setItem("chroniques_player_id", pid);
    renderPartyAndSheet();
    sendWsIdentity();
  }

  function renderAll(rerenderFeed = true) {
    if (!state.snapshot) return;
    const camp = state.snapshot.campaign;
    const loc = state.snapshot.current_location;

    $("clockDay").textContent = `Jour ${camp.day}`;
    $("clockTime").textContent = camp.time_of_day;
    $("clockWeather").textContent = camp.weather;

    if (loc) {
      $("locName").textContent = loc.name;
      $("locAtmo").textContent = loc.atmosphere || loc.description;
      $("locDanger").textContent = `Danger ${loc.danger_level}/5`;

      const locMap = Object.fromEntries(state.snapshot.locations.map((l) => [l.id, l]));
      const exits = (loc.connections || []).map((id) => locMap[id]).filter(Boolean);
      $("sceneExits").innerHTML = exits
        .map((ex) => `<button class="exit-btn" data-move="${ex.id}">🧭 Aller : ${escapeHtml(ex.name)}</button>`)
        .join("");
      $("sceneExits").querySelectorAll("[data-move]").forEach((btn) => {
        btn.onclick = () => moveLocation(btn.dataset.move);
      });
    }

    renderPartyAndSheet();
    renderCombatPanel();
    renderNpcAndVoicesPanel();
    renderWorldPanel();
    if (rerenderFeed) renderStoryFeed();
  }

  function renderPartyAndSheet() {
    const players = state.snapshot?.players || [];
    const active = getSelectedPlayer();
    if (active) state.selectedPlayerId = active.id;

    // Sélecteur dans le dock d'action
    $("actingPlayerSelect").innerHTML = players
      .map((p) => `<option value="${p.id}" ${p.id === state.selectedPlayerId ? "selected" : ""}>${escapeHtml(p.name)} (${escapeHtml(p.archetype)})</option>`)
      .join("");

    // Liste cartes PJ
    $("partyList").innerHTML = players
      .map((p) => {
        const pct = Math.max(0, Math.min(100, Math.round((p.hp / Math.max(1, p.hp_max)) * 100)));
        const hpClass = pct <= 30 ? "low" : pct <= 60 ? "mid" : "";
        return `
          <div class="pj-card ${p.id === state.selectedPlayerId ? "selected" : ""}" data-pid="${p.id}">
            <div class="pj-card-top">
              <div class="pj-name-wrap">
                <div class="avatar-dot" style="background:${escapeHtml(p.avatar_color || "#d4a853")}">${escapeHtml(p.name.slice(0, 2).toUpperCase())}</div>
                <div>
                  <div class="pj-title">${escapeHtml(p.name)}</div>
                  <div class="pj-sub">${escapeHtml(p.race)} · ${escapeHtml(p.archetype)} Niv.${p.level}</div>
                </div>
              </div>
              <div class="pj-sub">CA ${p.ac}</div>
            </div>
            <div class="hp-bar-wrap"><div class="hp-bar-fill ${hpClass}" style="width:${pct}%"></div></div>
            <div class="pj-meta-row">
              <span>❤️ ${p.hp}/${p.hp_max} PV</span>
              <span>🪙 ${p.gold} or · ✨ ${p.xp} XP</span>
            </div>
          </div>
        `;
      })
      .join("");

    $("partyList").querySelectorAll(".pj-card").forEach((el) => {
      el.onclick = () => selectPlayer(el.dataset.pid);
    });

    // Fiche détaillée du PJ sélectionné
    if (!active) {
      $("activeSheetBox").innerHTML = `<div class="empty-hint">Aucun personnage. Cliquez sur + PJ !</div>`;
      return;
    }

    const statsHtml = ["FOR", "DEX", "CON", "INT", "SAG", "CHA"]
      .map((k) => {
        const val = Number(active.stats?.[k] ?? 10);
        const mod = Math.floor((val - 10) / 2);
        const modStr = mod >= 0 ? `+${mod}` : `${mod}`;
        return `
          <div class="stat-tile" data-roll-stat="${k}" data-mod="${mod}" title="Cliquer pour lancer 1d20${modStr}">
            <div class="st-k">${k}</div>
            <div class="st-m">${modStr}</div>
            <div class="st-v">${val}</div>
          </div>
        `;
      })
      .join("");

    const invHtml = (active.inventory || [])
      .map((item) => {
        const tag = item.damage ? `⚔️ ${item.damage}` : item.heal ? `🧪 ${item.heal}` : "";
        const useBtn =
          item.kind === "consumable"
            ? `<button class="btn btn-sm btn-outline" data-use-item="${escapeHtml(item.name)}">Utiliser</button>`
            : "";
        return `
          <div class="inv-item">
            <div>
              <strong>${escapeHtml(item.name)}</strong> ${item.quantity > 1 ? `×${item.quantity}` : ""}
              <div class="pj-sub">${escapeHtml(tag || item.description || "")}</div>
            </div>
            ${useBtn}
          </div>
        `;
      })
      .join("");

    const condsHtml = (active.conditions || []).length
      ? `<div style="margin-bottom:8px;">${active.conditions.map((c) => `<span class="pill err">${escapeHtml(c)}</span>`).join(" ")}</div>`
      : "";

    $("activeSheetBox").innerHTML = `
      <div class="section-mini-title">Fiche de ${escapeHtml(active.name)} (cliquez une stat = dé D20)</div>
      ${condsHtml}
      <div class="stats-grid">${statsHtml}</div>
      <div class="section-mini-title">Compétences maîtrisées</div>
      <div class="muted" style="margin-bottom:10px;">${(active.proficient_skills || []).map(escapeHtml).join(", ") || "Aucune"}</div>
      <div class="section-mini-title">Inventaire & Équipement</div>
      ${invHtml || '<div class="muted">Sac vide</div>'}
      <div style="margin-top:10px;display:flex;gap:6px;">
        <button class="btn btn-sm btn-outline" id="quickD20Btn">🎲 Lancer 1d20</button>
        <button class="btn btn-sm btn-outline" id="quickD100Btn">🎲 1d100</button>
      </div>
    `;

    $("activeSheetBox").querySelectorAll("[data-roll-stat]").forEach((tile) => {
      tile.onclick = () => {
        const mod = Number(tile.dataset.mod);
        const expr = `1d20${mod >= 0 ? "+" + mod : mod}`;
        doManualRoll(expr, `Test de ${tile.dataset.rollStat}`);
      };
    });

    $("activeSheetBox").querySelectorAll("[data-use-item]").forEach((btn) => {
      btn.onclick = () => {
        const inCombat = !!state.snapshot?.combat?.active;
        sendTextAction(`J'utilise ${btn.dataset.useItem}`, inCombat ? "combat_item" : "narrative", null, btn.dataset.useItem);
      };
    });

    $("quickD20Btn").onclick = () => doManualRoll("1d20", "Jet de d20 libre");
    $("quickD100Btn").onclick = () => doManualRoll("1d100", "Jet de pourcentage");
  }

  function renderStoryFeed() {
    const feed = $("storyFeed");
    feed.innerHTML = "";
    for (const m of state.snapshot?.messages || []) {
      appendMessageToFeed(m);
    }
    scrollFeedToBottom();
  }

  function appendMessageToFeed(m) {
    const feed = $("storyFeed");
    const cls = m.role === "player" ? "msg-player" : m.role === "npc" ? "msg-npc" : "msg-narrator";
    const icon = m.role === "player" ? "🛡️" : m.role === "npc" ? "🎭" : "📖";
    const card = document.createElement("div");
    card.className = `msg-card ${cls}`;

    const rollsHtml = (m.rolls || []).length ? `<div class="roll-chips">${m.rolls.map(renderRollChip).join("")}</div>` : "";
    const speakBtn =
      m.role !== "player"
        ? `<button class="btn-icon" data-speak-id="${m.id}" title="Écouter / Générer la voix">🔊</button>`
        : "";

    card.innerHTML = `
      <div class="msg-head">
        <div class="msg-speaker">
          <span>${icon} ${escapeHtml(m.speaker_name || m.role)}</span>
          ${m.emotion ? `<span class="msg-emotion">(${escapeHtml(m.emotion)})</span>` : ""}
        </div>
        ${speakBtn}
      </div>
      <div class="msg-text">${escapeHtml(m.text)}</div>
      ${rollsHtml}
    `;

    const sb = card.querySelector("[data-speak-id]");
    if (sb) {
      sb.onclick = async () => {
        const urls = Array.isArray(m.audio_urls) && m.audio_urls.length ? m.audio_urls : m.audio_url ? [m.audio_url] : [];
        if (urls.length) {
          state.localAudioEnabled = true;
          for (const u of urls) {
            enqueueVoice({ speaker_id: m.speaker_id, speaker_name: m.speaker_name, audio_url: u, text: m.text });
          }
        } else {
          sb.disabled = true;
          setGmStatus("voicing", `Génération vocale pour ${m.speaker_name}...`);
          try {
            const res = await api(`/api/campaigns/${state.campaignId}/speak/${m.id}`, { method: "POST" });
            if (res.audio_url) m.audio_url = res.audio_url;
          } catch (err) {
            toast(`Erreur voix : ${err.message}`);
          } finally {
            sb.disabled = false;
            setGmStatus("idle", "Prêt");
          }
        }
      };
    }

    feed.appendChild(card);
    return card;
  }

  function renderRollChip(r) {
    let cls = "";
    if (r.is_critical_success) cls = "crit";
    else if (r.is_critical_failure || r.success === false) cls = "fail";
    else if (r.success === true) cls = "ok";
    const dcTxt = r.dc != null ? ` vs ${r.dc}` : "";
    return `<span class="roll-chip ${cls}">🎲 ${escapeHtml(r.label || r.expression)} : <strong>${r.total}</strong>${dcTxt}</span>`;
  }

  function appendMechanicsBanner(rolls, facts) {
    const feed = $("storyFeed");
    const card = document.createElement("div");
    card.className = "msg-card msg-mechanics";
    const factsHtml = (facts || []).map((f) => `<div>${escapeHtml(f)}</div>`).join("");
    const rollsHtml = (rolls || []).length ? `<div class="roll-chips">${rolls.map(renderRollChip).join("")}</div>` : "";
    card.innerHTML = `
      <div class="section-mini-title" style="margin-bottom:4px;">⚖️ World Engine — Résolution Impartiale</div>
      ${factsHtml}
      ${rollsHtml}
    `;
    feed.appendChild(card);
    return card;
  }

  function renderSuggestions(list) {
    $("suggestionsBar").innerHTML = (list || [])
      .map((s) => `<button class="suggestion-chip">${escapeHtml(s)}</button>`)
      .join("");
    $("suggestionsBar").querySelectorAll(".suggestion-chip").forEach((btn) => {
      btn.onclick = () => sendTextAction(btn.textContent);
    });
  }

  function scrollFeedToBottom() {
    const feed = $("storyFeed");
    feed.scrollTop = feed.scrollHeight;
  }

  function renderCombatPanel() {
    const combat = state.snapshot?.combat || { active: false };
    const tabBtn = $("tabBtnCombat");
    const mobileCombatBtn = $("mobileCombatBtn");

    if (!combat.active) {
      tabBtn.classList.remove("combat-alert");
      mobileCombatBtn.classList.remove("combat-alert");
      $("combatPanelContent").innerHTML = `
        <div class="muted" style="padding:14px 4px;text-align:center;">
          <div style="font-size:28px;margin-bottom:8px;">🕊️</div>
          Aucun combat en cours.<br/><br/>
          Dès qu'une altercation éclate dans l'histoire, le World Engine lance automatiquement l'initiative et gère les tours, PV et dégâts ici.
        </div>
      `;
      return;
    }

    tabBtn.classList.add("combat-alert");
    mobileCombatBtn.classList.add("combat-alert");
    const combatants = combat.combatants || [];
    const tIdx = Number(combat.turn_index || 0);
    const livingEnemies = combatants.filter((c) => c.kind === "enemy" && c.alive && c.hp > 0);

    const rowsHtml = combatants
      .map((c, idx) => {
        const pct = Math.max(0, Math.min(100, Math.round((c.hp / Math.max(1, c.hp_max)) * 100)));
        const hpClass = pct <= 30 ? "low" : pct <= 60 ? "mid" : "";
        const isCurrent = idx === tIdx;
        const icon = c.kind === "player" ? "🛡️" : "👹";
        return `
          <div class="combatant-row ${isCurrent ? "current-turn" : ""} ${!c.alive || c.hp <= 0 ? "dead" : ""}">
            <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;">
              <strong>${isCurrent ? "👉 " : ""}${icon} ${escapeHtml(c.name)}</strong>
              <span>Init ${c.initiative} · CA ${c.ac}</span>
            </div>
            <div class="hp-bar-wrap"><div class="hp-bar-fill ${hpClass}" style="width:${pct}%"></div></div>
            <div class="pj-meta-row">
              <span>❤️ ${c.hp}/${c.hp_max} PV ${c.defending ? "· 🛡️ Défense (+2 CA)" : ""}</span>
              <span>${c.alive && c.hp > 0 ? "Actif" : "Vaincu"}</span>
            </div>
          </div>
        `;
      })
      .join("");

    const enemyOptions = livingEnemies
      .map((e) => `<option value="${e.id}">${escapeHtml(e.name)} (${e.hp}/${e.hp_max} PV)</option>`)
      .join("");

    $("combatPanelContent").innerHTML = `
      <div class="combat-header-box">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>⚔️ COMBAT — Round ${combat.round || 1}</strong>
          <button class="btn btn-sm btn-danger" id="endCombatBtn">Terminer</button>
        </div>
        <div class="muted" style="margin-top:3px;">${escapeHtml(combat.reason || "")}</div>
      </div>

      ${rowsHtml}

      <div class="section-mini-title" style="margin-top:12px;">Actions rapides de combat</div>
      <select id="combatTargetSelect" style="width:100%;margin-bottom:6px;">${enemyOptions}</select>
      <div class="combat-actions-box">
        <button class="btn btn-gold btn-sm" id="btnCombatAttack">⚔️ Attaquer</button>
        <button class="btn btn-outline btn-sm" id="btnCombatDefend">🛡️ Se défendre</button>
        <button class="btn btn-outline btn-sm" id="btnCombatHeal">🧪 Potion soin</button>
        <button class="btn btn-danger btn-sm" id="btnCombatFlee">🏃 Fuir</button>
      </div>
      <div class="muted" style="margin-top:8px;font-size:11.5px;">
        Vous pouvez aussi décrire librement votre coup au micro !
      </div>
    `;

    $("endCombatBtn").onclick = async () => {
      await api(`/api/campaigns/${state.campaignId}/combat/end`, { method: "POST" });
    };
    $("btnCombatAttack").onclick = () => {
      const tid = $("combatTargetSelect")?.value;
      const tname = $("combatTargetSelect")?.selectedOptions?.[0]?.textContent || "l'ennemi";
      sendTextAction(`J'attaque ${tname} !`, "combat_attack", tid);
    };
    $("btnCombatDefend").onclick = () => sendTextAction("J'adopte une posture défensive !", "combat_defend");
    $("btnCombatHeal").onclick = () => sendTextAction("Je bois une potion de soin !", "combat_item", null, "potion");
    $("btnCombatFlee").onclick = () => sendTextAction("Je tente de rompre le combat et de fuir !", "combat_flee");
  }

  function renderNpcAndVoicesPanel() {
    const camp = state.snapshot?.campaign;
    const speakers = state.system?.voice_speakers || [];
    const fxPresets = state.system?.voice_fx_presets || {};
    const narr = camp?.narrator_voice || { speaker: "Ryan", style: "", fx: "narrator" };

    const LEGACY_MAP = {
      Ryan: "narrateur_cinema",
      Uncle_Fu: "aubergiste_bourru",
      Eric: "nain_forgeron",
      Aiden: "jeune_eclaireur",
      Dylan: "voleur_nerveux",
      Serena: "dame_noble",
      Vivian: "sorciere_mystique",
      Ono_Anna: "aventuriere_vive",
      Sohee: "pretresse_douce",
    };
    const resolveSp = (sel) => {
      if (speakers.some((v) => v.id === sel)) return sel;
      if (LEGACY_MAP[sel] && speakers.some((v) => v.id === LEGACY_MAP[sel])) return LEGACY_MAP[sel];
      return speakers[0]?.id || sel;
    };
    const spOpts = (sel) => {
      const active = resolveSp(sel);
      return speakers.map((v) => `<option value="${v.id}" ${v.id === active ? "selected" : ""}>${escapeHtml(v.label)}</option>`).join("");
    };
    const fxOpts = (sel) =>
      Object.entries(fxPresets)
        .map(([k, v]) => `<option value="${k}" ${k === sel ? "selected" : ""}>${escapeHtml(v.label)}</option>`)
        .join("");

    $("narratorVoiceCard").innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>📖 Maître du Jeu (Narrateur)</strong>
        <button class="btn-icon" id="previewNarratorBtn" title="Tester la voix du Narrateur">🔊</button>
      </div>
      <div class="voice-mini-controls">
        <select id="narrSpeakerSel">${spOpts(narr.speaker)}</select>
        <select id="narrFxSel">${fxOpts(narr.fx || "narrator")}</select>
      </div>
    `;
    const saveNarr = async () => {
      await api(`/api/campaigns/${state.campaignId}/narrator-voice`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice_speaker: $("narrSpeakerSel").value,
          voice_style: narr.style || "Voix cinématique de narrateur en français",
          voice_fx: $("narrFxSel").value,
        }),
      });
      toast("Voix du Narrateur mise à jour !");
    };
    $("narrSpeakerSel").onchange = saveNarr;
    $("narrFxSel").onchange = saveNarr;
    $("previewNarratorBtn").onclick = () =>
      previewVoice($("narrSpeakerSel").value, narr.style, $("narrFxSel").value, "L'obscurité s'étend sur les terres anciennes, et votre destin bascule.");

    const presentIds = new Set((state.snapshot?.present_npcs || []).map((n) => n.id));
    const npcs = [...(state.snapshot?.npcs || [])].sort((a, b) => Number(presentIds.has(b.id)) - Number(presentIds.has(a.id)));

    $("npcListContent").innerHTML = npcs
      .map((n) => {
        const inScene = presentIds.has(n.id);
        const relPct = Math.round(((Number(n.relation) + 100) / 200) * 100);
        return `
          <div class="npc-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <div>
                <strong>${escapeHtml(n.name)}</strong> ${inScene ? '<span class="pill ok">Ici</span>' : ""}
                <div class="pj-sub">${escapeHtml(n.role)} · ${escapeHtml(n.mood)}</div>
              </div>
              <button class="btn-icon" data-preview-npc="${n.id}" title="Écouter la voix de ${escapeHtml(n.name)}">🔊</button>
            </div>
            <div class="rel-bar"><div class="rel-fill" style="width:${relPct}%"></div></div>
            <div class="pj-meta-row">
              <span>Relation : ${n.relation > 0 ? "+" : ""}${n.relation} (${escapeHtml(n.relation_label)})</span>
              <span>Voix : ${escapeHtml(n.voice_speaker)}</span>
            </div>
            <div class="voice-mini-controls">
              <select data-npc-sp="${n.id}">${spOpts(n.voice_speaker)}</select>
              <select data-npc-fx="${n.id}">${fxOpts(n.voice_fx || "none")}</select>
            </div>
            <div style="margin-top:6px;display:flex;align-items:center;justify-content:space-between;gap:6px;">
              <span class="pj-sub">${n.voice_ref_audio ? "🎤 Sample cloné prêt" : "Clonage optionnel (.wav/.mp3)"}</span>
              <label class="btn btn-sm btn-outline" style="cursor:pointer;">
                🎤 Sample
                <input type="file" accept="audio/*" data-upload-voice="${n.id}" style="display:none;" />
              </label>
            </div>
          </div>
        `;
      })
      .join("");

    $("npcListContent").querySelectorAll("[data-upload-voice]").forEach((inp) => {
      inp.onchange = async () => {
        const file = inp.files?.[0];
        if (!file) return;
        const nid = inp.dataset.uploadVoice;
        const fd = new FormData();
        fd.append("audio", file);
        try {
          await api(`/api/voices/upload/${nid}`, { method: "POST", body: fd });
          toast("🎤 Sample vocal enregistré ! Activez 'Clonage Vocal' dans ⚙️ pour l'utiliser.");
          state.snapshot = await api(`/api/campaigns/${state.campaignId}`);
          renderNpcAndVoicesPanel();
        } catch (err) {
          toast(`Erreur upload voix : ${err.message}`);
        }
      };
    });

    $("npcListContent").querySelectorAll("[data-npc-sp], [data-npc-fx]").forEach((el) => {
      el.onchange = async () => {
        const nid = el.dataset.npcSp || el.dataset.npcFx;
        const npc = npcs.find((x) => x.id === nid);
        const sp = $("npcListContent").querySelector(`[data-npc-sp="${nid}"]`).value;
        const fx = $("npcListContent").querySelector(`[data-npc-fx="${nid}"]`).value;
        await api(`/api/campaigns/${state.campaignId}/npcs/${nid}/voice`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ voice_speaker: sp, voice_style: npc?.voice_style || "", voice_fx: fx }),
        });
        toast(`Voix de ${npc?.name} modifiée !`);
      };
    });

    $("npcListContent").querySelectorAll("[data-preview-npc]").forEach((btn) => {
      btn.onclick = () => {
        const npc = npcs.find((x) => x.id === btn.dataset.previewNpc);
        if (!npc) return;
        previewVoice(npc.voice_speaker, npc.voice_style, npc.voice_fx, `Bonjour voyageurs, je suis ${npc.name}. Que venez-vous chercher ici ?`);
      };
    });
  }

  function renderWorldPanel() {
    const quests = state.snapshot?.quests || [];
    $("questsListContent").innerHTML =
      quests
        .map(
          (q) => `
        <div class="quest-card">
          <div style="display:flex;justify-content:space-between;">
            <strong>${escapeHtml(q.title)}</strong>
            <span class="pill ${q.status === "completed" ? "ok" : "warn"}">${escapeHtml(q.status)}</span>
          </div>
          <div class="muted" style="margin:4px 0;">${escapeHtml(q.description)}</div>
          <ul style="padding-left:16px;font-size:12px;">
            ${(q.objectives || []).map((o) => `<li>${escapeHtml(o)}</li>`).join("")}
          </ul>
          ${q.reward ? `<div class="pj-sub" style="margin-top:4px;">Récompense : ${escapeHtml(q.reward)}</div>` : ""}
        </div>
      `
        )
        .join("") || '<div class="muted">Aucune quête enregistrée.</div>';

    const curLocId = state.snapshot?.campaign?.current_location_id;
    $("locationsListContent").innerHTML = (state.snapshot?.locations || [])
      .filter((l) => l.discovered)
      .map(
        (l) => `
      <div class="loc-card" style="${l.id === curLocId ? "border-color:var(--gold);" : ""}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${l.id === curLocId ? "📍 " : ""}${escapeHtml(l.name)}</strong>
          ${l.id !== curLocId ? `<button class="btn btn-sm btn-outline" data-travel="${l.id}">Aller</button>` : '<span class="pill ok">Actuel</span>'}
        </div>
        <div class="muted" style="margin-top:3px;">${escapeHtml(l.description)}</div>
      </div>
    `
      )
      .join("");

    $("locationsListContent").querySelectorAll("[data-travel]").forEach((btn) => {
      btn.onclick = () => moveLocation(btn.dataset.travel);
    });

    $("worldLoreBox").textContent = state.snapshot?.campaign?.world_lore || "";
  }

  function renderPresence(clients) {
    $("onlineCount").textContent = String(clients.length);
    $("onlineChips").innerHTML = clients
      .map((c) => `<span class="online-chip">${c.role === "mobile" ? "📱" : "🖥️"} ${escapeHtml(c.player_name || c.role)}</span>`)
      .join("");
  }

  // ===================== ACTIONS API =====================

  async function sendTextAction(text, actionType = "narrative", targetId = null, itemName = null) {
    const clean = (text || "").trim();
    if (!clean || !state.campaignId) return;
    const p = getSelectedPlayer();
    $("actionInput").value = "";
    $("sendActionBtn").disabled = true;
    try {
      await api(`/api/campaigns/${state.campaignId}/action`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          player_id: p?.id || null,
          player_name: p?.name || "Joueur",
          text: clean,
          action_type: actionType,
          target_id: targetId,
          item_name: itemName,
        }),
      });
    } catch (err) {
      toast(`Erreur action : ${err.message}`);
    } finally {
      $("sendActionBtn").disabled = false;
    }
  }

  async function doManualRoll(expr, label) {
    const p = getSelectedPlayer();
    try {
      await api(`/api/campaigns/${state.campaignId}/roll`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          player_id: p?.id || null,
          player_name: p?.name || "Joueur",
          expression: expr,
          label,
        }),
      });
    } catch (err) {
      toast(`Erreur jet : ${err.message}`);
    }
  }

  async function moveLocation(locId) {
    try {
      await api(`/api/campaigns/${state.campaignId}/move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ location_id: locId }),
      });
      toast("Déplacement effectué !");
    } catch (err) {
      toast(err.message);
    }
  }

  async function previewVoice(speaker, style, fx, text) {
    setGmStatus("voicing", `Test vocal Qwen3-TTS (${speaker})...`);
    try {
      const res = await api("/api/voices/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ speaker, style, fx, text }),
      });
      if (res.audio_url) {
        const a = new Audio(res.audio_url);
        a.play();
        toast(`Voix ${speaker} générée en ${res.elapsed_sec}s`);
      } else {
        toast("Mode navigateur actif (ou Qwen3-TTS indisponible).");
      }
      refreshSystemInfo();
    } catch (err) {
      toast(`Erreur test vocal : ${err.message}`);
    } finally {
      setGmStatus("idle", "Prêt");
    }
  }

  // ===================== MICROPHONE (PUSH-TO-TALK & MAINS-LIBRES) =====================

  function pickAudioMime() {
    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
    for (const c of candidates) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported(c)) return c;
    }
    return "";
  }

  async function ensureMicStream() {
    if (state.activeStream && state.activeStream.active) return state.activeStream;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Micro bloqué : ouvrez la page en HTTPS (ou localhost sur le PC).");
    }
    state.activeStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    return state.activeStream;
  }

  async function startRecording() {
    if (state.isRecording) return;
    try {
      const stream = await ensureMicStream();
      const mime = pickAudioMime();
      const mr = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      state.recordedChunks = [];
      state.mediaRecorder = mr;
      state.isRecording = true;

      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) state.recordedChunks.push(e.data);
      };
      mr.onstop = () => uploadRecordedVoice(mime);

      mr.start(150);
      $("micBtn").classList.add("recording");
      $("micLabel").textContent = "À l'écoute... (relâchez)";

      const p = getSelectedPlayer();
      if (state.ws && state.ws.readyState === 1) {
        state.ws.send(JSON.stringify({ type: "speaking", player_name: p?.name || "Joueur", active: true }));
      }
    } catch (err) {
      toast(err.message || "Accès micro refusé.");
    }
  }

  function stopRecording() {
    if (!state.isRecording) return;
    state.isRecording = false;
    $("micBtn").classList.remove("recording");
    $("micLabel").textContent = "Maintenir pour parler";
    if (state.mediaRecorder && state.mediaRecorder.state !== "inactive") {
      state.mediaRecorder.stop();
    }
  }

  async function uploadRecordedVoice(mime) {
    const blob = new Blob(state.recordedChunks, { type: mime || "audio/webm" });
    state.recordedChunks = [];
    if (blob.size < 900) return;

    const ext = (mime || "").includes("mp4") ? "m4a" : (mime || "").includes("ogg") ? "ogg" : "webm";
    const p = getSelectedPlayer();
    const form = new FormData();
    form.append("audio", blob, `voice.${ext}`);
    form.append("player_id", p?.id || "");
    form.append("player_name", p?.name || "Joueur");

    setGmStatus("transcribing", "Transcription de votre voix...");
    try {
      const res = await api(`/api/campaigns/${state.campaignId}/voice-action`, {
        method: "POST",
        body: form,
      });
      if (res.empty) toast("Aucune parole distincte détectée, réessayez.");
    } catch (err) {
      toast(`Erreur voix : ${err.message}`);
    } finally {
      setGmStatus("idle", "Prêt");
    }
  }

  // Mode Mains-Libres (détection automatique de parole VAD via Web Audio)
  async function toggleHandsFree(enabled) {
    state.handsFree = enabled;
    if (!enabled) {
      if (state.vadRaf) cancelAnimationFrame(state.vadRaf);
      if (state.isRecording) stopRecording();
      toast("Mode mains-libres désactivé.");
      return;
    }
    try {
      const stream = await ensureMicStream();
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      state.vadCtx = ctx;
      const buf = new Uint8Array(analyser.fftSize);
      toast("🎙️ Mains-libres actif : parlez naturellement, le MJ détecte la fin de phrase.");

      const loop = () => {
        if (!state.handsFree) return;
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / buf.length);
        const now = performance.now();

        // Ne pas s'auto-enregistrer pendant que le MJ parle
        if (!state.audioPlaying) {
          if (rms > 0.038) {
            state.vadSilenceSince = 0;
            if (!state.isRecording) startRecording();
          } else if (state.isRecording) {
            if (!state.vadSilenceSince) state.vadSilenceSince = now;
            if (now - state.vadSilenceSince > 1400) {
              state.vadSilenceSince = 0;
              stopRecording();
            }
          }
        }
        state.vadRaf = requestAnimationFrame(loop);
      };
      loop();
    } catch (err) {
      $("handsFreeToggle").checked = false;
      state.handsFree = false;
      toast(err.message);
    }
  }

  // ===================== SYSTEM INFO, CAMPAGNES & MODALES =====================

  async function refreshSystemInfo() {
    try {
      const info = await api("/api/system/info");
      state.system = info;

      const pOl = $("pillOllama");
      const llm = info.llm || {};
      if (llm.backend === "llama_cpp") {
        const shortName = (llm.active_model || "GGUF").replace(/-UD-|-it-uncensored/gi, " ").slice(0, 22);
        pOl.textContent =
          llm.state === "ready"
            ? `LLM: ${shortName} ✓`
            : llm.state === "loading"
            ? "LLM: Chargement MoE..."
            : `LLM: ${shortName} (prêt)`;
        pOl.className = "pill " + (llm.state === "ready" ? "ok" : llm.state === "error" ? "err" : "warn");
      } else {
        pOl.textContent = info.ollama.online ? `Ollama: ${info.settings.llm_model.split(":")[0]}` : "LLM: Hors ligne";
        pOl.className = "pill " + (info.ollama.online ? "ok" : "err");
      }

      const pTts = $("pillTts");
      const ttsSt = info.tts.state;
      const bankCount = info.tts.bank_voices_count || 0;
      const isBank = info.settings.tts_engine === "qwen3_bank" && bankCount > 0;
      pTts.textContent =
        ttsSt === "ready"
          ? isBank
            ? `Voix: Banque FR (${bankCount}) ✓`
            : "Voix: Qwen3 GPU ✓"
          : ttsSt === "loading"
          ? "Voix: Chargement..."
          : ttsSt === "browser_only"
          ? "Voix: Navigateur"
          : isBank
          ? `Voix: Banque FR (${bankCount})`
          : "Voix: Prête (à la demande)";
      pTts.className = "pill " + (ttsSt === "ready" ? "ok" : ttsSt === "error" ? "err" : "warn");

      const pGpu = $("pillVram");
      if (info.gpu.available) {
        pGpu.textContent = `RTX: ${info.gpu.used_vram_gb}/${info.gpu.total_vram_gb} Go`;
        pGpu.className = "pill " + (info.gpu.free_vram_gb > 1.5 ? "ok" : "warn");
      }

      // Alerte HTTPS pour téléphones accédant en HTTP sur le LAN
      if (
        window.location.protocol === "http:" &&
        window.location.hostname !== "localhost" &&
        window.location.hostname !== "127.0.0.1"
      ) {
        $("httpsRedirectLink").href = info.player_join_url;
        $("httpsBanner").classList.remove("hidden");
      }

      // Remplir les options de la modale réglages
      populateSettingsModal(info);
    } catch {}
  }

  function populateSettingsModal(info) {
    if ($("setLlmBackend")) {
      $("setLlmBackend").value = info.settings.llm_backend || "llama_cpp";
    }
    const ggufs = info.llm?.gguf_models || [];
    if ($("setLlamaModel")) {
      $("setLlamaModel").innerHTML = ggufs.length
        ? ggufs
            .map(
              (g) =>
                `<option value="${escapeHtml(g.path)}" ${
                  g.path === (info.llm?.llama_model_path || info.settings.llama_model_path) ? "selected" : ""
                }>${escapeHtml(g.name)} (${g.size_gb} Go)</option>`
            )
            .join("")
        : `<option value="">Aucun modèle .gguf dans data/models/</option>`;
    }
    const models = info.ollama.models?.length ? info.ollama.models : [info.settings.llm_model];
    $("setLlmModel").innerHTML = models
      .map((m) => `<option value="${escapeHtml(m)}" ${m === info.settings.llm_model ? "selected" : ""}>${escapeHtml(m)}</option>`)
      .join("");
    $("setTtsEngine").value = info.settings.tts_engine;
    $("setSttModel").value = info.settings.stt_model;
    $("setAudioBroadcast").value = info.settings.audio_broadcast_mode;
    $("setTtsEnabled").checked = !!info.settings.tts_enabled;

    $("testVoiceSpeaker").innerHTML = info.voice_speakers
      .map((v) => `<option value="${v.id}">${escapeHtml(v.label)}</option>`)
      .join("");
    $("testVoiceFx").innerHTML = Object.entries(info.voice_fx_presets)
      .map(([k, v]) => `<option value="${k}">${escapeHtml(v.label)}</option>`)
      .join("");

    // Archétypes PJ
    $("templateGrid").innerHTML = (info.player_templates || [])
      .map((t) => `<button type="button" class="chip" data-tpl="${t.id}">${escapeHtml(t.label)}</button>`)
      .join("");
    $("templateGrid").querySelectorAll("[data-tpl]").forEach((btn) => {
      btn.onclick = () => {
        const tpl = info.player_templates.find((x) => x.id === btn.dataset.tpl);
        if (!tpl) return;
        $("pjTemplateId").value = tpl.id;
        $("pjNameInput").value = tpl.name;
        $("pjArchInput").value = tpl.archetype;
        $("pjRaceInput").value = tpl.race;
        $("pjHpInput").value = tpl.hp_max;
        $("pjAcInput").value = tpl.ac;
        $("pjBackstoryInput").value = tpl.backstory;
        for (const k of ["FOR", "DEX", "CON", "INT", "SAG", "CHA"]) {
          $(`stat${k}`).value = tpl.stats[k];
        }
      };
    });
  }

  async function loadCampaignsAndOpen(preferredId = "") {
    const res = await api("/api/campaigns");
    state.campaigns = res.campaigns || [];
    $("campaignSelect").innerHTML = state.campaigns
      .map((c) => `<option value="${c.id}">${escapeHtml(c.title)} (${escapeHtml(c.genre)})</option>`)
      .join("");

    const targetId =
      (preferredId && state.campaigns.some((c) => c.id === preferredId) ? preferredId : "") ||
      state.campaigns[0]?.id;
    if (targetId) {
      await openCampaign(targetId);
    }
  }

  async function openCampaign(campaignId) {
    state.campaignId = campaignId;
    $("campaignSelect").value = campaignId;
    state.snapshot = await api(`/api/campaigns/${campaignId}`);
    renderAll(true);
    connectWebSocket(campaignId);

    if (IS_PLAYER_MODE && !state.snapshot.players.some((p) => p.id === state.selectedPlayerId)) {
      openPlayerJoinModal();
    }
  }

  function openPlayerJoinModal() {
    const players = state.snapshot?.players || [];
    $("joinPlayerGrid").innerHTML = players
      .map(
        (p) => `
      <button class="btn btn-outline" data-pick-pj="${p.id}">
        🛡️ ${escapeHtml(p.name)} (${escapeHtml(p.archetype)})
      </button>
    `
      )
      .join("");
    $("joinPlayerGrid").querySelectorAll("[data-pick-pj]").forEach((btn) => {
      btn.onclick = () => {
        selectPlayer(btn.dataset.pickPj);
        $("playerJoinModal").classList.add("hidden");
        toast(`Vous incarnez désormais ${getSelectedPlayer()?.name} !`);
      };
    });
    $("playerJoinModal").classList.remove("hidden");
  }

  // ===================== ÉVÉNEMENTS DOM =====================

  function bindEvents() {
    $("modeBadge").textContent = IS_PLAYER_MODE ? "Appareil Joueur Wi-Fi" : "Table MJ Locale (PC)";

    // Onglets colonne droite
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".rtab-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`rtab-${btn.dataset.rtab}`).classList.add("active");
      };
    });

    // Navigation mobile
    document.querySelectorAll(".mnav-btn").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll(".mnav-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const tab = btn.dataset.mtab;
        document.querySelectorAll(".panel").forEach((p) => p.classList.remove("mobile-active"));
        if (tab === "story") document.querySelector(".panel-center").classList.add("mobile-active");
        else if (tab === "sheet") document.querySelector(".panel-left").classList.add("mobile-active");
        else {
          document.querySelector(".panel-right").classList.add("mobile-active");
          const rtab = tab === "combat" ? "combat" : "npcs";
          document.querySelector(`.tab-btn[data-rtab="${rtab}"]`).click();
        }
      };
    });
    // Par défaut sur mobile : Scène active
    document.querySelector(".panel-center").classList.add("mobile-active");

    // Changement campagne & PJ actif
    $("campaignSelect").onchange = () => openCampaign($("campaignSelect").value);
    $("actingPlayerSelect").onchange = () => selectPlayer($("actingPlayerSelect").value);

    // Formulaire texte
    $("textActionForm").onsubmit = (e) => {
      e.preventDefault();
      sendTextAction($("actionInput").value);
    };

    // Bouton Push-to-Talk (souris + tactile mobile)
    const micBtn = $("micBtn");
    micBtn.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      startRecording();
    });
    window.addEventListener("pointerup", () => {
      if (state.isRecording && !state.handsFree) stopRecording();
    });

    // Raccourci clavier Espace pour Push-to-Talk sur PC
    window.addEventListener("keydown", (e) => {
      if (e.code === "Space" && !e.repeat && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
        e.preventDefault();
        startRecording();
      }
    });
    window.addEventListener("keyup", (e) => {
      if (e.code === "Space" && state.isRecording && !state.handsFree) {
        e.preventDefault();
        stopRecording();
      }
    });

    $("handsFreeToggle").onchange = (e) => toggleHandsFree(e.target.checked);

    // Audio controls
    $("toggleAudioBtn").onclick = () => {
      state.localAudioEnabled = !state.localAudioEnabled;
      $("toggleAudioBtn").textContent = state.localAudioEnabled ? "🔊" : "🔇";
      if (!state.localAudioEnabled) skipCurrentVoice();
      toast(state.localAudioEnabled ? "Son activé sur cet appareil" : "Son coupé sur cet appareil");
    };
    $("skipAudioBtn").onclick = skipCurrentVoice;

    // Lire la scène (derniers messages narrateur/PNJ)
    $("narrateSceneBtn").onclick = async () => {
      const msgs = (state.snapshot?.messages || []).filter((m) => m.role !== "player").slice(-2);
      if (!msgs.length) return;
      state.localAudioEnabled = true;
      $("toggleAudioBtn").textContent = "🔊";
      for (const m of msgs) {
        if (m.audio_url) {
          enqueueVoice({ speaker_id: m.speaker_id, speaker_name: m.speaker_name, audio_url: m.audio_url, text: m.text });
        } else {
          setGmStatus("voicing", `Génération vocale pour ${m.speaker_name}...`);
          await api(`/api/campaigns/${state.campaignId}/speak/${m.id}`, { method: "POST" });
        }
      }
      setGmStatus("idle", "Prêt");
    };

    // Préchauffage IA (llama-server MoE + Qwen3-TTS CUDA Graphs + Whisper CPU)
    $("warmupBtn").onclick = async () => {
      getPcmAudioCtx();
      $("warmupBtn").disabled = true;
      setGmStatus("loading", "Chargement Cerveau MoE + Qwen3-TTS (RTX 5070) + Whisper...");
      toast("Préchauffage complet lancé : Cerveau MoE → Qwen3-TTS CUDA Graphs → Whisper.");
      try {
        await api("/api/system/warmup", { method: "POST" });
        const poll = setInterval(async () => {
          await refreshSystemInfo();
          const llmDone = state.system?.llm?.backend !== "llama_cpp" || ["ready", "error"].includes(state.system?.llm?.state);
          const ttsDone = state.system?.tts?.state === "ready" || state.system?.tts?.state === "error" || state.system?.tts?.state === "browser_only";
          if (llmDone && ttsDone) {
            clearInterval(poll);
            $("warmupBtn").disabled = false;
            setGmStatus("idle", "Cerveau MoE & Voix prêts !");
            toast(
              state.system.tts.state === "ready"
                ? `✅ ${state.system?.llm?.active_model || "LLM"} + Qwen3-TTS Streaming prêts !`
                : `⚠️ ${state.system.tts.error || state.system.llm?.error}`
            );
          }
        }, 2500);
      } catch (err) {
        $("warmupBtn").disabled = false;
        toast(err.message);
      }
    };

    // Modales fermeture
    document.querySelectorAll(".close-modal").forEach((b) => {
      b.onclick = () => $(b.dataset.close).classList.add("hidden");
    });

    // QR Code Wi-Fi
    $("openQrBtn").onclick = () => {
      const url = state.system?.player_join_url
        ? `${state.system.player_join_url}&campaign=${state.campaignId}`
        : window.location.href;
      $("qrUrlText").textContent = url;
      $("qrImage").src = `/api/system/qrcode?campaign_id=${encodeURIComponent(state.campaignId)}&t=${Date.now()}`;
      $("qrModal").classList.remove("hidden");
    };
    $("copyQrUrlBtn").onclick = () => {
      navigator.clipboard?.writeText($("qrUrlText").textContent);
      toast("Lien Wi-Fi copié !");
    };

    // Studio Univers
    $("openStudioBtn").onclick = () => $("studioModal").classList.remove("hidden");
    $("universePresets").querySelectorAll("[data-preset]").forEach((btn) => {
      btn.onclick = () => {
        const p = UNIVERSE_PRESETS[btn.dataset.preset];
        if (!p) return;
        $("campTitleInput").value = p.title;
        $("campGenreInput").value = p.genre;
        $("campToneInput").value = p.tone;
        $("campPitchInput").value = p.pitch;
      };
    });

    $("createCampaignForm").onsubmit = async (e) => {
      e.preventDefault();
      $("submitCampaignBtn").disabled = true;
      $("submitCampaignBtn").textContent = "⏳ Création du monde par l'IA...";
      try {
        const snap = await api("/api/campaigns", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: $("campTitleInput").value,
            genre: $("campGenreInput").value,
            tone: $("campToneInput").value,
            pitch: $("campPitchInput").value,
            generate_with_ai: true,
          }),
        });
        $("studioModal").classList.add("hidden");
        toast(`✨ Campagne "${snap.campaign.title}" générée !`);
        await loadCampaignsAndOpen(snap.campaign.id);
      } catch (err) {
        toast(`Erreur création : ${err.message}`);
      } finally {
        $("submitCampaignBtn").disabled = false;
        $("submitCampaignBtn").textContent = "✨ Générer la campagne avec l'IA";
      }
    };

    // Création PJ
    $("openCreatePlayerBtn").onclick = () => $("createPlayerModal").classList.remove("hidden");
    $("joinCreateNewBtn").onclick = () => {
      $("playerJoinModal").classList.add("hidden");
      $("createPlayerModal").classList.remove("hidden");
    };

    $("createPlayerForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api(`/api/campaigns/${state.campaignId}/players`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("pjNameInput").value,
            archetype: $("pjArchInput").value,
            race: $("pjRaceInput").value,
            hp_max: Number($("pjHpInput").value),
            ac: Number($("pjAcInput").value),
            backstory: $("pjBackstoryInput").value,
            template_id: $("pjTemplateId").value || null,
            stats: {
              FOR: Number($("statFOR").value),
              DEX: Number($("statDEX").value),
              CON: Number($("statCON").value),
              INT: Number($("statINT").value),
              SAG: Number($("statSAG").value),
              CHA: Number($("statCHA").value),
            },
          }),
        });
        $("createPlayerModal").classList.add("hidden");
        selectPlayer(res.player.id);
        toast(`🛡️ ${res.player.name} rejoint l'aventure !`);
      } catch (err) {
        toast(err.message);
      }
    };

    // Réglages
    $("openSettingsBtn").onclick = async () => {
      await refreshSystemInfo();
      $("settingsModal").classList.remove("hidden");
    };

    $("settingsForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/system/settings", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            llm_backend: $("setLlmBackend")?.value,
            llama_model_path: $("setLlamaModel")?.value,
            llm_model: $("setLlmModel").value,
            tts_engine: $("setTtsEngine").value,
            stt_model: $("setSttModel").value,
            audio_broadcast_mode: $("setAudioBroadcast").value,
            tts_enabled: $("setTtsEnabled").checked,
          }),
        });
        await refreshSystemInfo();
        $("settingsModal").classList.add("hidden");
        toast("Réglages enregistrés !");
      } catch (err) {
        toast(err.message);
      }
    };

    $("runVoiceTestBtn").onclick = () => {
      previewVoice(
        $("testVoiceSpeaker").value,
        $("testVoiceStyle").value,
        $("testVoiceFx").value,
        $("testVoiceText").value
      );
    };
  }

  // ===================== BOOT =====================

  async function init() {
    // Débloquer l'AudioContext dès la 1re interaction utilisateur pour un streaming PCM sans délai
    const unlockAudio = () => {
      getPcmAudioCtx();
      document.removeEventListener("pointerdown", unlockAudio);
      document.removeEventListener("keydown", unlockAudio);
    };
    document.addEventListener("pointerdown", unlockAudio, { once: true });
    document.addEventListener("keydown", unlockAudio, { once: true });

    bindEvents();
    await refreshSystemInfo();
    await loadCampaignsAndOpen(INITIAL_CAMPAIGN_PARAM);
    setInterval(refreshSystemInfo, 15000);
  }

  init();
})();
