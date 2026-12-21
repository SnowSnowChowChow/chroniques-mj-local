const fs = require("node:fs");
const assert = require("node:assert/strict");
const Scene = new Function(fs.readFileSync("frontend/scene_audio.js", "utf8") + "\nreturn SceneAudio;")();
const ctx = {
  currentTime: 0,
  createBuffer(channels, n, rate) {
    const data = Array.from({length:channels}, () => new Float32Array(n));
    return {getChannelData: i => data[i], data, rate};
  },
  createBufferSource() {return {connect(){}, start(){}, stop(){this.stopped=true;}};},
  createGain() {return {connect(){}, gain:{setTargetAtTime(v){this.value=v;}}};}
};
const audio = new Scene();
for (const mode of ["wind","fire","rain","depths","battle"]) {
  const prior = audio.current;
  audio.update(ctx,mode,.35,false);
  if (prior) assert(prior.src.stopped);
  const {src,gain} = audio.current;
  for (const channel of src.buffer.data) {
    assert(channel.every(x => Number.isFinite(x) && Math.abs(x)<1));
    assert(channel.some(x=>Math.abs(x)>.01));
    assert.equal(Math.abs(channel.at(-1)),0);
  }
  const normal = gain.gain.value;
  audio.update(ctx,mode,.35,true);
  assert(gain.gain.value < normal);
  assert.equal(audio.current.src,src);
}
assert.equal(Scene.select({combat:{active:true}}),"battle");
assert.equal(Scene.select({current_location:{name:"Auberge"}}),"fire");
audio.update(ctx,"off",0,false);
assert.equal(audio.current,null);
console.log("5 ambiances OK");
