// Dictée : le texte reconnu attend dans la zone de saisie. Rien ne part tant que le joueur n'a pas appuyé sur Envoyer.
function bindDictation({state, getSelectedPlayer, toast, api, send, isPhone}) {
  const $ = (id) => document.getElementById(id);
  const box = $("actionInput");
  let draft = null;

  function grow() {
    box.style.height = "auto";
    if (box.scrollHeight) box.style.height = `${box.scrollHeight + 2}px`;
  }

  function show() {
    $("inputDock").classList.toggle("reviewing", Boolean(draft));
    if (draft) {
      const question = draft.type === "ooc";
      $("draftTitle").textContent = !draft.ready ? "⏳ J'écris ce que vous avez dit…"
        : question ? "💬 Votre question au MJ. C'est bien ça ?" : `🎭 ${draft.hero?.name || "Votre héros"}. C'est bien ça ?`;
      $("draftSendBtn").textContent = question ? "💬 Poser la question" : "✓ Envoyer";
      $("draftSendBtn").disabled = !draft.ready;
    }
    box.readOnly = Boolean(draft && !draft.ready);
    grow();
  }

  function open(text, now) {
    draft = now;
    draft.ready = true;
    box.value = text;
    show();
    // Sur téléphone, le clavier cacherait la phrase à relire : il ne s'ouvre que si on touche le texte.
    if (!isPhone()) {
      box.focus();
      box.setSelectionRange(text.length, text.length);
    }
  }

  function cancel() {
    if (!draft) return;
    const { typed } = draft;
    draft = null;
    box.value = typed; // Ce qui était tapé avant de dicter n'est pas perdu.
    show();
    box.blur();
  }

  async function transcribe(form, type) {
    const mine = draft = { type, hero: getSelectedPlayer(), typed: box.value, ready: false };
    show();
    form.append("draft", "true");
    try {
      const { transcript } = await api(`/api/campaigns/${state.campaignId}/voice-action`, { method: "POST", body: form });
      if (draft !== mine) return; // Annulé avant la fin.
      if (transcript) {
        open([mine.typed.trim(), transcript].filter(Boolean).join(" "), mine);
        return;
      }
      toast("Aucune parole distincte détectée, réessayez.");
    } catch (err) {
      if (draft !== mine) return;
      toast(`Erreur voix : ${err.message}`);
    }
    cancel();
  }

  async function submit() {
    if (!draft?.ready || !box.value.trim()) return;
    const mine = draft;
    const text = box.value;
    draft = null;
    box.value = "";
    show();
    box.blur();
    const error = await send(text, mine);
    // Refusé par le jeu (pas son tour…) : la phrase revient, inutile de la redire.
    if (error?.status >= 400 && error.status < 500 && !draft && !box.value && !state.isRecording) open(text, { ...mine, typed: "" });
  }

  $("draftCancelBtn").onclick = cancel;
  $("draftSendBtn").onclick = submit;
  box.addEventListener("input", grow);
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && draft) cancel();
  });
  return { transcribe, submit, cancel, grow, get open() { return Boolean(draft); } };
}
