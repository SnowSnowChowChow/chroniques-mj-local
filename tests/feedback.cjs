// Le bouton de test est indépendant du micro qui joue un tour.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const elements = {};
const document = {
  getElementById(id) {
    return elements[id] ||= {
      classList: {
        add() { this.hidden = true; },
        remove() { this.hidden = false; },
        toggle(_, hidden) { this.hidden = hidden; },
      },
      setAttribute(k, v) { this[k] = v; },
    };
  },
};
class Recorder {
  start() { this.state = "recording"; }
  stop() {
    this.state = "inactive";
    this.ondataavailable({data: new Blob(["voix"])});
    this.onstop();
  }
}
const bind = new Function("document", "window", "MediaRecorder",
  fs.readFileSync("frontend/feedback.js", "utf8") + "\nreturn bindFeedback;")(document, {MediaRecorder: Recorder}, Recorder);

(async () => {
  const state = {campaignId: "a", handsFree: false};
  let hero = "ana", uploads = 0, closed = 0;
  const messages = [];
  const controller = bind({
    state, heroReady: () => true, getSelectedPlayer: () => ({id: hero}),
    ensureMicStream: async () => ({getTracks: () => [{stop: () => closed++}]}),
    pickAudioMime: () => "audio/webm", toast: (msg) => messages.push(msg),
    api: async (url, opts) => {
      if (url === "/api/campaigns/a/feedback/begin") return {turn: 12, limit: 120, id: "ticket"};
      assert.equal(url, "/api/campaigns/a/feedback/audio");
      uploads++;
      assert.equal(opts.body.get("player_id"), "ana");
      assert.equal(opts.body.get("token"), "ticket");
      assert.equal(opts.body.get("audio").size, 4);
      if (uploads === 1) throw new Error("Hors ligne");
      return {turn: 12, started_at: new Date().toISOString()};
    },
  });
  controller.display(true);
  const {feedbackBtn: button, discardNote, feedbackStatus, feedbackBar} = elements;
  await button.onclick();
  assert.equal(state.feedbackBusy, true);
  assert.match(feedbackStatus.textContent, /Tour 12/);
  discardNote.onclick();
  assert.equal(uploads, 0);
  assert.equal(closed, 1);
  state.handsFree = true;
  await button.onclick();
  hero = "bob";
  await button.onclick();
  assert.equal(button.textContent, "Réessayer");
  await button.onclick();
  assert.equal(uploads, 2);
  assert.equal(messages.length, 1);
  assert.match(messages[0], /Tour 12/);
  assert.equal(closed, 1);
  assert.equal(state.feedbackBusy, false);
  controller.display(false);
  assert.equal(feedbackBar.classList.hidden, true);
  console.log("Remarques vocales OK");
})();
