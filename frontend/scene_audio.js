// Ambiances locales. Aucun téléchargement ni décodage pendant les tours.
class SceneAudio {
  static select(snapshot) {
    if (snapshot?.combat?.active) return "battle";
    const place = (snapshot?.current_location?.name || "").toLowerCase();
    if (/auberge|taverne|forge|foyer|saloon/.test(place)) return "fire";
    if (/ruine|crypte|cave|souterrain|tombe|donjon|mine/.test(place)) return "depths";
    if (/pluie|averse|orage/.test((snapshot?.campaign?.weather || "").toLowerCase())) return "rain";
    return "wind";
  }

  constructor() {
    this.current = null;
    this.speaking = false;
  }

  // Deux canaux indépendants, fond filtré et événements courts à enveloppe douce.
  static texture(ctx, mode) {
    const rate = 24000;
    const buffer = ctx.createBuffer(2, rate * 16, rate);
    for (let channel = 0; channel < 2; channel++) {
      const out = buffer.getChannelData(channel);
      let low = 0, mid = 0, burst = 0, pitch = 0;
      const tau = 2 * Math.PI;
      for (let i = 0; i < out.length; i++) {
        const t = i / rate;
        const noise = Math.random() * 2 - 1;
        low += .027 * (noise - low);
        mid += .23 * (noise - mid);
        const swell = .65 + .22 * Math.sin(tau * t / 8 + channel) + .13 * Math.sin(tau * t * 5 / 16);
        let x = low * swell;
        if (mode === "fire") {
          if (Math.random() < .00024) burst = .45;
          burst *= .994;
          x = low * .55 + mid * burst;
        } else if (mode === "rain") {
          if (Math.random() < .001) burst = .19;
          burst *= .989;
          x = mid * (.18 + .12 * swell) + noise * (.035 + burst);
        } else if (mode === "depths") {
          if (Math.random() < .000018) {
            burst = .12;
            pitch = 420 + Math.random() * 380;
          }
          burst *= .9993;
          x = low * .28 + .057 * Math.sin(tau * 55 * t) * swell + burst * Math.sin(tau * pitch * t);
        } else if (mode === "battle") {
          const beat = t % .8;
          const drum = Math.sin(tau * (59 * beat + 4 * (1 - Math.exp(-25 * beat))));
          x += .34 * Math.exp(-9 * beat) * drum + .055 * Math.sin(tau * 82.5 * t) * swell;
        }
        out[i] = x * Math.min(1, i / 600, (out.length - 1 - i) / 600);
      }
    }
    return buffer;
  }

  update(ctx, mode, amount, speaking) {
    if (!ctx) return;
    const now = ctx.currentTime;
    if (this.current && (mode !== this.current.mode || !amount)) {
      const {src, gain} = this.current;
      gain.gain.setTargetAtTime(0, now, .12);
      src.stop(now + .8);
      this.current = null;
    }
    if (!amount) return;
    if (!this.current) {
      const src = ctx.createBufferSource();
      const gain = ctx.createGain();
      gain.gain.value = 0;
      src.buffer = SceneAudio.texture(ctx, mode);
      src.loop = true;
      src.connect(gain);
      gain.connect(ctx.destination);
      src.onended = () => { src.disconnect(); gain.disconnect(); };
      src.start();
      this.current = {mode, src, gain};
    }
    this.current.gain.gain.setTargetAtTime(amount * (speaking ? .07 : .32), now, speaking ? .036 : .38);
  }
}
