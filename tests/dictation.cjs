// La phrase dictée attend dans la zone de saisie : rien ne part sans l'accord du joueur.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const elements = {}, keys = {};
const document = {
  getElementById(id) {
    return elements[id] ||= {
      value: "", style: {}, scrollHeight: 40, on: false,
      classList: { toggle(_, on) { elements[id].on = on; } },
      addEventListener() {}, focus() { this.focused = true; }, blur() { this.focused = false; }, setSelectionRange() {},
    };
  },
};
const window = { addEventListener: (name, fn) => { keys[name] = fn; } };
const bind = new Function("document", "window", fs.readFileSync("frontend/dictation.js", "utf8") + "\nreturn bindDictation;")(document, window);

(async () => {
  let reply = async () => ({ transcript: "Je pousse la porte." });
  let hero = { id: "ana", name: "Ana" }, answer, phone = true;
  const sent = [], messages = [], calls = [];
  const dictation = bind({
    state: { campaignId: "a", isRecording: false }, getSelectedPlayer: () => hero, toast: (m) => messages.push(m), isPhone: () => phone,
    api: async (url, opts) => { calls.push([url, opts.body.get("draft")]); return reply(); },
    send: async (text, d) => { sent.push([text, d.type, d.hero.id]); return answer; },
  });
  const [box, dock, draftSendBtn, draftCancelBtn, draftTitle] =
    ["actionInput", "inputDock", "draftSendBtn", "draftCancelBtn", "draftTitle"].map(document.getElementById);
  const say = (type = "narrative") => dictation.transcribe(new FormData(), type);

  await say();
  assert.deepEqual(calls[0], ["/api/campaigns/a/voice-action", "true"]);
  assert.equal(box.value, "Je pousse la porte.");
  assert.equal(sent.length, 0);
  assert.ok(dock.on && dictation.open && !box.focused);
  box.value = "Je pousse la grille.";
  hero = { id: "bob", name: "Bob" }; // Sur le PC, le héros choisi peut changer pendant la relecture.
  await draftSendBtn.onclick();
  assert.deepEqual(sent, [["Je pousse la grille.", "narrative", "ana"]]);
  assert.ok(!dock.on && box.value === "");

  await say("ooc");
  assert.match(draftTitle.textContent, /question/);
  draftCancelBtn.onclick();
  assert.equal(sent.length, 1);
  assert.equal(box.value, "");

  box.value = "Doucement,"; // Déjà tapé avant de dicter.
  await say();
  assert.equal(box.value, "Doucement, Je pousse la porte.");
  keys.keydown({ key: "Escape" });
  assert.equal(box.value, "Doucement,");
  box.value = "";

  let late; // Annulé pendant la transcription : le texte arrivé trop tard est ignoré.
  reply = () => new Promise((resolve) => { late = resolve; });
  const waiting = say();
  assert.ok(box.readOnly && draftSendBtn.disabled);
  await dictation.submit();
  dictation.cancel();
  late({ transcript: "Trop tard." });
  await waiting;
  assert.ok(box.value === "" && !dictation.open && !box.readOnly && sent.length === 1);

  reply = async () => ({ transcript: "", empty: true });
  await say();
  assert.ok(!dictation.open && messages.length === 1);

  reply = async () => ({ transcript: "J'attaque." });
  phone = false;
  await say();
  assert.ok(box.focused);
  answer = Object.assign(new Error("Ce n'est pas votre tour."), { status: 409 });
  await dictation.submit();
  assert.ok(box.value === "J'attaque." && dictation.open); // Refusée : la phrase revient.
  answer = new Error("Réseau coupé"); // Peut-être déjà jouée : ne pas la proposer deux fois.
  await dictation.submit();
  assert.ok(box.value === "" && !dictation.open);
  console.log("Dictée à relire OK");
})();
