/* Lecture des voix du MJ et des PNJ sur PC et télé. */
window.ChroniquesVoice = (() => {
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

  // Échos très courts du titan : une seule chaîne par contexte, pour qu'ils se prolongent d'un paquet à l'autre.
  const titans = new WeakMap();
  function titanInput(ctx) {
    let input = titans.get(ctx);
    if (input) return input;
    input = ctx.createGain();
    const out = ctx.createBiquadFilter();
    out.type = "lowshelf";
    out.frequency.value = 130;
    out.gain.value = 2.5;
    out.connect(ctx.destination);
    for (const [seconds, level] of [[0, 0.8], [0.0073, 0.28], [0.0119, 0.196]]) {
      const delay = ctx.createDelay(0.05);
      delay.delayTime.value = seconds;
      const gain = ctx.createGain();
      gain.gain.value = level;
      input.connect(delay);
      delay.connect(gain);
      gain.connect(out);
    }
    titans.set(ctx, input);
    return input;
  }

  function connectFxChain(ctx, src, fx) {
    const key = fx || "none";
    if (key === "titan") {
      src.playbackRate.value = 0.92;
      src.connect(titanInput(ctx));
      return 0.92;
    }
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

  // Chaque paquet reprend exactement à la fin du précédent, même si le réseau les groupe.
  function stream(ctx) {
    let next = 0;
    const active = new Set();
    return {
      play(evt) {
        const samples = decodeBase64Pcm16(evt.pcm_b64);
        const buf = ctx.createBuffer(1, samples.length, evt.sr || 24000);
        buf.copyToChannel(samples, 0);
        const src = ctx.createBufferSource();
        src.buffer = buf;
        const rate = connectFxChain(ctx, src, evt.fx);
        const start = Math.max(ctx.currentTime + 0.045, next);
        const duration = buf.duration / rate;
        src.onended = () => active.delete(src);
        src.start(start);
        active.add(src);
        next = start + duration;
        return duration;
      },
      stop() {
        for (const src of active) {
          try { src.stop(); } catch {}
        }
        active.clear();
        next = 0;
      },
    };
  }
  return { decodeBase64Pcm16, connectFxChain, stream };
})();
