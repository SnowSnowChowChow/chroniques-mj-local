const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const started = [], signals = [];
let stopped = 0;
const elements = {};
const document = {
  hidden: false,
  addEventListener(name, fn) { this[name] = fn; },
  getElementById(id) {
    return elements[id] ||= {classList: {toggle() {}}, play: async () => {}};
  },
  documentElement: {},
  body: {classList: {toggle() {}}},
};
class Context {
  currentTime = 1;
  state = "suspended";
  async resume() { this.state = "running"; }
  createBuffer(_, length, rate) {
    return {duration: length / rate, copyToChannel(samples) { assert.equal(samples[0], 0.5); }};
  }
  createBufferSource() {
    return {connect() {}, start(at) {started.push(at);}, stop() {stopped++;}};
  }
}
const env = {window: {AudioContext: Context}, document, navigator: {}, performance, atob,
  location: {hostname: "tv.local"}, setInterval() {}, fetch: () => new Promise(() => {})};
for (const name of ["voice","tv"]) vm.runInNewContext(fs.readFileSync("frontend/" + name + ".js","utf8"), env);
(async () => {
  const tv = env.window.TvScreen;
  tv.state.ws = {readyState: 1, send(msg) {signals.push(msg);}};
  assert.equal(signals.length, 0);
  tv.start();
  await Promise.resolve();
  assert.equal(signals.at(-1), "voice_on");
  const data = Buffer.alloc(24000, Buffer.from([0,64])).toString("base64");
  const chunk = {type: "speech", text: "Bonjour", speaker: null, key: "a", sr: 24000, pcm_b64: data};
  tv.receive({...chunk});
  tv.receive({...chunk});
  assert.equal(started.length, 2);
  assert.equal(started[1] - started[0], 0.5);
  assert.ok(tv.music.level < 1);
  tv.receive({type: "stop"});
  assert.equal(stopped, 2);
  assert.equal(tv.music.level, 1);
  // Titan : débit ralenti, et une seule chaîne d'échos partagée par tous les paquets.
  const node = () => ({gain: {}, frequency: {}, delayTime: {}, connect() {}});
  const made = {gain: 0, delay: 0};
  const ctx = {destination: {}, createBiquadFilter: node, createGain() {made.gain++; return node();}, createDelay() {made.delay++; return node();}};
  const inputs = [];
  for (let i = 0; i < 2; i++) {
    const src = {playbackRate: {}, connect(to) {inputs.push(to);}};
    assert.equal(env.window.ChroniquesVoice.connectFxChain(ctx, src, "titan"), 0.92);
    assert.equal(src.playbackRate.value, 0.92);
  }
  assert.equal(inputs[0], inputs[1]);
  assert.deepEqual(made, {gain: 4, delay: 3});
  document.hidden = true;
  document.visibilitychange();
  assert.equal(signals.at(-1), "voice_off");
  console.log("Voix télé OK");
})();
