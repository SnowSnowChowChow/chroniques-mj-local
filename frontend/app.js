/* Chroniques — Client Temps Réel Multi-Appareils (Table PC + Téléphones Wi-Fi) */
(() => {
  const params = new URLSearchParams(window.location.search);
  // Le serveur a le dernier mot : hors du PC de la table, un appareil est toujours joueur.
  let IS_PLAYER_MODE = params.get("mode") === "player";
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
    userAudioUnlocked: false,
    deferredVoiceItems: [],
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
    showGmSpoilers: false,
    voiceCatalog: [],
    scenarioSources: [],
    scenarioSourceCategory: "all",
    voiceMuted: false,
    micHeld: false,
    micStarting: false,
    feedbackBusy: false,
    feedCampaignId: "",
    lastFighter: "",
    viewedPlayerId: "",
    events: null,
    wsFailures: 0,
    tableVoiceUntil: 0,
    wakeLock: null,
  };

  const STATS = ["FOR", "DEX", "CON", "INT", "SAG", "CHA"];
  const SKILLS = ["Athlétisme", "Acrobaties", "Discrétion", "Escamotage", "Crochetage", "Arcanes", "Histoire", "Investigation",
    "Nature", "Technologie", "Perception", "Survie", "Médecine", "Intuition", "Persuasion", "Intimidation", "Tromperie", "Représentation"];
  const STAT_BUDGET = 79; // Même limite que le serveur (hero_sheet.py).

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

  // Un message répété, ou de même `topic`, remplace le précédent ; un téléphone n'en montre jamais plus de deux, pour laisser lire le récit.
  function toast(msg, duration = 4200, topic = msg) {
    const box = $("toastContainer");
    [...box.children].filter((t) => t.dataset.topic === topic).forEach((t) => t.remove());
    while (IS_PLAYER_MODE && box.children.length > 1) box.firstElementChild.remove();
    const el = document.createElement("div");
    el.className = "toast";
    el.dataset.topic = topic;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => el.remove(), duration);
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
      const error = new Error(detail);
      error.status = res.status;
      throw error;
    }
    return res.json();
  }

  function applyMode() {
    document.body.classList.toggle("player-mode", IS_PLAYER_MODE);
    $("modeBadge").textContent = IS_PLAYER_MODE ? "Appareil Joueur Wi-Fi" : "Table MJ Locale (PC)";
    if (IS_PLAYER_MODE) {
      state.showGmSpoilers = false;
      $("sceneMoreBtn").textContent = "☰";
      $("sceneMoreBtn").title = "Menu";
    }
  }

  function showImportNotes(validation) {
    const notes = [...(validation?.errors || []), ...(validation?.warnings || [])];
    for (const note of notes.slice(0, 4)) toast(`⚠️ ${note}`, 14000);
    if (notes.length > 4) toast(`⚠️ … et ${notes.length - 4} autre(s) point(s) à relire dans ce scénario.`, 14000);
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
    if (!state.userAudioUnlocked) {
      state.deferredVoiceItems.push(item);
      return;
    }
    state.audioQueue.push(item);
    if (!state.audioPlaying) playNextVoice();
  }

  const sceneAudio = new SceneAudio();
  let previewAudio = null;
  function updateSceneAudio() {
    const choice = $("sceneMode").value;
    const mode = choice === "auto" ? SceneAudio.select(state.snapshot) : choice;
    const enabled = mode !== "off" && shouldPlayAudioHere() && !state.isRecording && !state.handsFree;
    const amount = enabled ? Number($("sceneLevel").value) / 100 : 0;
    const playing = state.audioPlaying || state.pcmActiveSources.size || previewAudio;
    sceneAudio.update(state.pcmAudioCtx, mode, amount, playing);
    const names = {fire:"Feu", wind:"Vent", rain:"Pluie", depths:"Souterrain", battle:"Combat"};
    $("sceneStatus").textContent = amount ? names[mode] + " · " + $("sceneLevel").value + " %" :
      choice === "off" ? "Désactivée" : "En pause";
  }

  function setSpeakingIndicator(speakerName) {
    updateSceneAudio();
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

  const { decodeBase64Pcm16, connectFxChain } = window.ChroniquesVoice;

  function enqueuePcmChunk(evt) {
    if (!shouldPlayAudioHere() || !evt.pcm_b64) return;
    if (!state.userAudioUnlocked) return;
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

  // Coupe tout ce qui parle ici, et ignore la suite de la réplique jusqu'au prochain tour.
  function silenceGm() {
    state.voiceMuted = true;
    state.audioQueue = [];
    state.deferredVoiceItems = [];
    previewAudio?.pause();
    previewAudio = null;
    skipCurrentVoice();
  }

  function stopGmVoice() {
    silenceGm();
    api(`/api/campaigns/${state.campaignId}/voice/stop`, { method: "POST" }).catch((err) => toast(err.message));
  }

  // ===================== WEBSOCKET TEMPS RÉEL =====================

  // Safari sur iPhone refuse les WebSocket derrière un certificat local : on passe alors par un flux HTTP.
  function connectEvents(campaignId) {
    state.events?.close();
    const events = new EventSource(`/api/campaigns/${encodeURIComponent(campaignId)}/events`);
    state.events = events;
    events.onopen = () => feedback.sync(campaignId);
    events.onmessage = (ev) => {
      if (state.events === events) handleWsEvent(JSON.parse(ev.data));
    };
  }

  function connectWebSocket(campaignId) {
    if (state.ws) {
      const old = state.ws;
      state.ws = null;
      try { old.close(); } catch {}
    }
    state.events?.close();
    state.events = null;
    if (state.wsFailures >= 2) return connectEvents(campaignId);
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
    ws.onopen = () => {
      state.wsFailures = 0;
      feedback.sync(campaignId);
    };
    ws.onclose = () => {
      if (IS_PLAYER_MODE && state.ws === ws) state.wsFailures += 1;
      // Une connexion remplacée volontairement ne doit pas en rouvrir une autre.
      setTimeout(() => {
        if (state.ws === ws && state.campaignId === campaignId) connectWebSocket(campaignId);
      }, 2500);
    };
  }

  function sendWsIdentity() {
    if (state.events) return connectEvents(state.campaignId);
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
      case "feedback_status":
        if (evt.campaign_id === state.campaignId) feedback.display(evt.enabled);
        break;
      case "state_update":
        if (evt.state) {
          state.snapshot = evt.state;
          renderAll();
        }
        break;
      case "turn_undone":
        silenceGm();
        state.snapshot = evt.state;
        state.feedCampaignId = "";
        renderAll();
        renderSuggestions([]);
        toast(`↩️ Tour annulé : ${evt.label}`);
        break;
      case "voice_stop":
        state.tableVoiceUntil = 0;
        silenceGm();
        break;
      case "table_moved":
        if (IS_PLAYER_MODE && (evt.restarted || evt.campaign_id !== state.campaignId)) {
          state.feedCampaignId = null;
          renderSuggestions([]);
          loadCampaignsAndOpen(evt.campaign_id)
            .then(() => toast(`📖 La table joue maintenant « ${state.snapshot.campaign.title} ».`))
            .catch((err) => toast(err.message));
        }
        break;
      case "message":
        if (evt.message?.role === "player") state.voiceMuted = false;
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
      case "table_ready":
        toast("🎲 Tout le monde est là. À vous de jouer !");
        if (!IS_PLAYER_MODE) requestGmRecap("auto");
        break;
      case "mechanics":
        appendMechanicsBanner(evt.rolls || [], evt.facts || []);
        scrollFeedToBottom();
        break;
      case "gm_assistant":
        state.voiceMuted = false;
        if (appendGmAssistantCard(evt) === $("storyFeed").firstElementChild) $("storyFeed").scrollTop = 0;
        else scrollFeedToBottom();
        break;
      case "voice_tv":
        state.tableVoiceUntil = Math.max(performance.now(), state.tableVoiceUntil) + evt.seconds * 1000;
        break;
      case "voice_pcm_chunk":
        noteTableVoice((evt.pcm_b64 || "").length * 0.375 / (evt.sr || 24000));
        if (!state.voiceMuted) enqueuePcmChunk(evt);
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
        if (!evt.already_streamed) noteTableVoice((evt.text || "").length / 14);
        if (state.voiceMuted) break;
        if (!evt.already_streamed) {
          enqueueVoice(evt);
        } else if (!state.userAudioUnlocked && evt.audio_url && !evt.tv_audio) {
          // Si le stream PCM a eu lieu avant le 1er clic navigateur (Autoplay bloqué), conserver le WAV complet pour le 1er clic
          state.deferredVoiceItems.push(evt);
        }
        break;
      case "model_alert":
        showModelAlert(evt.text, evt.blocking);
        break;
      case "gm_status":
        setGmStatus(evt.status, evt.detail);
        break;
      case "player_speaking":
        if (evt.active) {
          setGmStatus("busy", `🎙️ ${evt.player_name} est en train de parler...`);
        } else if ($("gmStatusText").textContent.startsWith("🎙️")) {
          setGmStatus("idle", "Prêt");
        }
        break;
      case "presence":
        renderPresence(evt.clients || []);
        break;
      case "turn_complete":
        if (evt.state) {
          state.snapshot = evt.state;
          renderAll();
        }
        renderSuggestions(evt.suggested_actions || []);
        if (evt.timings && evt.timings.t_first_audio != null) {
          setGmStatus("idle", `Prêt (1re voix en ${evt.timings.t_first_audio}s)`);
        }
        refreshSystemInfo();
        break;
    }
  }

  // Le téléphone ne joue pas la voix du MJ, mais son micro l'entend : il doit savoir quand elle parle.
  function noteTableVoice(seconds) {
    if (shouldPlayAudioHere()) return;
    state.tableVoiceUntil = Math.max(performance.now(), state.tableVoiceUntil) + seconds * 1000;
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
    const chosen = players.find((p) => p.id === state.selectedPlayerId);
    // Un téléphone sans héros n'agit pas : il ne doit jamais parler à la place du premier de la liste.
    return chosen || (IS_PLAYER_MODE ? null : players[0]);
  }

  // Vrai si l'on peut agir. Sinon, propose de choisir un héros.
  function heroReady() {
    if (!IS_PLAYER_MODE || getSelectedPlayer()) return true;
    openPlayerJoinModal();
    return false;
  }

  async function claimHero(pid) {
    await api(`/api/campaigns/${state.campaignId}/players/${pid}/claim`, { method: "POST" });
    selectPlayer(pid);
  }

  // Le MJ a pu rendre ce héros disponible : le serveur a le dernier mot.
  async function checkMyHero() {
    const campaignId = state.campaignId;
    const { player_id } = await api(`/api/campaigns/${campaignId}/me`);
    if (state.campaignId !== campaignId || player_id === state.selectedPlayerId) return;
    state.selectedPlayerId = player_id;
    renderAll();
    if (!player_id) openPlayerJoinModal();
  }

  function selectPlayer(pid) {
    state.selectedPlayerId = pid;
    state.viewedPlayerId = "";
    localStorage.setItem("chroniques_player_id", pid);
    renderTalk();
    renderPartyAndSheet();
    renderCombatPanel();
    sendWsIdentity();
  }

  // Sur le PC de la table, le héros dont c'est le tour est choisi tout seul.
  function followCombatTurn() {
    const combat = state.snapshot.combat || {};
    const actor = combat.active ? combat.combatants?.[Number(combat.turn_index || 0)] : null;
    const key = actor?.kind === "player" ? `${combat.round}:${actor.id}` : "";
    if (key && key !== state.lastFighter && !IS_PLAYER_MODE) state.selectedPlayerId = actor.id;
    state.lastFighter = key;
  }

  // À qui parle ce héros : un portrait à toucher par personne présente. Toucher de nouveau : ne plus viser personne.
  function renderTalk() {
    const { people = [] } = state.snapshot?.talk_to || {};
    const hero = getSelectedPlayer(), { mate, sure } = talkChoice(hero);
    const key = JSON.stringify([hero?.id, people, mate, sure]);
    if (key === state.talkShown) return;
    state.talkShown = key;
    markTalkNames();
    const bar = $("talkBar");
    bar.replaceChildren();
    if (!hero || !people.length) return;
    const label = document.createElement("span");
    label.className = "talk-label";
    label.textContent = mate && sure ? "Vous parlez à" : "Parler à";
    bar.append(label, ...people.map((npc) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "talk-chip";
      btn.title = npc.title;
      btn.setAttribute("aria-pressed", String(npc.id === mate));
      btn.style.setProperty("--tint", npc.color);
      const face = document.createElement("span");
      face.className = "talk-face";
      face.textContent = npc.name.slice(0, 1).toUpperCase();
      if (npc.image) {
        const img = document.createElement("img");
        img.alt = "";
        img.src = npc.image;
        img.onerror = () => img.remove();
        face.append(img);
      }
      btn.append(face, npc.name);
      btn.onclick = () => chooseTalk(npc.id === mate && sure ? "" : npc.id);
      return btn;
    }));
    bar.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  // Le choix du joueur se voit tout de suite et reste affiché tant que le serveur, occupé par le MJ, ne l'a pas enregistré.
  function talkChoice(hero) {
    if (!hero) return {};
    const { with: mates = {}, chosen = [] } = state.snapshot?.talk_to || {};
    const wish = state.talkWish;
    if (wish && wish.hero === hero.id && wish.campaign === state.campaignId) return { mate: wish.npc, sure: Boolean(wish.npc) };
    return { mate: mates[hero.id], sure: chosen.includes(hero.id) };
  }

  async function chooseTalk(npcId) {
    const hero = getSelectedPlayer();
    if (!hero) return toast("Choisissez d'abord votre héros.");
    const wish = (state.talkWish = { hero: hero.id, npc: npcId, campaign: state.campaignId });
    renderTalk();
    const name = (state.snapshot.talk_to?.people || []).find((p) => p.id === npcId)?.name;
    toast(name ? `💬 Vous parlez à ${name}. Maintenez « action » et parlez.` : "Vous ne parlez plus à quelqu'un en particulier.", 2500, "talk");
    try {
      await api(`/api/campaigns/${wish.campaign}/talk`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ player_id: hero.id, npc_id: npcId }),
      });
      const talk = state.campaignId === wish.campaign && state.snapshot?.talk_to;
      if (talk) {
        talk.with = { ...talk.with, [hero.id]: npcId || undefined };
        talk.chosen = [...(talk.chosen || []).filter((id) => id !== hero.id), ...(npcId ? [hero.id] : [])];
      }
    } catch (err) {
      toast(err.message, 4200, "talk");
    }
    if (state.talkWish === wish) state.talkWish = null;
    renderTalk();
  }

  // Dans l'histoire, le nom d'une personne présente se touche aussi pour lui parler.
  function markTalkNames() {
    const here = new Set((state.snapshot?.talk_to?.people || []).map((p) => p.id));
    document.querySelectorAll("#storyFeed .talk-name").forEach((b) => { b.disabled = !here.has(b.dataset.talkId); });
  }

  // Des sorties existent, mais personne ne les a encore nommées : on demande au MJ, sans les dévoiler ici.
  const askWays = () => api(`/api/campaigns/${state.campaignId}/ways`, { method: "POST" }).catch((err) => toast(err.message));

  function renderAll() {
    if (!state.snapshot) return;
    followCombatTurn();
    if (IS_PLAYER_MODE && state.selectedPlayerId && !getSelectedPlayer()?.claimed) checkMyHero().catch(() => {});
    if (!$("playerJoinModal").classList.contains("hidden")) window.Heroes.renderJoin();
    window.Heroes.renderStart();
    window.Heroes.renderIdle();
    updateSceneAudio();
    const camp = state.snapshot.campaign;
    const loc = state.snapshot.current_location;

    $("clockDay").textContent = `Jour ${camp.day}`;
    $("clockTime").textContent = camp.time_formatted ? `${camp.time_formatted} (${camp.time_of_day})` : camp.time_of_day;
    $("clockWeather").textContent = camp.weather;

    if (loc) {
      $("locName").textContent = loc.name;
      $("locAtmo").textContent = loc.atmosphere || loc.description;
      $("locDanger").textContent = `Danger ${loc.danger_level}/5`;

      const locMap = Object.fromEntries(state.snapshot.locations.map((l) => [l.id, l]));
      // Un scénario en actes garde des lieux fermés : le PC, visible de la table, ne les montre pas non plus.
      const open = camp.director_meta?.gated && !state.snapshot.combat?.active ? new Set((state.snapshot.guide?.ways || []).map((w) => w.id)) : null;
      const known = new Set((state.snapshot.atlas?.places || []).map((p) => p.id));
      const exits = (loc.connections || []).filter((id) => known.has(id) && (!open || open.has(id))).map((id) => locMap[id]).filter(Boolean);
      $("sceneExits").innerHTML = exits
        .map((ex) => `<button class="exit-btn" data-move="${ex.id}">🧭 Aller : ${escapeHtml(ex.name)}</button>`)
        .join("") + (state.snapshot.guide?.more ? '<button class="exit-btn" data-more>🧭 Où peut-on aller ?</button>' : "");
      $("sceneExits").querySelector("[data-more]")?.addEventListener("click", askWays);
      $("sceneExits").querySelectorAll("[data-move]").forEach((btn) => {
        btn.onclick = () => moveLocation(btn.dataset.move);
      });
    }

    const guide = state.snapshot.guide || {};
    $("sceneGoal").textContent = guide.goal ? `🎯 ${guide.goal}` : "";
    $("waysBar").innerHTML = (guide.ways || [])
      .map((w) => `<button class="suggestion-chip way-chip" data-way="${escapeHtml(w.name)}">🧭 ${escapeHtml(w.name)}</button>`)
      .join("") + (guide.more ? '<button class="suggestion-chip way-chip" data-more>🧭 Où peut-on aller ?</button>' : "");
    $("waysBar").querySelector("[data-more]")?.addEventListener("click", askWays);
    $("waysBar").querySelectorAll("[data-way]").forEach((btn) => {
      btn.onclick = () => sendTextAction(`On va ici : ${btn.dataset.way}.`);
    });

    renderTalk();
    renderPartyAndSheet();
    renderCombatPanel();
    renderDirectorPanel();
    renderNpcAndVoicesPanel();
    renderWorldPanel();
    atlas.render();
    encounters.render();
    renderStoryFeed();
    renderEnding();
    $("undoTurnBtn").disabled = !state.snapshot.undo_label;
    $("undoTurnBtn").title = state.snapshot.undo_label ? `Annuler : ${state.snapshot.undo_label}` : "Aucun tour à annuler";
  }

  // La partie est finie : le bilan s'ouvre une fois, et reste accessible tant que la table ne continue pas.
  function renderEnding() {
    const end = state.snapshot.ending;
    const key = end ? `${state.snapshot.campaign.id}|${end.turns}` : "";
    if (key === state.endingShown) return;
    state.endingShown = key;
    $("endingModal").classList.toggle("hidden", !end);
    if (!end) return;
    const list = (label, items) => (items.length ? `<p><strong>${label}</strong> ${items.map(escapeHtml).join(" ; ")}</p>` : "");
    $("endingHeadline").textContent = end.headline;
    $("endingBody").innerHTML = `
      <p class="muted">${escapeHtml(end.title)}</p>
      <ul class="ending-stats">
        <li><b>${end.days}</b> jour${end.days > 1 ? "s" : ""}</li>
        <li><b>${end.turns}</b> tours joués</li>
        <li><b>${end.clues[0]}/${end.clues[1]}</b> indices trouvés</li>
        <li><b>${end.places[0]}/${end.places[1]}</b> lieux visités</li>
      </ul>
      ${list("Vos actes marquants :", end.deeds)}
      ${list("Ils ne sont plus là :", end.fallen)}
      ${list("Héros :", end.heroes.map((h) => `${h.name}, niveau ${h.level}, ${h.gold} ${window.Heroes.words().money}${h.alive ? "" : ", mort"}`))}`;
  }

  function renderPartyAndSheet() {
    const players = state.snapshot?.players || [];
    const active = getSelectedPlayer();
    if (active) state.selectedPlayerId = active.id;

    // Un téléphone peut lire la fiche des compagnons, sans pouvoir la toucher.
    const shown = (IS_PLAYER_MODE && players.find((p) => p.id === state.viewedPlayerId)) || active;
    const mine = !IS_PLAYER_MODE || (!!shown && shown.id === active?.id);

    // Sélecteur dans le dock d'action
    $("actingPlayerSelect").innerHTML = (IS_PLAYER_MODE ? players.filter((p) => p === active) : players)
      .map((p) => `<option value="${p.id}" ${p.id === state.selectedPlayerId ? "selected" : ""}>${escapeHtml(p.name)} (${escapeHtml(p.archetype)})</option>`)
      .join("");

    // Liste cartes PJ
    $("partyList").innerHTML = players
      .map((p) => {
        const pct = Math.max(0, Math.min(100, Math.round((p.hp / Math.max(1, p.hp_max)) * 100)));
        const hpClass = pct <= 30 ? "low" : pct <= 60 ? "mid" : "";
        return `
          <div class="pj-card ${p.id === (shown?.id || "") ? "selected" : ""}" data-pid="${p.id}">
            <div class="pj-card-top">
              <div class="pj-name-wrap">
                ${window.Heroes.portrait(p)}
                <div>
                  <div class="pj-title">${escapeHtml(p.name)}</div>
                  <div class="pj-sub">${escapeHtml(p.race)} · ${escapeHtml(p.archetype)} Niv.${p.level}</div>
                </div>
              </div>
              <div class="pj-sub">CA ${p.ac_now ?? p.ac}</div>
            </div>
            <div class="pj-meta-row"><span class="pj-tag">${!p.claimed ? "" : IS_PLAYER_MODE && p === active ? "📱 Votre héros" : p.played_by === "table" ? "🖥️ Joué sur le PC" : "📱 Joué sur téléphone"}</span>
              <span class="item-actions gm-only">${p.claimed ? `<button class="btn btn-sm btn-outline" data-release="${p.id}" title="Ce héros quitte l'histoire jusqu'à ce que quelqu'un le reprenne">Libérer</button>` : ""}
              <button class="btn btn-sm btn-outline" data-remove-pj="${p.id}">Retirer</button></span></div>
            <div class="hp-bar-wrap"><div class="hp-bar-fill ${hpClass}" style="width:${pct}%"></div></div>
            <div class="pj-meta-row">
              <span>❤️ ${p.hp}/${p.hp_max} PV</span>
              <span>🪙 ${p.gold} ${window.Heroes.words().coin} · ✨ ${p.xp} XP</span>
            </div>
          </div>
        `;
      })
      .join("");

    $("partyList").querySelectorAll(".pj-card").forEach((el) => {
      el.onclick = () => {
        if (!IS_PLAYER_MODE) return selectPlayer(el.dataset.pid);
        state.viewedPlayerId = el.dataset.pid;
        renderPartyAndSheet();
      };
    });
    $("partyList").querySelectorAll("[data-release]").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        api(`/api/campaigns/${state.campaignId}/players/${btn.dataset.release}/release`, { method: "POST" })
          .catch((err) => toast(err.message));
      };
    });

    $("partyList").querySelectorAll("[data-remove-pj]").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        window.Heroes.remove(btn.dataset.removePj);
      };
    });

    // Fiche détaillée du PJ sélectionné
    if (!shown) {
      $("activeSheetBox").innerHTML = IS_PLAYER_MODE
        ? `<button class="btn btn-gold" id="sheetJoinBtn">Choisir ou créer mon héros</button>`
        : `<div class="empty-hint">Aucun personnage. Cliquez sur + PJ !</div>`;
      if ($("sheetJoinBtn")) $("sheetJoinBtn").onclick = openPlayerJoinModal;
      return;
    }
    renderSheet(shown, mine, players);
  }

  // Le serveur range la modification après le tour en cours : le dire si cela se fait attendre.
  function sayIfWaiting() {
    const timer = setTimeout(() => toast("⏳ Ce sera fait dès la fin du tour en cours."), 1200);
    return () => clearTimeout(timer);
  }

  async function manageItem(hero, item, action, targetId = "") {
    const done = sayIfWaiting();
    try {
      await api(`/api/campaigns/${state.campaignId}/players/${hero.id}/items`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item, action, target_id: targetId }),
      });
    } catch (err) {
      toast(err.message);
    } finally {
      done();
    }
  }

  // Demande un compagnon. Rien si l'on annule.
  async function askWho(title, people, verb = "Valider") {
    const dialog = $("giveDialog");
    $("giveTitle").textContent = title;
    dialog.querySelector('[value="go"]').textContent = verb;
    $("giveTarget").innerHTML = people.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join("");
    dialog.returnValue = "";
    dialog.showModal();
    await new Promise((resolve) => dialog.addEventListener("close", resolve, { once: true }));
    return dialog.returnValue === "go" ? people.find((p) => p.id === $("giveTarget").value) : null;
  }

  async function giveItem(hero, item, others) {
    const target = await askWho(`Donner ${item.name}`, others, "Donner");
    if (target) manageItem(hero, item.id || item.name, "give", target.id);
  }

  function openEditSheet(hero) {
    $("editName").value = hero.name;
    $("editArch").value = hero.archetype;
    $("editRace").value = hero.race;
    $("editColor").value = /^#[0-9a-f]{6}$/i.test(hero.avatar_color) ? hero.avatar_color : "#d4a853";
    $("editBackstory").value = hero.backstory || "";
    $("editLook").value = hero.look || "";
    $("editGender").value = hero.gender || "";
    $("editSheetModal").classList.remove("hidden");
    $("editSheetForm").onsubmit = async (e) => {
      e.preventDefault();
      const done = sayIfWaiting();
      try {
        await api(`/api/campaigns/${state.campaignId}/players/${hero.id}/sheet`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("editName").value,
            archetype: $("editArch").value,
            race: $("editRace").value,
            avatar_color: $("editColor").value,
            backstory: $("editBackstory").value,
            look: $("editLook").value,
            gender: $("editGender").value,
          }),
        });
        $("editSheetModal").classList.add("hidden");
        toast("Fiche enregistrée.");
      } catch (err) {
        toast(err.message);
      } finally {
        done();
      }
    };
  }

  // `mine` : cette fiche peut être utilisée et modifiée depuis cet appareil.
  function renderSheet(active, mine, players) {
    const others = players.filter((p) => p.id !== active.id);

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
      .map((item, i) => {
        const tag = item.damage ? `⚔️ ${item.damage}` : item.heal ? `🧪 ${item.heal}` : "";
        const manageBtns = !mine ? "" : [
          item.kind === "weapon" ? (item.equipped
            ? '<span class="pill ok">En main</span>'
            : `<button class="btn btn-sm btn-outline" data-item="${i}" data-do="equip">Prendre</button>`) : "",
          item.kind !== "armor" && others.length ? `<button class="btn btn-sm btn-outline" data-item="${i}" data-do="give">Donner</button>` : "",
          item.kind !== "armor" ? `<button class="btn btn-sm btn-outline" data-item="${i}" data-do="drop" aria-label="Jeter ${escapeHtml(item.name)}">Jeter</button>` : "",
        ].join("");
        const useBtn =
          mine && item.kind === "consumable"
            ? `<button class="btn btn-sm btn-outline" data-use-item="${escapeHtml(item.name)}">Utiliser</button>`
            : "";
        return `
          <div class="inv-item">
            <div>
              <strong>${escapeHtml(item.name)}</strong> ${item.quantity > 1 ? `×${item.quantity}` : ""}
              <div class="pj-sub">${escapeHtml(tag || item.description || "")}</div>
            </div>
            <div class="item-actions">${useBtn}${manageBtns}</div>
          </div>
        `;
      })
      .join("");

    const condsHtml = (active.conditions || []).length
      ? `<div style="margin-bottom:8px;">${active.conditions.map((c) => `<span class="pill err">${escapeHtml(c)}</span>`).join(" ")}</div>`
      : "";

    $("activeSheetBox").innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
        <div class="hero-title">${window.Heroes.portrait(active, true)}<div class="section-mini-title">${escapeHtml(active.name)}${mine ? " (touchez une stat = dé D20)" : ""}</div></div>
        ${mine ? '<button class="btn btn-sm btn-outline" id="editSheetBtn">✏️ Modifier</button>' : ""}
      </div>
      ${condsHtml}
      <div class="stats-grid">${statsHtml}</div>
      <div class="section-mini-title">Compétences maîtrisées</div>
      <div class="muted" style="margin-bottom:10px;">${(active.proficient_skills || []).map(escapeHtml).join(", ") || "Aucune"}</div>
      ${window.Heroes.sheet(active, mine)}
      <div class="section-mini-title" style="margin-top:10px;">Inventaire & Équipement</div>
      ${invHtml || '<div class="muted">Sac vide</div>'}
      ${mine && active.backstory ? `<div class="section-mini-title" style="margin-top:12px;">Histoire</div><div class="muted backstory">${escapeHtml(active.backstory)}</div>` : ""}
      ${mine ? `<div style="margin-top:10px;display:flex;gap:6px;">
        <button class="btn btn-sm btn-outline" id="quickD20Btn">🎲 Lancer 1d20</button>
        <button class="btn btn-sm btn-outline" id="quickD100Btn">🎲 1d100</button>
      </div>` : ""}
    `;
    if (!mine) return;
    $("editSheetBtn").onclick = () => openEditSheet(active);
    $("activeSheetBox").querySelectorAll("[data-sheet-cast]").forEach((btn) => {
      btn.onclick = () => window.Heroes.castFromSheet(btn.dataset.sheetCast);
    });
    $("activeSheetBox").querySelectorAll("[data-do]").forEach((btn) => {
      const item = active.inventory[Number(btn.dataset.item)];
      btn.onclick = () => {
        if (btn.dataset.do === "give") return giveItem(active, item, others);
        if (btn.dataset.do === "drop" && !confirm(`Jeter ${item.name} ?`)) return;
        manageItem(active, item.id || item.name, btn.dataset.do);
      };
    });

    $("activeSheetBox").querySelectorAll("[data-roll-stat]").forEach((tile) => {
      tile.onclick = () => {
        const mod = Number(tile.dataset.mod);
        const expr = `1d20${mod >= 0 ? "+" + mod : mod}`;
        doManualRoll(expr, `Test de ${tile.dataset.rollStat}`);
      };
    });

    $("activeSheetBox").querySelectorAll("[data-use-item]").forEach((btn) => {
      btn.onclick = () => {
        sendTextAction(`J'utilise ${btn.dataset.useItem}`, "combat_item", null, btn.dataset.useItem);
      };
    });

    $("quickD20Btn").onclick = () => doManualRoll("1d20", "Jet de d20 libre");
    $("quickD100Btn").onclick = () => doManualRoll("1d100", "Jet de pourcentage");
  }

  // Ajoute ce qui manque sans tout effacer : les jets de dés et les cartes du MJ restent affichés.
  function renderStoryFeed() {
    const feed = $("storyFeed");
    if (state.feedCampaignId !== state.snapshot.campaign.id) {
      feed.innerHTML = "";
      state.streamCards = {};
      state.feedCampaignId = state.snapshot.campaign.id;
    }
    const before = feed.childElementCount;
    for (const m of state.snapshot.messages || []) {
      if (!findCard(m.id)) appendMessageToFeed(m);
    }
    if (feed.childElementCount !== before) scrollFeedToBottom();
  }

  function findCard(messageId) {
    return $("storyFeed").querySelector(`[data-mid="${CSS.escape(messageId)}"]`);
  }

  function appendMessageToFeed(m) {
    const feed = $("storyFeed");
    const known = findCard(m.id);
    if (known) {
      known.querySelector(".msg-text").textContent = m.text || "";
      return known;
    }
    const cls = m.role === "player" ? "msg-player" : m.role === "npc" ? "msg-npc" : "msg-narrator";
    const icon = m.role === "player" ? "🛡️" : m.role === "npc" ? ({ tel_: "📞", son_: "📢" })[String(m.speaker_id).slice(0, 4)] || "🎭" : "📖";
    const card = document.createElement("div");
    card.className = `msg-card ${cls}`;
    card.dataset.mid = m.id;

    const rollsHtml = (m.rolls || []).length ? `<div class="roll-chips">${m.rolls.map(renderRollChip).join("")}</div>` : "";
    const speakBtn =
      m.role !== "player"
        ? `<button class="btn-icon" data-speak-id="${m.id}" title="Écouter / Générer la voix">🔊</button>`
        : "";

    card.innerHTML = `
      <div class="msg-head">
        <div class="msg-speaker">
          ${m.role === "npc" && m.speaker_id
            ? `<button type="button" class="talk-name" data-talk-id="${escapeHtml(m.speaker_id)}" title="Lui parler">${icon} ${escapeHtml(m.speaker_name || m.role)}</button>`
            : `<span>${icon} ${escapeHtml(m.speaker_name || m.role)}</span>`}
          ${m.emotion ? `<span class="msg-emotion">(${escapeHtml(m.emotion)})</span>` : ""}
        </div>
        ${speakBtn}
      </div>
      <div class="msg-text">${escapeHtml(m.text)}</div>
      ${rollsHtml}
    `;

    const who = card.querySelector(".talk-name");
    if (who) {
      who.disabled = !(state.snapshot?.talk_to?.people || []).some((p) => p.id === m.speaker_id);
      who.onclick = () => chooseTalk(m.speaker_id);
    }

    const sb = card.querySelector("[data-speak-id]");
    if (sb) {
      sb.onclick = async () => {
        state.voiceMuted = false;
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
      <div class="section-mini-title" style="margin-bottom:4px;">🎲 Jets et résultats</div>
      ${factsHtml}
      ${rollsHtml}
    `;
    feed.appendChild(card);
    return card;
  }

  function appendGmAssistantCard(evt) {
    if (!evt || !evt.text) return null;
    const feed = $("storyFeed");
    const existing = evt.id ? feed.querySelector(`[data-assistant-id="${CSS.escape(evt.id)}"]`) : null;
    if (existing) existing.remove();

    const isHint = evt.kind === "hint";
    const isQuestion = evt.kind === "question";
    const card = document.createElement("div");
    card.className = `msg-card msg-narrator msg-gm-assistant ${isHint ? "msg-gm-hint" : isQuestion ? "msg-gm-off" : "msg-gm-recap"}`;
    if (evt.id) card.dataset.assistantId = evt.id;

    const icon = isHint ? "💡" : isQuestion ? "💬" : "📖";
    const asked = evt.question
      ? `<div class="off-question">${escapeHtml(evt.asked_by || "Joueur")} demande : « ${escapeHtml(evt.question)} »</div>`
      : "";
    const title = evt.title || (isHint ? "Indice subtil du Maître du Jeu" : "Rétrospective du Maître du Jeu");
    card.innerHTML = `
      <div class="msg-head">
        <div class="msg-speaker">
          <span>${icon} ${escapeHtml(title)}</span>
        </div>
        <button class="btn-icon" data-replay-assistant="1" title="Réécouter le Maître du Jeu">🔊</button>
      </div>
      ${asked}
      <div class="msg-text">${escapeHtml(evt.text)}</div>
    `;
    const btn = card.querySelector("[data-replay-assistant]");
    if (btn) {
      btn.onclick = async () => {
        state.localAudioEnabled = true;
        $("toggleAudioBtn").textContent = "🔊";
        if (evt.audio_url) {
          enqueueVoice({ speaker_id: "narrator", speaker_name: "Maître du Jeu", audio_url: evt.audio_url, text: evt.text });
        } else {
          const narr = state.snapshot?.campaign?.narrator_voice || {};
          await previewVoice(narr.speaker || "narrateur_cinema", narr.style || "", narr.fx || "narrator", evt.text);
        }
      };
    }
    // Nouvelle partie : le briefing présente l'histoire, il passe donc avant la première scène.
    if (evt.mode === "auto" && !feed.querySelector(".msg-player")) feed.prepend(card);
    else feed.appendChild(card);
    if (Array.isArray(evt.suggested_actions) && evt.suggested_actions.length) {
      renderSuggestions(evt.suggested_actions);
    }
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

    document.body.classList.toggle("in-combat", Boolean(combat.active));
    if (!combat.active) {
      if (IS_PLAYER_MODE && mobileCombatBtn.classList.contains("active")) document.querySelector('[data-mtab="story"]').click();
      state.mapBig = false;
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
    const actor = combatants[tIdx];
    // Le joueur dont c'est le tour est parti : on peut agir, son héros se protège tout seul.
    const waiting = actor?.kind === "player" && actor.hp > 0 && !actor.absent && actor.id !== state.selectedPlayerId;
    const skipping = actor?.absent && actor.id !== state.selectedPlayerId;
    const lock = waiting ? "disabled" : "";
    const healOptions = (state.snapshot.players || [])
      .map((p) => `<option value="${p.id}" ${p.id === state.selectedPlayerId ? "selected" : ""}>${escapeHtml(p.name)} (${p.hp}/${p.hp_max} PV)</option>`)
      .join("");

    const marks = window.BattleMap.marks(combatants);
    const rowsHtml = combatants
      .map((c, idx) => {
        const pct = Math.max(0, Math.min(100, Math.round((c.hp / Math.max(1, c.hp_max)) * 100)));
        const hpClass = pct <= 30 ? "low" : pct <= 60 ? "mid" : "";
        const isCurrent = idx === tIdx;
        const icon = c.kind === "player" ? "🛡️" : "👹";
        return `
          <div class="combatant-row ${isCurrent ? "current-turn" : ""} ${!c.alive || c.hp <= 0 ? "dead" : ""}">
            <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;">
              <strong>${isCurrent ? "👉 " : ""}${combat.map ? `<span class="bm-mark ${c.kind === "player" ? "" : "foe"}">${escapeHtml(marks[c.id])}</span>` : icon} ${escapeHtml(c.name)}</strong>
              <span>Init ${c.initiative} · CA ${c.ac}</span>
            </div>
            <div class="hp-bar-wrap"><div class="hp-bar-fill ${hpClass}" style="width:${pct}%"></div></div>
            <div class="pj-meta-row">
              <span>❤️ ${c.hp}/${c.hp_max} PV ${c.defending ? "· 🛡️ Défense (+2 CA)" : ""}</span>
              <span>${c.fled ? "🏃 En fuite" : !c.alive || c.hp <= 0 ? "Vaincu" : c.yielded ? "🏳️ S'est rendu" : c.fleeing ? "😱 Fuit" : c.held_by ? `🔗 Otage de ${escapeHtml(c.held_by)}` : "Actif"}</span>
            </div>
          </div>
        `;
      })
      .join("");

    if (!livingEnemies.some((e) => e.id === state.combatTarget)) state.combatTarget = livingEnemies[0]?.id || null;
    const enemyOptions = livingEnemies
      .map((e) => `<option value="${e.id}" ${e.id === state.combatTarget ? "selected" : ""}>${escapeHtml(e.name)} (${e.hp}/${e.hp_max} PV)</option>`)
      .join("");
    // On a le droit de frapper n'importe qui, même un allié : il est listé à part, jamais choisi d'office.
    const friends = (state.snapshot.players || []).filter((p) => p.id !== state.selectedPlayerId && p.hp > 0);
    if (friends.some((p) => p.id === state.combatFriend)) state.combatTarget = state.combatFriend;
    const friendOptions = friends.length ? `<optgroup label="Frapper un allié">${friends
      .map((p) => `<option value="${p.id}" ${p.id === state.combatFriend ? "selected" : ""}>${escapeHtml(p.name)}</option>`).join("")}</optgroup>` : "";
    const weapons = (getSelectedPlayer()?.inventory || []).filter((i) => i.kind === "weapon")
      .sort((a, b) => !!b.equipped - !!a.equipped);
    const weaponOptions = weapons.map((w) => `<option ${w.name === state.combatWeapon ? "selected" : ""}>${escapeHtml(w.name)}</option>`).join("");
    const canMove = actor?.kind === "player" && actor.hp > 0 && !waiting && !skipping;
    const steps = Number(combat.map?.steps_left || 0);

    $("combatPanelContent").innerHTML = `
      <div class="combat-header-box">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>⚔️ COMBAT — Round ${combat.round || 1}</strong>
          <button class="btn btn-sm btn-danger gm-only" id="endCombatBtn">Terminer</button>
        </div>
        <div class="muted" style="margin-top:3px;">${escapeHtml(combat.reason || "")}</div>
      </div>

      ${combat.map ? `<div class="battle-map ${state.mapBig ? "big" : ""}" id="battleMap">
        <div class="battle-map-bar">
          <span class="muted">${canMove ? `👣 ${escapeHtml(actor.name)} : ${String(steps * 1.5).replace(".", ",")} m à parcourir` : waiting ? `⏳ Tour de ${escapeHtml(actor.name)}` : skipping ? `💤 ${escapeHtml(actor.name)} n'est pas là : agissez à sa place dans l'ordre` : "Les ennemis jouent"}</span>
          <button class="btn btn-sm btn-outline" id="btnMapBig">${state.mapBig ? "✖ Réduire" : "🔍 Agrandir"}</button>
        </div>
        <div class="battle-map-canvas" id="battleMapCanvas"></div>
        ${state.mapBig && canMove ? `<div class="battle-map-actions">
          <button class="btn btn-gold" data-map-act="btnCombatAttack">⚔️ Attaquer ${escapeHtml([...livingEnemies, ...friends].find((e) => e.id === state.combatTarget)?.name || "")}</button>
          <button class="btn btn-outline" data-map-act="btnCombatDefend">🛡️ Se défendre (fin du tour)</button>
        </div>` : ""}
      </div>` : ""}

      ${rowsHtml}

      <div class="section-mini-title" style="margin-top:12px;">${waiting ? `⏳ C'est à ${escapeHtml(actor.name)} d'agir` : "Actions rapides de combat"}</div>
      <select id="combatTargetSelect" style="width:100%;margin-bottom:6px;">${enemyOptions}${friendOptions}</select>
      ${weapons.length > 1 ? `<select id="combatWeaponSelect" aria-label="Arme" style="width:100%;margin-bottom:6px;">${weaponOptions}</select>` : ""}
      <div class="combat-actions-box">
        <button class="btn btn-gold btn-sm" id="btnCombatAttack" ${lock}>⚔️ Attaquer</button>
        <button class="btn btn-outline btn-sm" id="btnCombatDefend" ${lock}>🛡️ Se défendre</button>
        <button class="btn btn-outline btn-sm" id="btnCombatHeal" ${lock}>${window.Heroes.words().potion}</button>
        <button class="btn btn-danger btn-sm" id="btnCombatFlee" ${lock}>🏃 Fuir</button>
      </div>
      ${window.Heroes.combatButtons(waiting)}
      <label class="muted" style="display:block;margin-top:6px;">${window.Heroes.words().remedy}
        <select id="healTargetSelect">${healOptions}</select>
      </label>
      <div class="muted" style="margin-top:8px;font-size:11.5px;">
        Touchez une case bleue pour bouger, puis agissez : l'action termine le tour. Une case vaut 1,5 m.
        Vous pouvez aussi tout dire au micro (« je recule », « j'attaque Vrik »).
      </div>
    `;

    window.Heroes.bindCombat(
      $("combatPanelContent"),
      () => livingEnemies.find((e) => e.id === $("combatTargetSelect").value),
      () => state.snapshot.players.find((p) => p.id === $("healTargetSelect").value),
    );
    if (combat.map) {
      $("btnMapBig").onclick = () => {
        state.mapBig = !state.mapBig;
        renderCombatPanel();
      };
      document.querySelectorAll("[data-map-act]").forEach((btn) => {
        btn.onclick = () => {
          $(btn.dataset.mapAct).click();
          state.mapBig = false; // Le récit du MJ se lit derrière la carte.
          renderCombatPanel();
        };
      });
      window.BattleMap.render($("battleMapCanvas"), combat, {
        canMove,
        targetId: state.combatTarget,
        big: state.mapBig,
        onTarget: (id) => {
          state.combatTarget = id;
          state.combatFriend = null;
          renderCombatPanel();
        },
        onMove: (x, y) =>
          api(`/api/campaigns/${state.campaignId}/combat/move`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ player_id: actor.id, x, y }),
          }).catch((err) => toast(err.message)),
      });
    }
    $("combatTargetSelect").onchange = (ev) => {
      state.combatTarget = ev.target.value;
      state.combatFriend = friends.some((p) => p.id === ev.target.value) ? ev.target.value : null;
      renderCombatPanel();
    };
    if ($("combatWeaponSelect")) $("combatWeaponSelect").onchange = (ev) => (state.combatWeapon = ev.target.value);
    $("endCombatBtn").onclick = () =>
      api(`/api/campaigns/${state.campaignId}/combat/end`, { method: "POST" }).catch((err) => toast(err.message));
    $("btnCombatAttack").onclick = () => {
      const tid = $("combatTargetSelect")?.value;
      const tname = [...livingEnemies, ...friends].find((e) => e.id === tid)?.name || "l'ennemi";
      state.combatFriend = null; // Un coup sur un allié ne se répète pas par inadvertance.
      const weapon = $("combatWeaponSelect")?.value || null;
      sendTextAction(`J'attaque ${tname}${weapon ? ` avec ${weapon}` : ""} !`, "combat_attack", tid, weapon);
    };
    $("btnCombatDefend").onclick = () => sendTextAction("J'adopte une posture défensive !", "combat_defend");
    $("btnCombatHeal").onclick = () => {
      const target = state.snapshot.players.find((p) => p.id === $("healTargetSelect").value);
      const self = !target || target.id === state.selectedPlayerId;
      sendTextAction(self ? window.Heroes.words().drink : `${window.Heroes.words().give} ${target.name} !`,
                     "combat_item", target?.id || null, window.Heroes.words().item);
    };
    $("btnCombatFlee").onclick = () => sendTextAction("Je tente de rompre le combat et de fuir !", "combat_flee");
  }

  function renderDirectorPanel() {
    const dir = state.snapshot?.director || {};
    const showAll = !!state.showGmSpoilers;
    const srcLabel = dir.source_scenario || "Directeur d'Histoire actif";
    if ($("directorSourceBadge")) {
      $("directorSourceBadge").textContent = srcLabel;
    }

    // 1. Horloges de Menace
    const allClocks = dir.clocks || [];
    const visibleClocks = allClocks.filter((c) => showAll || !c.hidden || c.status === "triggered");
    const hiddenCount = allClocks.length - visibleClocks.length;
    const clocksHtml = visibleClocks
      .map((c) => {
        const segs = Array.from({ length: c.segments_max || 4 }, (_, i) =>
          `<div class="clock-seg ${i < (c.segments_filled || 0) ? "filled" : ""}"></div>`
        ).join("");
        const stPill =
          c.status === "triggered"
            ? '<span class="pill err">Déclenchée</span>'
            : c.status === "stopped"
            ? '<span class="pill ok">Neutralisée</span>'
            : c.hidden
            ? '<span class="pill warn">Cachée (MJ)</span>'
            : `<span class="pill warn">${c.segments_filled}/${c.segments_max}</span>`;
        const gmControls =
          showAll && c.status === "active" && !c.advance_on?.includes("exposure")
            ? `<div style="margin-top:6px;display:flex;gap:6px;">
                 <button class="btn btn-sm btn-outline" data-tick-clock="${c.id}" data-delta="1">+1 Segment</button>
                 <button class="btn btn-sm btn-outline" data-tick-clock="${c.id}" data-delta="-1">-1</button>
               </div>`
            : "";
        return `
          <div class="clock-card ${escapeHtml(c.status)}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong>⏳ ${escapeHtml(c.title)}</strong>
              ${stPill}
            </div>
            <div class="clock-segments">${segs}</div>
            <div class="pj-sub">${escapeHtml(c.description || "")}</div>
            ${showAll && c.trigger_event ? `<div class="gm-secret-box"><strong>Déclenchement :</strong> ${escapeHtml(c.trigger_event)}</div>` : ""}
            ${gmControls}
          </div>
        `;
      })
      .join("");
    const hiddenHint = hiddenCount > 0 ? `<div class="pj-sub" style="margin-bottom:6px;">🕯️ ${hiddenCount} horloge(s) secrète(s) tournent en coulisses...</div>` : "";
    $("directorClocksContent").innerHTML =
      clocksHtml + hiddenHint || '<div class="muted">Aucune horloge de menace sur cette campagne.</div>';

    $("directorClocksContent").querySelectorAll("[data-tick-clock]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/campaigns/${state.campaignId}/director/clocks/${btn.dataset.tickClock}/tick`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ delta: Number(btn.dataset.delta || 1), reason: "ajustement MJ" }),
          });
        } catch (err) {
          toast(`Erreur horloge : ${err.message}`);
        }
      };
    });

    // 2. Indices & Flags
    const cluesFound = dir.clues_found || [];
    const flags = dir.flags || [];
    const cluesHtml = cluesFound
      .map(
        (c) => `
        <div class="clue-item">
          <div>🔎 <strong>${escapeHtml(c.text)}</strong></div>
          <div class="pj-sub">${escapeHtml(c.node_title || "")}</div>
        </div>
      `
      )
      .join("");
    const flagsHtml = flags.length
      ? `<div class="flag-pills">${flags.map((f) => `<span class="pill ok">🏷️ ${escapeHtml(f.label || f.flag_key)}</span>`).join("")}</div>`
      : "";
    $("directorCluesContent").innerHTML = `
      <div class="pj-sub" style="margin-bottom:6px;">Indices découverts : ${cluesFound.length} / ${dir.clues_total || 0}</div>
      <div class="clue-chip-list">${cluesHtml || '<div class="muted">Aucun indice formel découvert pour le moment.</div>'}</div>
      ${flagsHtml}
    `;

    // 3. Graphe de Nœuds
    const nodes = dir.nodes || [];
    const visibleNodes = nodes.filter((n) => showAll || ["active", "resolved"].includes(n.status));
    // Le nom d'une étape à venir raconte déjà ce qui va s'y passer.
    const nodeTitle = (n) => (showAll || n.status === "resolved" ? n.title : "Étape en cours");
    const statusLabels = { active: "En cours", available: "Ouvert", resolved: "Résolu", locked: "Verrouillé" };
    const statusCls = { active: "warn", available: "", resolved: "ok", locked: "err" };
    $("directorNodesContent").innerHTML =
      visibleNodes
        .map((n) => {
          const unfoundClues = (n.clues || []).filter((c) => !c.found);
          const gmBlock = showAll
            ? `
              <div class="gm-secret-box">
                <div>${escapeHtml(n.summary || "")}</div>
                ${n.gm_notes ? `<div style="margin-top:4px;"><strong>Note MJ :</strong> ${escapeHtml(n.gm_notes)}</div>` : ""}
                ${
                  unfoundClues.length
                    ? `<div style="margin-top:4px;"><strong>Indices cachés :</strong> ${unfoundClues.map((c) => escapeHtml(c.text)).join(" · ")}</div>`
                    : ""
                }
              </div>
            `
            : "";
          return `
            <div class="node-card ${escapeHtml(n.status)}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                <strong>${n.status === "active" ? "▶ " : n.status === "resolved" ? "✓ " : ""}${escapeHtml(nodeTitle(n))}</strong>
                <span class="pill ${statusCls[n.status] || ""}">${statusLabels[n.status] || n.status}</span>
              </div>
              ${gmBlock}
              ${!IS_PLAYER_MODE && n.status === "active" && n.location_id === state.snapshot.current_location?.id
                ? `<button class="btn btn-sm btn-outline" data-confirm-node="${escapeHtml(n.id)}">Confirmer la résolution</button>` : ""}
            </div>
          `;
        })
        .join("") || '<div class="muted">Aucun nœud d\'histoire configuré.</div>';
    $("directorNodesContent").querySelectorAll("[data-confirm-node]").forEach(btn => {
      btn.onclick = async () => {
        const node = nodes.find(n => n.id === btn.dataset.confirmNode);
        if (!confirm("Cette étape est-elle terminée dans le récit ?\n" + nodeTitle(node) +
                     "\nLa validation enregistrera ses conséquences dans la partie.")) return;
        try {
          btn.disabled = true;
          const result = await api(`/api/campaigns/${state.campaignId}/director/nodes/${node.id}/confirm`,
                                   {method: "POST"});
          state.snapshot = result.state;
          renderAll();
        } catch (err) {
          btn.disabled = false;
          toast(err.message);
        }
      };
    });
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
    const voiceGroupLabel = (v) => {
      const id = v.id || "";
      if (id.startsWith("narr")) return "🎙️ Narrateurs";
      if (v.species === "nain") return "🪓 Nains & Brutes";
      if (v.species === "elfe") return "✨ Elfes & Distingués";
      if (["orque", "gobelin", "skaven", "monstre", "mort_vivant"].includes(v.species)) return "👹 Créatures & Sombres";
      if (v.species === "androide") return "🤖 IA & Androïdes";
      if ((v.universes || []).includes("cyberpunk") && !(v.universes || []).includes("medieval")) return "🌃 Cyberpunk & Sci-Fi";
      if ((v.universes || []).includes("cthulhu") && !(v.universes || []).includes("medieval")) return "🕯️ Cthulhu & Cosmopolite";
      if ((v.universes || []).includes("warhammer") && !(v.universes || []).includes("cthulhu")) return "⚔️ Warhammer & Dark Fantasy";
      return "🏰 Médiéval, Fantasy & Universel";
    };
    const spOpts = (sel) => {
      const active = resolveSp(sel);
      if (speakers.length <= 25) {
        return speakers.map((v) => `<option value="${v.id}" ${v.id === active ? "selected" : ""}>${escapeHtml(v.label)}</option>`).join("");
      }
      const groups = new Map();
      for (const v of speakers) {
        const g = voiceGroupLabel(v);
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g).push(v);
      }
      return Array.from(groups.entries())
        .map(
          ([g, list]) =>
            `<optgroup label="${escapeHtml(g)} (${list.length})">` +
            list.map((v) => `<option value="${v.id}" ${v.id === active ? "selected" : ""}>${escapeHtml(v.label)}</option>`).join("") +
            `</optgroup>`
        )
        .join("");
    };
    // Une voix absente de la liste s'affiche telle quelle, au lieu de passer pour la première de la liste.
    const missingOpt = (sel) => (speakers.some((v) => v.id === sel || v.id === LEGACY_MAP[sel])
      ? "" : `<option value="${escapeHtml(sel)}" selected>${escapeHtml(sel)}</option>`);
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
        <select id="narrSpeakerSel" aria-label="Voix du Maître du Jeu">${spOpts(narr.speaker)}${missingOpt(narr.speaker)}</select>
        <select id="narrFxSel" aria-label="Effet sur la voix du Maître du Jeu">${fxOpts(narr.fx || "narrator")}</select>
      </div>
    `;
    const saveNarr = async () => {
      try { await api(`/api/campaigns/${state.campaignId}/narrator-voice`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice_speaker: $("narrSpeakerSel").value,
          voice_style: narr.style || "Voix cinématique de narrateur en français",
          voice_fx: $("narrFxSel").value,
        }),
      }); } catch (err) { return toast(err.message); }
      toast("Voix du Narrateur mise à jour !");
    };
    $("narrSpeakerSel").onchange = saveNarr;
    $("narrFxSel").onchange = saveNarr;
    $("previewNarratorBtn").onclick = () =>
      previewVoice($("narrSpeakerSel").value, narr.style, $("narrFxSel").value, "L'obscurité s'étend sur les terres anciennes, et votre destin bascule.");

    const presentIds = new Set((state.snapshot?.present_npcs || []).map((n) => n.id));
    const npcs = (state.snapshot?.npcs || [])
      .filter((n) => state.showGmSpoilers || n.met_by_party || (presentIds.has(n.id) && (n.title ?? n.role) === n.role))
      .sort((a, b) => Number(presentIds.has(b.id)) - Number(presentIds.has(a.id)));

    $("npcListContent").innerHTML = npcs
      .map((n) => {
        const inScene = presentIds.has(n.id);
        const relPct = Math.round(((Number(n.relation) + 100) / 200) * 100);
        const secretBadge = n.secret_revealed ? ' <span class="pill ok">🗝️ Secret percé</span>' : "";
        const gmNpcBox = state.showGmSpoilers
          ? `<div class="gm-secret-box">
               <div><strong>Combat :</strong> ${Number(n.hp)}/${Number(n.hp_max)} PV, CA ${Number(n.ac)}, attaque +${Number(n.attack_bonus)}, dégâts ${escapeHtml(n.damage_dice)}</div>
               ${(n.inventory || []).length || n.gold ? `<div><strong>Porte :</strong> ${escapeHtml([...(n.inventory || []).map((i) => i.name), ...(n.gold ? [`${n.gold} ${window.Heroes.words().coin}`] : [])].join(", "))}</div>` : ""}
               ${n.motivations ? `<div><strong>Veut :</strong> ${escapeHtml(n.motivations)}</div>` : ""}
               ${n.knows ? `<div><strong>Sait :</strong> ${escapeHtml(n.knows)}</div>` : ""}
               ${n.secrets ? `<div><strong>Cache :</strong> ${escapeHtml(n.secrets)}</div>` : ""}
               ${n.crack_condition ? `<div><strong>Craquage :</strong> ${escapeHtml(n.crack_condition)}</div>` : ""}
             </div>`
          : "";
        return `
          <div class="npc-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <div>
                <strong>${escapeHtml(n.name)}</strong> ${inScene ? '<span class="pill ok">Ici</span>' : ""}${secretBadge}
                <div class="pj-sub">${escapeHtml(state.showGmSpoilers ? n.role : n.title ?? n.role)} · ${escapeHtml(n.mood)}</div>
              </div>
              ${inScene ? `<button class="btn btn-sm btn-outline" data-talk="${escapeHtml(n.id)}" title="Adresser une réplique à ce PNJ">Parler</button>` : ""}
              <button class="btn-icon" data-preview-npc="${n.id}" title="Écouter la voix de ${escapeHtml(n.name)}">🔊</button>
            </div>
            <div class="rel-bar"><div class="rel-fill" style="width:${relPct}%"></div></div>
            <div class="pj-meta-row">
              <span>Relation : ${n.relation > 0 ? "+" : ""}${n.relation} (${escapeHtml(n.relation_label)})</span>
              <span>Voix : ${escapeHtml(n.voice_speaker)}</span>
            </div>
            ${(() => {
              const vObj = speakers.find((x) => x.id === resolveSp(n.voice_speaker));
              if (!vObj || !vObj.physical_archetype) return "";
              const metaTag = [vObj.species, vObj.accent].filter(Boolean).join(" · ");
              return `<div class="pj-sub" style="margin-top:3px;">🎙️ ${escapeHtml(metaTag)} — ${escapeHtml(vObj.physical_archetype)}</div>`;
            })()}
            ${gmNpcBox}
            <div class="voice-mini-controls gm-only">
              <select data-npc-sp="${n.id}">${spOpts(n.voice_speaker)}</select>
              <select data-npc-fx="${n.id}">${fxOpts(n.voice_fx || "none")}</select>
            </div>
            <div class="gm-only" style="margin-top:6px;display:flex;align-items:center;justify-content:space-between;gap:6px;">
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

    $("npcListContent").querySelectorAll("[data-talk]").forEach(btn => {
      btn.onclick = () => {
        const npc = npcs.find(n => n.id === btn.dataset.talk);
        const input = $("actionInput");
        input.value = `@${npc.name} : ` + input.value.replace(/^@[^:]+:\s*/, "");
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
        toast("Dialogue avec " + npc.name + " · La réplique reste visible à la table.");
      };
    });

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
    const questLabels = { active: "En cours", completed: "Accomplie", failed: "Échouée" };
    $("questsListContent").innerHTML =
      quests
        .map(
          (q) => `
        <div class="quest-card">
          <div style="display:flex;justify-content:space-between;">
            <strong>${escapeHtml(q.title)}</strong>
            <span class="pill ${q.status === "completed" ? "ok" : "warn"}">${escapeHtml(questLabels[q.status] || q.status)}</span>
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
    const onMap = new Set((state.snapshot?.atlas?.places || []).map((p) => p.id));
    $("locationsListContent").innerHTML = (state.snapshot?.locations || [])
      .filter((l) => l.discovered && onMap.has(l.id))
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

  async function sendTextAction(text, actionType = "narrative", targetId = null, itemName = null, hero = null) {
    const clean = (text || "").trim();
    if (!clean || !state.campaignId || !heroReady()) return;
    const p = hero || getSelectedPlayer();
    // Un bouton d'action n'efface pas la phrase que le joueur est en train de relire.
    if (!dictation.open) $("actionInput").value = "";
    dictation.grow();
    $("sendActionBtn").disabled = $("sendQuestionBtn").disabled = true;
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
      return err;
    } finally {
      $("sendActionBtn").disabled = $("sendQuestionBtn").disabled = false;
    }
  }

  async function doManualRoll(expr, label) {
    if (!heroReady()) return;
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
    const dialog = $("travelDialog");
    const campaign = state.campaignId;
    const place = [...state.snapshot.locations, ...(state.snapshot.atlas?.places || [])].find(l => l.id === locId);
    $("travelTitle").textContent = "Voyager vers " + (place?.name || "la destination");
    $("travelMinutes").value = 0;
    dialog.returnValue = "";
    dialog.showModal();
    await new Promise(resolve => dialog.addEventListener("close", resolve, {once:true}));
    if (dialog.returnValue !== "go" || state.campaignId !== campaign) return;
    try {
      await api(`/api/campaigns/${state.campaignId}/move`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ location_id: locId, elapsed_minutes: $("travelMinutes").valueAsNumber }),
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
        previewAudio?.pause();
        state.voiceMuted = false;
        const a = previewAudio = new Audio(res.audio_url);
        const clear = () => {
          if (previewAudio === a) previewAudio = null;
          updateSceneAudio();
        };
        a.onended = a.onerror = clear;
        updateSceneAudio();
        try { await a.play(); } catch (err) { clear(); throw err; }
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

  // Écoute trois secondes et dit clairement si le micro capte quelque chose.
  async function testMic() {
    const out = $("testMicResult");
    out.textContent = "Autorisez le micro si le téléphone le demande...";
    try {
      const stream = await ensureMicStream();
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      await ctx.resume();
      const analyser = ctx.createAnalyser();
      ctx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Uint8Array(analyser.fftSize);
      let peak = 0;
      out.textContent = "Dites quelques mots...";
      for (let i = 0; i < 30; i++) {
        await new Promise((resolve) => setTimeout(resolve, 100));
        analyser.getByteTimeDomainData(buf);
        for (const v of buf) peak = Math.max(peak, Math.abs(v - 128) / 128);
      }
      ctx.close();
      out.textContent = peak > 0.05
        ? "✅ Micro prêt, je vous entends."
        : "⚠️ Micro autorisé, mais je n'entends rien. Rapprochez-vous ou vérifiez les réglages du téléphone.";
    } catch (err) {
      out.textContent = err.name === "NotAllowedError"
        ? "❌ Micro refusé. Autorisez-le dans les réglages du site, puis rechargez la page."
        : `❌ ${err.message}`;
    }
  }

  // Un écran qui s'éteint coupe le micro et la liaison.
  async function keepScreenOn() {
    if (!IS_PLAYER_MODE || !navigator.wakeLock || document.visibilityState !== "visible") return;
    if (state.wakeLock && !state.wakeLock.released) return;
    state.wakeLock = await navigator.wakeLock.request("screen").catch(() => null);
  }

  const dictation = bindDictation({
    state, getSelectedPlayer, toast, api, isPhone: () => IS_PLAYER_MODE,
    send: (text, { type, hero }) => sendTextAction(text, type, null, null, hero),
  });

  const atlas = window.Atlas.bind({ state, api, toast, travel: (id) => moveLocation(id) });
  const encounters = window.Encounters.bind({ state });

  const MIC_BUTTONS = {
    narrative: { btn: "micBtn", label: "micLabel", idle: "Maintenir : action" },
    ooc: { btn: "offMicBtn", label: "offMicLabel", idle: "Maintenir : question" },
  };

  // actionType : "narrative" (le héros agit) ou "ooc" (question au MJ hors jeu).
  async function startRecording(actionType = "narrative") {
    if (state.feedbackBusy || state.isRecording || state.micStarting || dictation.open || !heroReady()) return;
    state.micStarting = true;
    const firstTime = !state.activeStream;
    const mic = MIC_BUTTONS[actionType];
    try {
      const stream = await ensureMicStream();
      // Bouton déjà relâché pendant la demande d'autorisation : ne rien enregistrer.
      if (!state.handsFree && !state.micHeld) {
        if (firstTime) toast("🎙️ Micro autorisé. Maintenez le bouton pendant que vous parlez.");
        return;
      }
      if (!state.handsFree) silenceGm();
      const mime = pickAudioMime();
      const mr = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      state.recordedChunks = [];
      state.mediaRecorder = mr;
      state.isRecording = true;
      updateSceneAudio();

      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) state.recordedChunks.push(e.data);
      };
      // Mains-libres : personne n'a le téléphone en main pour valider, la phrase part toute seule.
      const direct = state.handsFree;
      mr.onstop = () => uploadRecordedVoice(mime, actionType, direct);

      mr.start(150);
      $(mic.btn).classList.add("recording");
      $(mic.label).textContent = "À l'écoute... (relâchez)";

      const p = getSelectedPlayer();
      if (state.ws && state.ws.readyState === 1) {
        state.ws.send(JSON.stringify({ type: "speaking", player_name: p?.name || "Joueur", active: true, cut_voice: !state.handsFree }));
      } else if (state.events && !state.handsFree) {
        api(`/api/campaigns/${state.campaignId}/voice/stop`, { method: "POST" }).catch(() => {});
      }
    } catch (err) {
      toast(err.message || "Accès micro refusé.");
    } finally {
      state.micStarting = false;
    }
  }

  function stopRecording() {
    if (!state.isRecording) return;
    state.isRecording = false;
    if (state.ws?.readyState === 1) {
      state.ws.send(JSON.stringify({ type: "speaking", player_name: getSelectedPlayer()?.name || "Joueur", active: false }));
    }
    updateSceneAudio();
    for (const mic of Object.values(MIC_BUTTONS)) {
      $(mic.btn).classList.remove("recording");
      $(mic.label).textContent = mic.idle;
    }
    if (state.mediaRecorder && state.mediaRecorder.state !== "inactive") {
      state.mediaRecorder.stop();
    }
  }

  async function uploadRecordedVoice(mime, actionType, direct) {
    const blob = new Blob(state.recordedChunks, { type: mime || "audio/webm" });
    state.recordedChunks = [];
    if (blob.size < 900) return;

    const ext = (mime || "").includes("mp4") ? "m4a" : (mime || "").includes("ogg") ? "ogg" : "webm";
    const p = getSelectedPlayer();
    const form = new FormData();
    form.append("audio", blob, `voice.${ext}`);
    form.append("player_id", p?.id || "");
    form.append("player_name", p?.name || "Joueur");
    form.append("action_type", actionType);
    if (!direct) return dictation.transcribe(form, actionType);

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
    updateSceneAudio();
    if (!enabled) {
      if (state.vadRaf) cancelAnimationFrame(state.vadRaf);
      state.vadCtx?.close().catch(() => {});
      state.vadCtx = null;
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

        // Ne pas s'auto-enregistrer pendant que le MJ / un PNJ parle (WAV, streaming PCM16, preview ou synthèse navigateur + marge d'écho 180ms)
        const pcmStillPlaying =
          state.pcmActiveSources.size > 0 ||
          (state.pcmAudioCtx && state.pcmNextTime > state.pcmAudioCtx.currentTime - 0.18);
        const browserSpeaking = "speechSynthesis" in window && window.speechSynthesis.speaking;
        const tableSpeaking = now < state.tableVoiceUntil + 400;
        const gmSpeakingNow = state.audioPlaying || pcmStillPlaying || !!previewAudio || browserSpeaking || tableSpeaking;
        // Le MJ répond à un autre joueur : envoyer ce qui a été dit, sans enregistrer sa voix à lui.
        if (tableSpeaking && state.isRecording) stopRecording();
        if (!state.feedbackBusy && !gmSpeakingNow) {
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
      updateSceneAudio();
      toast(err.message);
    }
  }

  // ===================== SYSTEM INFO, CAMPAGNES & MODALES =====================

  // Panne ou lenteur du MJ : le bandeau reste affiché jusqu'à ce que ce soit réglé ou fermé.
  function showModelAlert(text, blocking) {
    $("modelAlertText").textContent = text ? (blocking ? "⛔ " : "⚠️ ") + text : "";
    $("modelAlert").classList.toggle("slow", !blocking);
    $("modelAlertRetry").classList.toggle("hidden", !blocking);
    $("modelAlert").classList.toggle("hidden", !text);
    state.modelAlert = text || "";
  }

  async function refreshSystemInfo() {
    try {
      const info = await api("/api/system/info");
      state.system = info;
      window.Heroes.setRules(info.rules, info.rules_cyber, info.rules_rats);
      $("memoryMode").textContent = "Dernière recherche mémoire du serveur · " + (info.memory_mode || "en attente");

      const pOl = $("pillOllama");
      const llm = info.llm || {};
      const shortName = (llm.active_model || "Qwen 4").replace(/-UD-/gi, " ").slice(0, 22);
      pOl.textContent =
        llm.state === "ready"
          ? `MJ: ${shortName} ✓`
          : llm.state === "loading"
          ? "MJ: Chargement..."
          : llm.state === "error"
          ? "MJ: En panne"
          : `MJ: ${shortName} (à la demande)`;
      pOl.className = "pill " + (llm.state === "ready" ? "ok" : llm.state === "error" ? "err" : "warn");
      // Une page ouverte après la panne doit la voir aussi. Une alerte fermée à la main ne revient pas toute seule.
      const trouble = llm.state === "error" ? llm.error : llm.notice || "";
      if (trouble !== (state.modelAlert || "")) showModelAlert(trouble, llm.state === "error");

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
        const lowVram = info.gpu.free_vram_gb < 0.3;
        const lowRam = info.ram?.free_gb != null && info.ram.free_gb < 1.5;
        if (info.ram?.total_gb) pGpu.textContent += ` · RAM libre ${info.ram.free_gb} Go`;
        pGpu.className = "pill " + (lowVram || lowRam ? "err" : "ok");
        pGpu.title = lowVram || lowRam ? "Mémoire saturée : le MJ sera très lent." : "Mémoire suffisante.";
        if ((lowVram || lowRam) && !state.memoryWarned && !IS_PLAYER_MODE) {
          toast(`⚠️ ${lowVram ? "Carte graphique" : "RAM"} saturée : le MJ va ralentir. Fermez Chrome, les jeux ou le fond d'écran animé.`);
        }
        state.memoryWarned = lowVram || lowRam;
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
      // … sauf pendant qu'on les modifie : ce rafraîchissement automatique effacerait la saisie.
      if ($("settingsModal").classList.contains("hidden")) populateSettingsModal(info);
      return true;
    } catch (err) {
      if (err.status === 401) {
        $("locName").textContent = "Accès à la table refusé";
        $("locAtmo").textContent = err.message;
        setGmStatus("busy", "Scannez de nouveau le QR code de la table");
      }
      return false;
    }
  }

  function updateSelectedVoiceArchetypeInfo() {
    const sel = $("testVoiceSpeaker")?.value;
    const box = $("testVoiceArchetypeInfo");
    if (!box) return;
    const pool = state.voiceCatalog.length ? state.voiceCatalog : state.system?.voice_speakers || [];
    const v = pool.find((x) => x.id === sel);
    if (!v) {
      box.textContent = "";
      return;
    }
    const lockTxt = v.locked ? "🔒 Verrouillée (.npz)" : "⏳ À générer";
    const f0Txt = v.f0_measured ? ` · F0 ${v.f0_measured} Hz` : "";
    box.textContent = `${lockTxt}${f0Txt} · ${v.species || "humain"} · accent: ${v.accent || "neutre"} — ${v.physical_archetype || v.archetype || ""}`;
    if ($("testVoiceFx") && v.default_fx) $("testVoiceFx").value = v.default_fx;
  }

  function populateSettingsModal(info) {
    const ggufs = info.llm?.gguf_models || [];
    const bits = (name) => {
      const n = /(?:^|[-_])I?Q(\d)(?:_|$)/i.exec(name)?.[1];
      return n ? `${n} bits, ` : "";
    };
    if ($("setLlamaModel")) {
      $("setLlamaModel").innerHTML = ggufs.length
        ? ggufs
            .map(
              (g) =>
                `<option value="${escapeHtml(g.path)}" ${
                  g.path === (info.llm?.llama_model_path || info.settings.llama_model_path) ? "selected" : ""
                }>${escapeHtml(g.name)} (${bits(g.name)}${g.size_gb} Go)</option>`
            )
            .join("")
        : `<option value="">Qwen 4 introuvable dans data/models/</option>`;
    }
    $("setTtsEngine").value = info.settings.tts_engine;
    $("setSttModel").value = info.settings.stt_model;
    $("setAudioBroadcast").value = info.settings.audio_broadcast_mode;
    $("setThink").value = String(info.settings.llm_think_tokens ?? 150);
    $("setUnderstand").value = info.settings.gm_understand === false ? "0" : "1";
    $("setSeverity").value = info.settings.severity || "normale";
    $("setTtsEnabled").checked = !!info.settings.tts_enabled;
    $("setLanEnabled").checked = info.lan_enabled !== false;

    $("testVoiceSpeaker").innerHTML = info.voice_speakers
      .map((v) => `<option value="${v.id}">${escapeHtml(v.label)}</option>`)
      .join("");
    $("testVoiceFx").innerHTML = Object.entries(info.voice_fx_presets)
      .map(([k, v]) => `<option value="${k}">${escapeHtml(v.label)}</option>`)
      .join("");
    updateSelectedVoiceArchetypeInfo();

    // Archétypes PJ
    $("templateGrid").innerHTML = (info.player_templates || [])
      .map((t) => `<button type="button" class="chip" data-tpl="${t.id}">${escapeHtml(t.label)}</button>`)
      .join("");
    $("templateGrid").querySelectorAll("[data-tpl]").forEach((btn) => {
      btn.onclick = () => {
        const tpl = info.player_templates.find((x) => x.id === btn.dataset.tpl);
        if (!tpl) return;
        $("pjTemplateId").value = tpl.id;
        $("pjColorInput").value = tpl.avatar_color;
        setSkills(tpl.proficient_skills);
        $("pjNameInput").value = tpl.name;
        $("pjArchInput").value = tpl.archetype;
        $("pjRaceInput").value = tpl.race;
        $("pjHpInput").value = tpl.hp_max;
        $("pjAcInput").value = tpl.ac;
        $("pjBackstoryInput").value = tpl.backstory;
        for (const k of ["FOR", "DEX", "CON", "INT", "SAG", "CHA"]) {
          $(`stat${k}`).value = tpl.stats[k];
        }
        showBudget();
      };
    });
  }

  async function loadCampaignsAndOpen(preferredId = "") {
    const res = await api("/api/campaigns");
    state.campaigns = res.campaigns || [];
    $("campaignSelect").innerHTML = state.campaigns
      .map((c) => `<option value="${c.id}">${escapeHtml(c.title)} (${escapeHtml(c.genre)})${c.message_count != null ? ` · ${c.message_count} messages` : ""}</option>`)
      .join("");

    const targetId =
      (preferredId && state.campaigns.some((c) => c.id === preferredId) ? preferredId : "") ||
      state.campaigns[0]?.id;
    if (targetId) {
      await openCampaign(targetId);
    }
  }

  async function requestGmRecap(mode = "manual") {
    if (!state.campaignId) return;
    const btn = $("gmRecapBtn");
    if (btn && mode === "manual") btn.disabled = true;
    try {
      const targetCamp = state.campaignId;
      const res = await api(`/api/campaigns/${encodeURIComponent(targetCamp)}/gm-recap?mode=${encodeURIComponent(mode)}`, {
        method: "POST",
      });
      if (state.campaignId === targetCamp && res?.id) {
        const card = $("storyFeed")?.querySelector(`[data-assistant-id="${CSS.escape(res.id)}"]`);
        if (!card) appendGmAssistantCard(res);
      }
    } catch (err) {
      if (mode === "manual") toast(`Erreur résumé MJ : ${err.message}`);
    } finally {
      if (btn && mode === "manual") btn.disabled = false;
    }
  }

  async function requestGmHint() {
    if (!state.campaignId) return;
    const btn = $("gmHintBtn");
    if (btn) btn.disabled = true;
    try {
      await api(`/api/campaigns/${encodeURIComponent(state.campaignId)}/gm-hint`, {
        method: "POST",
      });
    } catch (err) {
      toast(`Erreur indice MJ : ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function openCampaign(campaignId) {
    if (state.campaignId !== campaignId) feedback.display(false);
    if (state.campaignId !== campaignId || !state.snapshot?.messages?.length) renderSuggestions([]);
    state.campaignId = campaignId;
    $("campaignSelect").value = campaignId;
    const roleParam = IS_PLAYER_MODE ? "?role=player" : "";
    state.snapshot = await api(`/api/campaigns/${campaignId}${roleParam}`);
    if (IS_PLAYER_MODE) {
      state.selectedPlayerId = (await api(`/api/campaigns/${campaignId}/me`)).player_id;
      state.viewedPlayerId = "";
    }
    renderAll();
    feedback.sync(campaignId);
    connectWebSocket(campaignId);

    if (IS_PLAYER_MODE && !getSelectedPlayer()) openPlayerJoinModal();
    // Avant « commencer », la carte graphique reste au peintre des portraits.
    if (!IS_PLAYER_MODE && state.snapshot.started) {
      // Rétrospective automatique du MJ au lancement d'une nouvelle histoire ou à la reprise d'une sauvegarde
      setTimeout(() => {
        if (state.campaignId === campaignId) requestGmRecap("auto");
      }, 250);
    }
  }

  const openPlayerJoinModal = () => window.Heroes.openJoin();

  function setSkills(names) {
    $("pjSkills").querySelectorAll("[data-skill]").forEach((chip) => {
      const on = (names || []).includes(chip.dataset.skill);
      chip.classList.toggle("active", on);
      chip.setAttribute("aria-pressed", String(on));
    });
  }

  const pickedSkills = () => [...$("pjSkills").querySelectorAll(".active")].map((c) => c.dataset.skill);

  function showBudget() {
    const left = STAT_BUDGET - STATS.reduce((sum, k) => sum + Number($(`stat${k}`).value || 0), 0);
    $("pjBudget").textContent = left < 0 ? `${-left} point(s) de trop : baissez une caractéristique.` : `${left} point(s) encore à répartir (17 au plus par caractéristique).`;
    $("pjBudget").classList.toggle("over-budget", left < 0);
  }

  // Fiche libre, réservée au PC : univers sans magie, personnage hors règles.
  function openCreateModal() {
    showBudget();
    $("heroModal").classList.add("hidden");
    $("createPlayerModal").classList.remove("hidden");
  }

  // ===================== ÉVÉNEMENTS DOM =====================

  function bindEvents() {
    for (const id of ["sceneMode", "sceneLevel"]) {
      const el = $(id);
      el.value = localStorage.getItem("chroniques_" + id) ?? el.value;
      el.oninput = () => {
        localStorage.setItem("chroniques_" + id, el.value);
        getPcmAudioCtx();
        updateSceneAudio();
      };
    }
    applyMode();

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
          const rtab = tab === "combat" ? "combat" : IS_PLAYER_MODE ? "world" : "npcs";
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
      if (dictation.open) dictation.submit();
      else sendTextAction($("actionInput").value);
    };
    const sendQuestion = () => {
      getPcmAudioCtx();
      sendTextAction($("actionInput").value, "ooc");
    };
    $("sendQuestionBtn").onclick = sendQuestion;
    $("actionInput").addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.isComposing) return;
      e.preventDefault();
      if (dictation.open) dictation.submit();
      else if ($("sendActionBtn").disabled) return;
      else if (e.shiftKey) sendQuestion();
      else $("textActionForm").requestSubmit();
    });

    // Boutons Push-to-Talk (souris + tactile mobile)
    for (const [actionType, mic] of Object.entries(MIC_BUTTONS)) {
      // Un appui long ouvrirait le menu du téléphone et couperait la phrase.
      $(mic.btn).addEventListener("contextmenu", (e) => e.preventDefault());
      $(mic.btn).addEventListener("pointerdown", (e) => {
        e.preventDefault();
        state.micHeld = true;
        startRecording(actionType);
      });
    }
    for (const released of ["pointerup", "pointercancel", "blur"]) {
      window.addEventListener(released, () => {
        state.micHeld = false;
        if (state.isRecording && !state.handsFree) stopRecording();
      });
    }

    // Raccourci clavier Espace pour Push-to-Talk sur PC
    window.addEventListener("keydown", (e) => {
      if (e.code === "Space" && !e.repeat && !["INPUT", "TEXTAREA", "SELECT", "BUTTON", "AUDIO"].includes(document.activeElement.tagName)) {
        e.preventDefault();
        state.micHeld = true;
        startRecording();
      }
    });
    window.addEventListener("keyup", (e) => {
      if (e.code === "Space") state.micHeld = false;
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
      if (!state.localAudioEnabled) {
        previewAudio?.pause();
        previewAudio = null;
        skipCurrentVoice();
      }
      updateSceneAudio();
      toast(state.localAudioEnabled ? "Son activé sur cet appareil" : "Son coupé sur cet appareil");
    };
    $("skipAudioBtn").onclick = skipCurrentVoice;
    $("stopVoiceBtn").onclick = stopGmVoice;
    // Téléphone : le haut de la scène reste replié pour laisser la place au récit.
    const foldScene = (open) => {
      $("sceneBanner").parentElement.classList.toggle("scene-open", open);
      $("sceneMoreBtn").setAttribute("aria-expanded", open);
      $("sceneMoreBtn").textContent = open ? "Fermer ▴" : "Options ▾";
    };
    $("sceneMoreBtn").onclick = () => {
      if (!IS_PLAYER_MODE) return foldScene($("sceneMoreBtn").getAttribute("aria-expanded") !== "true");
      $("phoneHandsFree").textContent = `🎙️ Mains-libres : ${state.handsFree ? "activé" : "coupé"}`;
      $("phoneSound").textContent = `${state.localAudioEnabled ? "🔊" : "🔇"} Son du téléphone : ${state.localAudioEnabled ? "activé" : "coupé"}`;
      // Par défaut, seules les enceintes du PC jouent les voix : ce réglage n'aurait aucun effet.
      $("phoneSound").classList.toggle("hidden", state.system?.settings?.audio_broadcast_mode !== "all_clients");
      $("phoneMenu").showModal();
    };
    $("phoneMenu").onclick = (e) => {
      const item = e.target.closest("[data-press]");
      if (!item && e.target !== $("phoneMenu")) return;
      $("phoneMenu").close();
      if (item?.dataset.press) $(item.dataset.press).click();
    };
    $("typeBtn").onclick = () => {
      const open = document.querySelector(".input-dock").classList.toggle("typing");
      $("typeBtn").setAttribute("aria-expanded", open);
      if (open) $("actionInput").focus();
    };
    $("sceneBanner").addEventListener("click", (e) => {
      if (!IS_PLAYER_MODE && e.target.closest(".scene-banner-actions button, .scene-exits button")) foldScene(false);
    });
    // Quand les idées d'action apparaissent, la dernière réplique reste visible.
    const feed = $("storyFeed");
    let atEnd = true;
    let height = 0;
    feed.addEventListener("scroll", () => {
      // Un défilement dû au changement de hauteur ne vient pas du joueur.
      if (feed.clientHeight === height) atEnd = feed.scrollHeight - feed.scrollTop - height < 40;
    });
    new ResizeObserver(() => {
      height = feed.clientHeight;
      if (atEnd) feed.scrollTop = feed.scrollHeight;
    }).observe(feed);

    $("endingContinueBtn").onclick = async () => {
      try {
        await api(`/api/campaigns/${state.campaignId}/ending/continue`, { method: "POST" });
        $("endingModal").classList.add("hidden");
      } catch (err) {
        toast(err.message);
      }
    };

    $("undoTurnBtn").onclick = async () => {
      const label = state.snapshot?.undo_label;
      if (!label || !confirm(`Revenir juste avant ceci ?\n\n« ${label} »\n\nTout ce qui a suivi sera effacé.`)) return;
      try {
        await api(`/api/campaigns/${state.campaignId}/undo`, { method: "POST" });
      } catch (err) {
        toast(err.message);
      }
    };

    $("restBtn").onclick = async () => {
      const dialog = $("restDialog");
      dialog.returnValue = "";
      dialog.showModal();
      await new Promise((resolve) => dialog.addEventListener("close", resolve, { once: true }));
      if (!["short", "long"].includes(dialog.returnValue)) return;
      try {
        await api(`/api/campaigns/${state.campaignId}/rest`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: dialog.returnValue }),
        });
      } catch (err) {
        toast(err.message);
      }
    };

    // Résumé MJ & Indice subtil MJ
    if ($("gmRecapBtn")) {
      $("gmRecapBtn").onclick = () => {
        getPcmAudioCtx();
        requestGmRecap("manual");
      };
    }
    if ($("gmHintBtn")) {
      $("gmHintBtn").onclick = () => {
        getPcmAudioCtx();
        requestGmHint();
      };
    }

    // Lire la scène (derniers messages narrateur/PNJ)
    $("narrateSceneBtn").onclick = async () => {
      const msgs = (state.snapshot?.messages || []).filter((m) => m.role !== "player").slice(-2);
      if (!msgs.length) return;
      state.localAudioEnabled = true;
      state.voiceMuted = false;
      $("toggleAudioBtn").textContent = "🔊";
      for (const m of msgs) {
        if (m.audio_url) {
          enqueueVoice({ speaker_id: m.speaker_id, speaker_name: m.speaker_name, audio_url: m.audio_url, text: m.text });
        } else {
          setGmStatus("voicing", `Génération vocale pour ${m.speaker_name}...`);
          try {
            await api(`/api/campaigns/${state.campaignId}/speak/${m.id}`, { method: "POST" });
          } catch (err) {
            toast(`Erreur voix : ${err.message}`);
          }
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
          const llmDone = ["ready", "error"].includes(state.system?.llm?.state);
          const ttsDone = state.system?.tts?.state === "ready" || state.system?.tts?.state === "error" || state.system?.tts?.state === "browser_only";
          if (llmDone && ttsDone) {
            clearInterval(poll);
            $("warmupBtn").disabled = false;
            const down = state.system?.llm?.state === "error";
            setGmStatus("idle", down ? "Le MJ ne répond pas" : "Cerveau MoE & Voix prêts !");
            if (down) return; // le bandeau dit déjà pourquoi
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

    $("modelAlertRetry").onclick = () => $("warmupBtn").click();
    $("modelAlertClose").onclick = () => $("modelAlert").classList.add("hidden");

    // Modales fermeture
    document.querySelectorAll(".close-modal").forEach((b) => {
      b.onclick = () => $(b.dataset.close).classList.add("hidden");
    });

    // Vue MJ (spoilers Directeur d'Histoire)
    if ($("gmSpoilerToggle")) {
      $("gmSpoilerToggle").onchange = (e) => {
        state.showGmSpoilers = !!e.target.checked;
        renderDirectorPanel();
        renderNpcAndVoicesPanel();
      };
    }

    // Bibliothèque & Import Scénarios Humains
    async function refreshScenarioLibrary() {
      const box = $("scenarioLibraryList");
      if (!box) return;
      box.innerHTML = '<div class="muted">Chargement du catalogue...</div>';
      try {
        const res = await api("/api/scenarios/library");
        const items = res.scenarios || [];
        if (!items.length) {
          box.innerHTML = '<div class="muted">Aucun pack dans data/scenarios/ pour le moment. Importez un PDF ou Markdown ci-dessous !</div>';
          return;
        }
        box.innerHTML = items
          .map(
            (s) => `
            <div class="scenario-card">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <strong>${escapeHtml(s.title)}</strong>
                  <div class="pj-sub">${escapeHtml(s.author)} · ${escapeHtml(s.genre)}${s.license ? ` · ${escapeHtml(s.license)}` : ""}</div>
                </div>
                <button class="btn btn-gold btn-sm" data-load-pack="${escapeHtml(s.pack_id)}">▶ Lancer</button>
              </div>
              <div class="muted" style="font-size:12px;">${escapeHtml(s.pitch)}</div>
              <div class="pj-sub">🗺️ ${s.locations_count} lieux · 🎭 ${s.npcs_count} PNJ · 🕸️ ${s.nodes_count} nœuds · ⏳ ${s.clocks_count} horloges</div>
            </div>
          `
          )
          .join("");
        box.querySelectorAll("[data-load-pack]").forEach((btn) => {
          btn.onclick = async () => {
            btn.disabled = true;
            btn.textContent = "⏳...";
            try {
              const snap = await api(`/api/scenarios/library/${encodeURIComponent(btn.dataset.loadPack)}/load`, {
                method: "POST",
              });
              $("scenarioModal").classList.add("hidden");
              toast(`📚 Scénario « ${snap.campaign.title} » chargé !`);
              await loadCampaignsAndOpen(snap.campaign.id);
            } catch (err) {
              toast(`Erreur chargement : ${err.message}`);
            } finally {
              btn.disabled = false;
              btn.textContent = "▶ Lancer";
            }
          };
        });
      } catch (err) {
        box.innerHTML = `<div class="muted">Erreur : ${escapeHtml(err.message)}</div>`;
      }
    }

    async function loadVoiceCatalogExplorer() {
      try {
        const params = new URLSearchParams();
        if ($("voiceFilterUniverse")?.value) params.set("universe", $("voiceFilterUniverse").value);
        if ($("voiceFilterAccent")?.value) params.set("accent", $("voiceFilterAccent").value);
        if ($("voiceFilterSpecies")?.value) params.set("species", $("voiceFilterSpecies").value);
        if ($("voiceFilterGender")?.value) params.set("gender", $("voiceFilterGender").value);
        if ($("voiceFilterQuery")?.value?.trim()) params.set("q", $("voiceFilterQuery").value.trim());
        const res = await api(`/api/voices/catalog?${params.toString()}`);
        state.voiceCatalog = res.voices || [];
        if ($("voiceCatalogCount")) {
          $("voiceCatalogCount").textContent = `${res.count}/${res.total} voix (${res.locked_count} verrouillées .npz)`;
        }
        // Remplir les facettes une seule fois si vides
        const fillFacet = (id, vals, placeholder) => {
          const el = $(id);
          if (!el || el.options.length > 1) return;
          el.innerHTML = `<option value="">${placeholder}</option>` + (vals || []).map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
        };
        fillFacet("voiceFilterUniverse", res.facets?.universes, "Tous univers");
        fillFacet("voiceFilterAccent", res.facets?.accents, "Tous accents");
        fillFacet("voiceFilterSpecies", res.facets?.species, "Toutes espèces");

        if ($("testVoiceSpeaker")) {
          $("testVoiceSpeaker").innerHTML = state.voiceCatalog.length
            ? state.voiceCatalog
                .map((v) => `<option value="${escapeHtml(v.id)}">${v.locked ? "🔒 " : "⏳ "}${escapeHtml(v.label)}</option>`)
                .join("")
            : '<option value="">Aucune voix ne correspond au filtre</option>';
          updateSelectedVoiceArchetypeInfo();
        }
      } catch {}
    }

    function renderScenarioSourcesList() {
      const box = $("scenarioSourcesList");
      if (!box) return;
      const q = ($("scenarioSourceSearch")?.value || "").trim().toLowerCase();
      const cat = state.scenarioSourceCategory || "all";
      const filtered = (state.scenarioSources || []).filter((s) => {
        if (cat !== "all" && s.category !== cat) return false;
        if (q && !(s.title.toLowerCase().includes(q) || s.category_label.toLowerCase().includes(q) || (s.source_game || "").toLowerCase().includes(q) || (s.preview || "").toLowerCase().includes(q))) {
          return false;
        }
        return true;
      });
      if (!filtered.length) {
        box.innerHTML = '<div class="muted">Aucun scénario téléchargé pour ce filtre.</div>';
        return;
      }
      box.innerHTML = filtered
        .map(
          (s) => `
          <div class="scenario-card">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div>
                <strong>${escapeHtml(s.title)}</strong>
                <div class="pj-sub">${escapeHtml(s.category_label)} · ${s.pages}p · ${(s.language || "fr").toUpperCase()} · ${escapeHtml(s.source_site)}</div>
              </div>
              <button class="btn btn-outline btn-sm" data-compile-source="${escapeHtml(s.source_id)}">⚡ Compiler &amp; Jouer</button>
            </div>
            <div class="muted" style="font-size:11.5px;">${escapeHtml((s.preview || "").slice(0, 150))}...</div>
          </div>
        `
        )
        .join("");

      box.querySelectorAll("[data-compile-source]").forEach((btn) => {
        btn.onclick = async () => {
          const sid = btn.dataset.compileSource;
          btn.disabled = true;
          btn.textContent = "⏳ Qwen 4 (~90s)...";
          toast("⚙️ Compilation du PDF en cours avec Qwen 4 (4 passes JSON)...");
          try {
            const res = await api(`/api/scenarios/sources/${encodeURIComponent(sid)}/compile?use_ai=true`, {
              method: "POST",
            });
            $("scenarioModal").classList.add("hidden");
            toast(`📚 Scénario « ${res.state.campaign.title} » compilé et prêt !`);
            showImportNotes(res.validation);
            await loadCampaignsAndOpen(res.state.campaign.id);
          } catch (err) {
            toast(`Erreur compilation : ${err.message}`);
          } finally {
            btn.disabled = false;
            btn.textContent = "⚡ Compiler & Jouer";
          }
        };
      });
    }

    async function refreshScenarioSources() {
      const box = $("scenarioSourcesList");
      if (!box) return;
      box.innerHTML = '<div class="muted">Chargement des 50 scénarios...</div>';
      try {
        const res = await api("/api/scenarios/sources");
        state.scenarioSources = res.scenarios || [];
        const filterBar = $("scenarioCategoryFilters");
        if (filterBar) {
          const cats = [{ slug: "all", label: "Tous", count: res.total || state.scenarioSources.length }, ...(res.categories || [])];
          filterBar.innerHTML = cats
            .map(
              (c) =>
                `<button type="button" class="chip ${c.slug === state.scenarioSourceCategory ? "active" : ""}" data-sc-cat="${escapeHtml(c.slug)}">${escapeHtml(c.label)} (${c.count})</button>`
            )
            .join("");
          filterBar.querySelectorAll("[data-sc-cat]").forEach((btn) => {
            btn.onclick = () => {
              state.scenarioSourceCategory = btn.dataset.scCat;
              filterBar.querySelectorAll("[data-sc-cat]").forEach((b) => b.classList.toggle("active", b === btn));
              renderScenarioSourcesList();
            };
          });
        }
        renderScenarioSourcesList();
      } catch (err) {
        box.innerHTML = `<div class="muted">Erreur catalogue : ${escapeHtml(err.message)}</div>`;
      }
    }

    if ($("openScenarioBtn")) {
      $("openScenarioBtn").onclick = () => {
        $("scenarioModal").classList.remove("hidden");
        refreshScenarioLibrary();
        refreshScenarioSources();
      };
    }
    if ($("scenarioSourceSearch")) {
      $("scenarioSourceSearch").oninput = renderScenarioSourcesList;
    }

    if ($("importScenarioForm")) {
      $("importScenarioForm").onsubmit = async (e) => {
        e.preventDefault();
        const file = $("scenarioFileInput")?.files?.[0];
        if (!file) return;
        const btn = $("submitImportScenarioBtn");
        btn.disabled = true;
        btn.textContent = "⏳ Compilation & traduction en cours...";
        try {
          const fd = new FormData();
          fd.append("file", file);
          fd.append("title", $("scenarioTitleInput").value || "");
          fd.append("genre", $("scenarioGenreInput").value || "");
          fd.append("use_ai", $("scenarioUseAiToggle").checked ? "true" : "false");
          const res = await api("/api/scenarios/import", { method: "POST", body: fd });
          $("scenarioModal").classList.add("hidden");
          $("importScenarioForm").reset();
          toast(`📚 Scénario « ${res.state.campaign.title} » compilé et lancé !`);
          showImportNotes(res.validation);
          await loadCampaignsAndOpen(res.state.campaign.id);
        } catch (err) {
          toast(`Erreur import scénario : ${err.message}`);
        } finally {
          btn.disabled = false;
          btn.textContent = "📥 Compiler & Lancer le scénario";
        }
      };
    }

    // Sauvegardes & Points de reprise
    async function refreshBackupsModal() {
      const infoEl = $("backupCurrentCampaignInfo");
      const listEl = $("backupsList");
      const cacheEl = $("audioCacheSizeLabel");
      const camp = state.snapshot?.campaign;
      if (infoEl && camp) {
        const msgCount = (state.snapshot?.messages || []).length;
        infoEl.innerHTML = `Partie active : <strong>${escapeHtml(camp.title)}</strong> · Jour ${camp.day} (${escapeHtml(camp.time_of_day || "")}) · ${msgCount} messages chargés`;
      }
      if (listEl) listEl.innerHTML = `<div class="muted">Chargement des sauvegardes…</div>`;
      try {
        const res = await api("/api/backups");
        if (cacheEl) cacheEl.textContent = String(res.audio_cache_mb ?? 0);
        const items = res.backups || [];
        if (listEl) {
          if (!items.length) {
            listEl.innerHTML = `<div class="muted">Aucune sauvegarde locale trouvée.</div>`;
          } else {
            listEl.innerHTML = items
              .map(
                (b) => `
                <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 8px;border:1px solid rgba(255,255,255,0.08);border-radius:6px;font-size:12px;">
                  <div>
                    <strong>${b.kind === "zip" ? "📦" : "🗄️"} ${escapeHtml(b.filename)}</strong>
                    <div class="muted">${escapeHtml(b.modified_at)}</div>
                  </div>
                  <span class="pill">${b.size_mb} Mo</span>
                </div>`
              )
              .join("");
          }
        }
      } catch (err) {
        if (listEl) listEl.innerHTML = `<div class="muted">Erreur : ${escapeHtml(err.message)}</div>`;
      }
    }

    if ($("openBackupsBtn")) {
      $("openBackupsBtn").onclick = () => {
        $("backupsModal").classList.remove("hidden");
        refreshBackupsModal();
      };
    }

    $("restartCampaignBtn").onclick = async () => {
      const title = state.snapshot?.campaign?.title;
      if (!title || !confirm(`Recommencer « ${title} » depuis le début ?\n\nVotre partie actuelle reste dans la liste.`)) return;
      const btn = $("restartCampaignBtn");
      btn.disabled = true;
      try {
        const snap = await api(`/api/campaigns/${state.campaignId}/restart`, { method: "POST" });
        renderSuggestions([]);
        state.feedCampaignId = null; // Val-d'Ombre garde le même identifiant : sans cela, l'ancien récit resterait affiché.
        await loadCampaignsAndOpen(snap.campaign.id);
        toast(`🔄 Nouvelle partie : « ${snap.campaign.title} »`);
      } catch (err) {
        toast(err.message);
      } finally {
        btn.disabled = false;
      }
    };

    if ($("duplicateCampaignBtn")) {
      $("duplicateCampaignBtn").onclick = async () => {
        if (!state.campaignId) return;
        const btn = $("duplicateCampaignBtn");
        btn.disabled = true;
        btn.textContent = "⏳ Clonage…";
        try {
          const res = await api(`/api/campaigns/${state.campaignId}/duplicate`, { method: "POST" });
          toast(`📌 Copie créée : « ${res.state?.campaign?.title || "Copie"} »`);
          await loadCampaignsAndOpen(state.campaignId);
          refreshBackupsModal();
        } catch (err) {
          toast(`Erreur clonage : ${err.message}`);
        } finally {
          btn.disabled = false;
          btn.textContent = "📌 Cloner cette partie";
        }
      };
    }

    if ($("exportBackupZipBtn")) {
      $("exportBackupZipBtn").onclick = async () => {
        const btn = $("exportBackupZipBtn");
        btn.disabled = true;
        btn.textContent = "⏳ Export ZIP…";
        try {
          const res = await api("/api/backups/export", { method: "POST" });
          toast(`📦 Sauvegarde créée : ${res.filename} (${res.size_mb} Mo)`);
          await refreshBackupsModal();
        } catch (err) {
          toast(`Erreur export ZIP : ${err.message}`);
        } finally {
          btn.disabled = false;
          btn.textContent = "📦 Exporter ZIP complet";
        }
      };
    }

    if ($("pruneAudioCacheBtn")) {
      $("pruneAudioCacheBtn").onclick = async () => {
        try {
          const res = await api("/api/backups/prune-audio?max_mb=0", { method: "POST" });
          toast(`🧹 ${res.deleted} fichiers audio supprimés (${res.freed_mb} Mo libérés)`);
          await refreshBackupsModal();
        } catch (err) {
          toast(`Erreur purge audio : ${err.message}`);
        }
      };
    }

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
    window.Heroes.init({
      api, state, toast, esc: escapeHtml, askWho, claim: claimHero, send: sendTextAction, selected: getSelectedPlayer,
      get playerMode() { return IS_PLAYER_MODE; },
      joined: (id) => {
        selectPlayer(id);
        renderAll();
      },
    });
    $("openCreatePlayerBtn").onclick = openPlayerJoinModal;
    $("freeSheetBtn").onclick = openCreateModal;
    $("changeHeroBtn").onclick = openPlayerJoinModal;
    $("testMicBtn").onclick = testMic;
    $("pjStats").oninput = showBudget;
    $("pjSkills").innerHTML = SKILLS
      .map((s) => `<button type="button" class="chip" data-skill="${s}" aria-pressed="false">${s}</button>`).join("");
    $("pjSkills").onclick = (e) => {
      const name = e.target.dataset.skill;
      if (!name) return;
      const now = pickedSkills();
      if (now.includes(name)) return setSkills(now.filter((s) => s !== name));
      if (now.length >= 5) return toast("Cinq compétences au plus : retirez-en une d'abord.");
      setSkills([...now, name]);
    };
    document.addEventListener("pointerdown", keepScreenOn);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState !== "visible" || !IS_PLAYER_MODE || !state.campaignId) return;
      keepScreenOn();
      // Téléphone ressorti de la poche : se rebrancher sans attendre.
      if (state.events ? state.events.readyState !== 1 : state.ws?.readyState !== 1) connectWebSocket(state.campaignId);
    });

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
            avatar_color: $("pjColorInput").value,
            proficient_skills: pickedSkills(),
            weapon_name: $("pjWeaponInput").value,
            weapon_stat: $("pjWeaponStat").value,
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
        state.snapshot = res.state;
        $("createPlayerForm").reset();
        $("pjTemplateId").value = "";
        setSkills([]);
        selectPlayer(res.player.id);
        toast(`🛡️ ${res.player.name} rejoint l'aventure !`);
      } catch (err) {
        toast(err.message);
      }
    };

    // Réglages & Explorateur 200 Voix
    $("openSettingsBtn").onclick = async () => {
      await refreshSystemInfo();
      await loadVoiceCatalogExplorer();
      $("settingsModal").classList.remove("hidden");
    };
    for (const fid of ["voiceFilterUniverse", "voiceFilterAccent", "voiceFilterSpecies", "voiceFilterGender"]) {
      if ($(fid)) $(fid).onchange = loadVoiceCatalogExplorer;
    }
    if ($("voiceFilterQuery")) $("voiceFilterQuery").oninput = loadVoiceCatalogExplorer;
    if ($("testVoiceSpeaker")) $("testVoiceSpeaker").onchange = updateSelectedVoiceArchetypeInfo;

    $("settingsForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/system/settings", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            llama_model_path: $("setLlamaModel")?.value,
            tts_engine: $("setTtsEngine").value,
            stt_model: $("setSttModel").value,
            audio_broadcast_mode: $("setAudioBroadcast").value,
            tts_enabled: $("setTtsEnabled").checked,
            llm_think_tokens: Number($("setThink").value || 0),
            gm_understand: $("setUnderstand").value === "1",
            severity: $("setSeverity").value,
            lan_enabled: $("setLanEnabled").checked,
          }),
        });
        $("settingsModal").classList.add("hidden");
        await refreshSystemInfo();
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
    // Débloquer l'AudioContext dès la 1re interaction utilisateur et lancer tout audio d'ouverture en attente
    const unlockAudio = () => {
      state.userAudioUnlocked = true;
      getPcmAudioCtx();
      updateSceneAudio();
      if (state.deferredVoiceItems.length) {
        const pending = state.deferredVoiceItems.splice(0);
        for (const item of pending) enqueueVoice(item);
      }
      document.removeEventListener("pointerdown", unlockAudio);
      document.removeEventListener("keydown", unlockAudio);
    };
    document.addEventListener("pointerdown", unlockAudio, { once: true });
    document.addEventListener("keydown", unlockAudio, { once: true });

    bindEvents();
    if (params.has("key")) {
      // La clé est désormais dans un cookie : inutile de la laisser dans l'adresse et l'historique.
      params.delete("key");
      history.replaceState(null, "", `${location.pathname}?${params}`);
    }
    if (!(await refreshSystemInfo()) && !state.system) return;
    if (state.system.is_gm === false) IS_PLAYER_MODE = true;
    applyMode();
    await loadCampaignsAndOpen((IS_PLAYER_MODE && state.system.table_campaign) || INITIAL_CAMPAIGN_PARAM);
    setInterval(refreshSystemInfo, 15000);
  }

  const feedback = bindFeedback({state, api, toast, ensureMicStream, pickAudioMime, getSelectedPlayer, heroReady});
  init();
})();
