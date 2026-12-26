// Le micro des remarques n'envoie ni événement "speaking", ni action au MJ.
function bindFeedback({ state, api, toast, ensureMicStream, pickAudioMime, getSelectedPlayer, heroReady }) {
  const el = (id) => document.getElementById(id);
  const base = (cid) => "/api/campaigns/" + encodeURIComponent(cid) + "/feedback";
  const btn = el("feedbackBtn"), bar = el("feedbackBar"), status = el("feedbackStatus");
  const dialog = el("testSession"), cancel = el("discardNote");
  let enabled = false, current = null, retry = null, revision = 0;

  function display(active) {
    enabled = active;
    revision++;
    el("testSessionBtn").textContent = enabled ? "Test en cours · Remarques" : "Session de test";
    el("toggleTest").textContent = enabled ? "Terminer la session" : "Démarrer la session";
    bar.classList.toggle("hidden", !enabled && !current && !retry);
  }

  async function sync(cid) {
    const request = ++revision;
    try {
      const data = await api(base(cid) + "/status");
      if (cid === state.campaignId && request === revision) display(data.enabled);
    } catch { /* La prochaine connexion réessaiera. */ }
  }

  async function list() {
    const cid = state.campaignId;
    const container = el("testNotes");
    try {
      const {notes} = await api(base(cid));
      if (cid !== state.campaignId || !dialog.open) return;
      container.textContent = notes.length ? "" : "Aucune remarque pour cette partie.";
      for (const note of notes) {
        const row = document.createElement("article");
        const title = document.createElement("strong");
        title.textContent = note.player + " · Tour " + note.turn + (note.round ? " · Round " + note.round : "");
        const detail = document.createElement("div");
        detail.textContent = new Date(note.started_at).toLocaleString("fr-FR") + " · " + note.location;
        const action = document.createElement("p");
        action.textContent = note.actor ? note.actor + " — " + note.action : "Avant la première action";
        const audio = document.createElement("audio");
        audio.controls = true;
        audio.preload = "none";
        audio.src = base(cid) + "/audio/" + note.id;
        row.append(title, detail, action, audio);
        container.append(row);
      }
    } catch (e) { container.textContent = e.message; }
  }

  el("testSessionBtn").onclick = () => {
    dialog.showModal();
    sync(state.campaignId);
    list();
  };
  el("closeTest").onclick = () => dialog.close();
  dialog.onclose = () => el("testNotes").replaceChildren();
  el("reloadNotes").onclick = list;
  el("toggleTest").onclick = async () => {
    const cid = state.campaignId;
    el("toggleTest").disabled = true;
    try {
      const data = await api(base(cid) + "/status?enabled=" + !enabled, {method: "POST"});
      if (cid === state.campaignId) display(data.enabled);
    } catch (e) { toast(e.message); }
    finally { el("toggleTest").disabled = false; }
  };

  function idle() {
    current = null;
    retry = null;
    btn.disabled = false;
    btn.textContent = "🎙 Remarque";
    btn.setAttribute("aria-pressed", "false");
    cancel.classList.add("hidden");
    status.textContent = "Pour le test · hors jeu";
    display(enabled);
  }

  async function upload(note) {
    btn.disabled = true;
    cancel.classList.add("hidden");
    status.textContent = "Envoi au PC…";
    try {
      const res = await api(base(note.cid) + "/audio", {method: "POST", body: note.form});
      idle();
      toast("Remarque enregistrée · Tour " + res.turn + " · " + new Date(res.started_at).toLocaleTimeString("fr-FR"));
    } catch (e) {
      if (e.status && e.status < 500) { idle(); toast(e.message); return; }
      retry = note;
      btn.disabled = false;
      btn.textContent = "Réessayer";
      cancel.classList.remove("hidden");
      status.textContent = "Envoi impossible";
    }
  }

  function release(note) {
    clearInterval(note.timer);
    clearTimeout(note.limit);
    if (note.stream && !state.handsFree && !state.isRecording) {
      note.stream.getTracks().forEach((track) => track.stop());
      if (state.activeStream === note.stream) state.activeStream = null;
    }
    state.feedbackBusy = false;
    state.vadSilenceSince = 0;
  }

  function finish(discard) {
    const note = current;
    if (!note || !note.recorder || note.recorder.state === "inactive") return;
    note.discard = discard;
    btn.disabled = true;
    note.recorder.stop();
  }

  cancel.onclick = () => retry ? idle() : finish(true);
  btn.onclick = async () => {
    if (retry) return upload(retry);
    if (current) return finish(false);
    if (!enabled || !heroReady()) return;
    if (state.isRecording || state.micStarting) return toast("Terminez d’abord votre action au micro.");
    const hero = getSelectedPlayer();
    if (!hero) return toast("Choisissez votre héros.");
    const note = {cid: state.campaignId, form: new FormData()};
    note.form.append("player_id", hero.id);
    current = note;
    state.feedbackBusy = true;
    btn.disabled = true;
    status.textContent = "Ouverture du micro…";
    try {
      if (!window.MediaRecorder) throw new Error("Ce navigateur ne permet pas l’enregistrement.");
      note.stream = await ensureMicStream();
      const mime = pickAudioMime();
      const recorder = new MediaRecorder(note.stream, mime ? {mimeType: mime} : {});
      const ticket = await api(base(note.cid) + "/begin", {method: "POST", body: note.form});
      if (note.cid !== state.campaignId || !enabled) throw new Error("Session de test terminée.");
      note.recorder = recorder;
      const chunks = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      recorder.onerror = () => { note.discard = true; toast("Le micro a été interrompu."); };
      recorder.onstop = () => {
        release(note);
        btn.setAttribute("aria-pressed", "false");
        if (note.discard) return idle();
        note.form.append("token", ticket.id);
        note.form.append("audio", new Blob(chunks, {type: recorder.mimeType || mime}), "remarque");
        upload(note);
      };
      recorder.start();
      const start = performance.now();
      const tick = () => {
        const seconds = Math.floor((performance.now() - start) / 1000);
        status.textContent = "Tour " + ticket.turn + " · " + Math.floor(seconds / 60) + " min " + seconds % 60 + " s";
      };
      tick();
      note.timer = setInterval(tick, 1000);
      note.limit = setTimeout(() => finish(false), ticket.limit * 1000);
      btn.textContent = "■ Envoyer";
      btn.setAttribute("aria-pressed", "true");
      btn.disabled = false;
      cancel.classList.remove("hidden");
    } catch (e) {
      release(note);
      idle();
      toast(e.message);
    }
  };
  return {sync, display};
}
