/* Décors et portraits de l'écran télé, dessinés en SVG. Rien n'est téléchargé ni généré par un modèle :
   un même nom donne toujours le même visage, un même lieu toujours le même décor. */
(() => {
  "use strict";

  const random = (seed) => {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  };
  const hash = (text) => [...String(text)].reduce((h, ch) => Math.imul(h ^ ch.codePointAt(0), 16777619) >>> 0, 2166136261);
  const pick = (r, list) => list[Math.floor(r() * list.length)];
  const mix = (a, b, t) => {
    const at = (c, i) => parseInt(c.slice(1 + i * 2, 3 + i * 2), 16);
    return "#" + [0, 1, 2].map((i) => Math.round(at(a, i) + (at(b, i) - at(a, i)) * t).toString(16).padStart(2, "0")).join("");
  };
  const dark = (c, t) => mix(c, "#07080d", t);
  const light = (c, t) => mix(c, "#fff3dc", t);
  const fix = (n) => Math.round(n * 10) / 10;

  // ===================== PORTRAITS =====================

  const SPECIES = {
    humain: { w: 104, h: 292, jaw: 74, skins: ["#e3b08c", "#d39b74", "#b97b54", "#8d5a3b", "#6b432d", "#ecc3a4"], eyes: ["#5b7f94", "#6b4a2c", "#4f6b48", "#3f3026"] },
    elfe: { w: 94, h: 306, jaw: 52, skins: ["#ecd0b6", "#dcc0aa", "#c9a48a", "#a9b8b4"], eyes: ["#7fc7a6", "#8fb7e6", "#c9a6f0"] },
    nain: { w: 126, h: 262, jaw: 104, skins: ["#d99f78", "#c88762", "#a9684a"], eyes: ["#5b7f94", "#6b4a2c"] },
    gobelin: { w: 120, h: 238, jaw: 58, skins: ["#7f9a4c", "#6d8a4f", "#93a055", "#5f7d52"], eyes: ["#f0c33c", "#ff8f3a"] },
    geant: { w: 138, h: 316, jaw: 122, skins: ["#a3876d", "#8f8a7a", "#b08263", "#7d8f7b"], eyes: ["#d8a03a", "#c9d6d8"] },
    spectre: { w: 100, h: 304, jaw: 60, skins: ["#9fc8cf", "#a9bfe0"], eyes: ["#e9ffff"] },
    ondine: { w: 96, h: 300, jaw: 54, skins: ["#7fb9b8", "#6fa6bd"], eyes: ["#d6fff2", "#ffe9a8"] },
    robot: { w: 104, h: 288, jaw: 84, skins: ["#a9b2bb", "#8c959e"], eyes: ["#5fe0ff", "#ff6a4d"] },
  };
  const HAIR = ["#2a211d", "#46301f", "#6f4526", "#9a6a35", "#c79a55", "#8c3b20", "#1d1c22"];
  const CLOTH = {
    voyageur: "#54483a", mage: "#3b2f5c", pretre: "#5b5348", pirate: "#5a2027", forgeron: "#4a3425", tavernier: "#6a4a31",
    soldat: "#4a5360", noble: "#5b1f3d", herboriste: "#38543a", ombre: "#23262e", paysan: "#6b5a3a", marchand: "#6a4b1f",
  };
  const CX = 300;

  function headPath(w, h, jaw, top) {
    const side = (s) => `C${CX + s * w * 1.02} ${top} ${CX + s * w * 1.1} ${top + h * 0.3} ${CX + s * w} ${top + h * 0.52}
      C${CX + s * w * 0.95} ${top + h * 0.72} ${CX + s * jaw * 1.02} ${top + h * 0.88} ${CX + s * jaw * 0.42} ${top + h}`;
    return `M${CX} ${top} ${side(1)} Q${CX} ${top + h * 1.045} ${CX - jaw * 0.42} ${top + h}
      C${CX - jaw * 1.02} ${top + h * 0.88} ${CX - w * 0.95} ${top + h * 0.72} ${CX - w} ${top + h * 0.52}
      C${CX - w * 1.1} ${top + h * 0.3} ${CX - w * 1.02} ${top} ${CX} ${top}Z`;
  }

  function eyes(p, mood, y, dx, size, glow) {
    const tilt = mood === "dur" ? 13 : mood === "vif" ? -3 : 3;
    return [-1, 1].map((s) => {
      const x = CX + s * dx;
      const raised = mood === "vif" && s === 1 ? -12 : 0;
      const shape = `M${x - size} ${y + 2} Q${x - size * 0.2} ${y - size * 0.72} ${x + size} ${y - s * 2} Q${x} ${y + size * 0.62} ${x - size} ${y + 2}Z`;
      const brow = y - size * 1.25 + raised;
      return `<path d="${shape}" fill="${glow ? dark(p.skin, 0.65) : "#efe6d8"}"/>
        <circle cx="${x}" cy="${y - 1}" r="${size * 0.46}" fill="${p.eye}"/>
        <circle cx="${x}" cy="${y - 1}" r="${size * (glow ? 0.12 : 0.22)}" fill="#0a0808"/>
        <circle cx="${x - size * 0.16}" cy="${y - size * 0.22}" r="${size * 0.1}" fill="#fff"/>
        <path d="M${x - size * 1.06} ${y + 2} Q${x - size * 0.2} ${y - size * 0.86} ${x + size * 1.06} ${y - s * 2}" stroke="${dark(p.skin, 0.78)}" stroke-width="${p.woman ? 7 : 5}" fill="none" stroke-linecap="round"/>
        <path d="M${x - s * size * 1.05} ${brow + tilt} Q${x} ${brow - 9} ${x + s * size * 1.3} ${brow + (mood === "dur" ? -7 : 5)}" stroke="${p.brow}" stroke-width="${p.woman ? 8 : 14}" fill="none" stroke-linecap="round"/>`;
    }).join("");
  }

  function face(p, look, s, top) {
    const eyeY = top + s.h * 0.5;
    const noseY = top + s.h * 0.7;
    const mouthY = top + s.h * 0.825;
    const shade = dark(p.skin, 0.42);
    const goblin = look.species === "gobelin";
    const big = look.species === "geant" || look.species === "nain";
    const nw = goblin ? 20 : big ? 31 : p.woman ? 15 : 22;
    const tip = goblin ? noseY + 32 : noseY;
    const nose = look.species === "robot" ? "" : `
      <path d="M${CX - 5} ${eyeY - 6} Q${CX + 4} ${noseY - 26} ${CX - nw * 0.6} ${tip - 6} Q${CX - nw} ${tip + 9} ${CX - 4} ${tip + 11} Q${CX + nw} ${tip + 10} ${CX + nw * 0.85} ${tip - 6} Q${CX + 15} ${noseY - 32} ${CX + 13} ${eyeY - 4}Z" fill="${shade}" opacity="0.5"/>
      <path d="M${CX - nw * 0.8} ${tip + 6} Q${CX} ${tip + 17} ${CX + nw * 0.8} ${tip + 6}" stroke="${dark(p.skin, 0.68)}" stroke-width="5" fill="none" stroke-linecap="round"/>`;
    const mw = goblin ? 62 : p.woman ? 31 : 38;
    const smile = look.mood === "vif" ? 11 : look.mood === "dur" ? -8 : 3;
    const mouth = look.species === "robot"
      ? `<path d="M${CX - 34} ${mouthY}h68M${CX - 26} ${mouthY + 14}h52" stroke="#20262c" stroke-width="6"/>`
      : `<path d="M${CX - mw} ${mouthY - smile * 0.6} Q${CX} ${mouthY + smile} ${CX + mw} ${mouthY - smile * (look.mood === "vif" ? 1.5 : 0.6)}" stroke="${dark(p.skin, 0.74)}" stroke-width="6" fill="none" stroke-linecap="round"/>
        <path d="M${CX - mw * 0.7} ${mouthY + 3} Q${CX} ${mouthY + 21 + smile} ${CX + mw * 0.7} ${mouthY + 3} Q${CX} ${mouthY + 7} ${CX - mw * 0.7} ${mouthY + 3}" fill="${mix(p.skin, p.woman ? "#9c2f3a" : "#7a3a33", p.woman ? 0.62 : 0.4)}"/>`;
    const fangs = goblin ? `<path d="M${CX - 40} ${mouthY + 2}l7 17 8-16M${CX + 28} ${mouthY + 2}l7 16 7-17" fill="#eee3c4"/>`
      : look.species === "geant" ? `<path d="M${CX - 34} ${mouthY + 5}l8-27 10 26ZM${CX + 34} ${mouthY + 5}l-8-27-10 26Z" fill="#e8dcbc"/>` : "";
    const old = look.old ? `<g stroke="${dark(p.skin, 0.55)}" stroke-width="3.5" fill="none" opacity="0.75" stroke-linecap="round">
      <path d="M${CX - 50} ${top + s.h * 0.25}q50-13 100 0M${CX - 42} ${top + s.h * 0.31}q42-11 84 0"/>
      <path d="M${CX - 38} ${noseY + 2}q-20 18-17 40M${CX + 38} ${noseY + 2}q20 18 17 40M${CX - s.w * 0.68} ${eyeY + 22}q24 13 46 3M${CX + s.w * 0.68} ${eyeY + 22}q-24 13-46 3"/></g>` : "";
    const scar = p.scar ? `<path d="M${CX + s.w * 0.4} ${eyeY - 44}l-13 96" stroke="${light(p.skin, 0.4)}" stroke-width="5" opacity="0.75" stroke-linecap="round"/>` : "";
    const glow = goblin || ["spectre", "ondine", "robot"].includes(look.species);
    return `<path d="M${CX - s.w * 0.8} ${eyeY - 4}q${s.w * 0.36}-34 ${s.w * 0.68} 6q-${s.w * 0.3} 30-${s.w * 0.68}-6ZM${CX + s.w * 0.8} ${eyeY - 4}q-${s.w * 0.36}-34-${s.w * 0.68} 6q${s.w * 0.3} 30 ${s.w * 0.68}-6Z" fill="${shade}" opacity="0.45"/>
      ${nose}${old}${eyes(p, look.mood, eyeY, s.w * 0.44, goblin ? 30 : p.woman ? 25 : 22, glow)}${mouth}${fangs}${scar}`;
  }

  function hairBack(p, look, s, top) {
    if (!p.long) return "";
    const low = look.species === "ondine" ? 690 : 600;
    return `<path d="M${CX} ${top - 32} C${CX + s.w * 1.6} ${top - 34} ${CX + s.w * 1.45} ${top + 190} ${CX + s.w * 1.5} ${low} Q${CX + s.w} ${low + 34} ${CX + s.w * 0.5} ${low - 30}
      L${CX - s.w * 0.5} ${low - 30} Q${CX - s.w} ${low + 34} ${CX - s.w * 1.5} ${low} C${CX - s.w * 1.45} ${top + 190} ${CX - s.w * 1.6} ${top - 34} ${CX} ${top - 32}Z" fill="${dark(p.hair, 0.35)}"/>`;
  }

  function hairFront(p, look, s, top) {
    if (p.bald || look.species === "robot") return "";
    const h = p.hair;
    const w = s.w;
    const strands = [0.2, 0.45, 0.7].map((t) => `M${CX - w * t} ${top - 12 + t * 20}q${-w * 0.2} 34 ${-w * 0.34} ${70 + t * 20}M${CX + w * t} ${top - 12 + t * 20}q${w * 0.2} 34 ${w * 0.3} ${66 + t * 20}`).join("");
    const cap = p.style === 0
      ? `M${CX - w * 1.07} ${top + s.h * 0.45} C${CX - w * 1.32} ${top - 20} ${CX - w * 0.6} ${top - 52} ${CX} ${top - 46} C${CX + w * 0.7} ${top - 52} ${CX + w * 1.32} ${top - 14} ${CX + w * 1.07} ${top + s.h * 0.45}
         Q${CX + w * 1.0} ${top + s.h * 0.24} ${CX + w * 0.6} ${top + s.h * 0.17} Q${CX} ${top + s.h * 0.1} ${CX - w * 0.5} ${top + s.h * 0.2} Q${CX - w * 0.95} ${top + s.h * 0.26} ${CX - w * 1.07} ${top + s.h * 0.45}Z`
      : p.style === 1
        ? `M${CX - w * 1.08} ${top + s.h * 0.48} C${CX - w * 1.36} ${top - 26} ${CX - w * 0.5} ${top - 58} ${CX + 12} ${top - 46} C${CX + w * 0.9} ${top - 50} ${CX + w * 1.3} ${top + 6} ${CX + w * 1.08} ${top + s.h * 0.48}
           Q${CX + w * 1.02} ${top + s.h * 0.2} ${CX - w * 0.12} ${top + s.h * 0.08} Q${CX - w * 0.95} ${top + s.h * 0.2} ${CX - w * 1.08} ${top + s.h * 0.48}Z`
        : `M${CX - w * 1.08} ${top + s.h * 0.46} l${-w * 0.16} -50 l${w * 0.1} -10 l${-w * 0.06} -56 l${w * 0.28} 6 l${w * 0.08} -50 l${w * 0.34} 24 l${w * 0.3} -38 l${w * 0.32} 32 l${w * 0.36} -16 l${w * 0.1} 48 l${w * 0.26} 10 l${-w * 0.04} 50 l${w * 0.06} 50
           Q${CX + w * 0.98} ${top + s.h * 0.24} ${CX + w * 0.5} ${top + s.h * 0.2} L${CX + w * 0.2} ${top + s.h * 0.12} L${CX - w * 0.1} ${top + s.h * 0.21} L${CX - w * 0.55} ${top + s.h * 0.15} Q${CX - w} ${top + s.h * 0.26} ${CX - w * 1.08} ${top + s.h * 0.46}Z`;
    return `<path d="${cap}" fill="${h}"/><path d="${strands}" stroke="${light(h, 0.2)}" stroke-width="4" fill="none" opacity="0.4" stroke-linecap="round"/>`;
  }

  function beard(p, s, top) {
    if (!p.beard) return "";
    const y = top + s.h * 0.56;
    const w = s.w;
    const moustache = `<path d="M${CX} ${top + s.h * 0.745} Q${CX - 34} ${top + s.h * 0.72} ${CX - 62} ${top + s.h * 0.84} Q${CX - 26} ${top + s.h * 0.81} ${CX} ${top + s.h * 0.785} Q${CX + 26} ${top + s.h * 0.81} ${CX + 62} ${top + s.h * 0.84} Q${CX + 34} ${top + s.h * 0.72} ${CX} ${top + s.h * 0.745}Z" fill="${p.hair}"/>`;
    if (p.beard === 1) return moustache;
    const drop = { 2: 34, 3: 96, 4: 210 }[p.beard];
    const chin = top + s.h + drop;
    const full = `<path d="M${CX - w * 1.02} ${y} C${CX - w * 0.98} ${top + s.h * 0.8} ${CX - w * 0.86} ${chin - 30} ${CX - w * 0.2} ${chin} Q${CX} ${chin + 12} ${CX + w * 0.2} ${chin} C${CX + w * 0.86} ${chin - 30} ${CX + w * 0.98} ${top + s.h * 0.8} ${CX + w * 1.02} ${y}
      Q${CX + w * 0.86} ${top + s.h * 0.76} ${CX + w * 0.52} ${top + s.h * 0.765} Q${CX} ${top + s.h * 0.7} ${CX - w * 0.52} ${top + s.h * 0.765} Q${CX - w * 0.86} ${top + s.h * 0.76} ${CX - w * 1.02} ${y}Z" fill="${dark(p.hair, 0.12)}"/>
      <path d="M${CX - 38} ${top + s.h * 0.84}q38-15 76 0q-38 24-76 0Z" fill="${dark(p.skin, 0.62)}"/>
      <path d="${[-0.6, -0.3, 0, 0.3, 0.6].map((t) => `M${CX + w * t} ${top + s.h * (0.98 - Math.abs(t) * 0.12)}q${-t * 20} ${drop * 0.5} ${-t * 46} ${drop * 0.8}`).join("")}" stroke="${light(p.hair, 0.22)}" stroke-width="4" opacity="0.45" fill="none"/>`;
    const rings = p.beard === 4 ? `<path d="M${CX - 24} ${chin - 40}h48M${CX - 20} ${chin - 26}h40" stroke="#d8a94c" stroke-width="8"/>` : "";
    return full + moustache + rings;
  }

  function ears(p, look, s, top) {
    const y = top + s.h * 0.5;
    const c = dark(p.skin, 0.14);
    const inner = dark(p.skin, 0.45);
    const long = { elfe: 62, gobelin: 128, ondine: 46 }[look.species];
    if (look.species === "robot") return [-1, 1].map((d) => `<rect x="${CX + d * s.w - 16}" y="${y - 38}" width="32" height="76" rx="9" fill="#5a646e"/>`).join("");
    return [-1, 1].map((d) => {
      const x = CX + d * s.w * 0.95;
      return long
        ? `<path d="M${x} ${y - 34} Q${x + d * long * 0.6} ${y - 58} ${x + d * long} ${y - (look.species === "gobelin" ? 46 : 96)} Q${x + d * long * 0.7} ${y + 12} ${x} ${y + 36}Z" fill="${c}"/>
           <path d="M${x + d * 6} ${y - 16} Q${x + d * long * 0.5} ${y - 38} ${x + d * long * 0.78} ${y - (look.species === "gobelin" ? 40 : 72)} Q${x + d * long * 0.5} ${y} ${x + d * 6} ${y + 18}Z" fill="${inner}" opacity="0.6"/>`
        : `<ellipse cx="${x + d * 5}" cy="${y + 4}" rx="17" ry="33" fill="${c}"/><ellipse cx="${x + d * 7}" cy="${y + 4}" rx="8" ry="19" fill="${inner}" opacity="0.6"/>`;
    }).join("");
  }

  function clothes(p, look, s) {
    const c = p.cloth;
    const wide = look.species === "geant" ? 296 : look.species === "nain" ? 262 : look.species === "gobelin" ? 196 : p.woman ? 204 : 238;
    const y = 545;
    const body = `<path d="M${CX - 62} ${y - 22} Q${CX - wide * 0.72} ${y + 8} ${CX - wide} ${y + 108} L${CX - wide - 22} 780 H${CX + wide + 22} L${CX + wide} ${y + 108} Q${CX + wide * 0.72} ${y + 8} ${CX + 62} ${y - 22} Q${CX} ${y + 30} ${CX - 62} ${y - 22}Z" fill="url(#cloth)"/>`;
    const collar = `<path d="M${CX - 66} ${y - 26} L${CX - 8} ${y + 92} L${CX - 92} ${y + 60}ZM${CX + 66} ${y - 26} L${CX + 8} ${y + 92} L${CX + 92} ${y + 60}Z" fill="${light(c, 0.13)}"/>`;
    const shirt = `<path d="M${CX - 58} ${y - 20} Q${CX} ${y + 34} ${CX + 58} ${y - 20} L${CX} ${y + 104}Z" fill="${light(c, 0.55)}"/>`;
    const extra = {
      soldat: `<path d="M${CX - wide} ${y + 104} Q${CX - wide * 0.86} ${y + 4} ${CX - 92} ${y + 2} Q${CX - 112} ${y + 96} ${CX - wide * 0.7} ${y + 158}ZM${CX + wide} ${y + 104} Q${CX + wide * 0.86} ${y + 4} ${CX + 92} ${y + 2} Q${CX + 112} ${y + 96} ${CX + wide * 0.7} ${y + 158}Z" fill="#8d99a6" stroke="#39424d" stroke-width="5"/>
        <path d="M${CX - 104} ${y + 26} Q${CX} ${y + 74} ${CX + 104} ${y + 26} L${CX + 128} 780 H${CX - 128}Z" fill="#717d8b" stroke="#39424d" stroke-width="5"/><path d="M${CX} ${y + 54}V780" stroke="#aab6c2" stroke-width="6"/>`,
      noble: `${collar}${shirt}<path d="M${CX - 118} ${y + 34} Q${CX} ${y + 154} ${CX + 118} ${y + 34}" stroke="#e0b252" stroke-width="13" fill="none"/><circle cx="${CX}" cy="${y + 104}" r="21" fill="#b7324a" stroke="#e0b252" stroke-width="8"/>`,
      tavernier: `${shirt}<path d="M${CX - 96} ${y + 20} L${CX - 82} 780 H${CX + 82} L${CX + 96} ${y + 20} L${CX + 76} ${y + 20} L${CX + 58} ${y + 108} H${CX - 58} L${CX - 76} ${y + 20}Z" fill="#cbb994"/>`,
      forgeron: `<path d="M${CX - 100} ${y + 14} L${CX - 100} 780 H${CX + 100} L${CX + 100} ${y + 14} L${CX + 74} ${y + 10} L${CX + 62} ${y + 92} H${CX - 62} L${CX - 74} ${y + 10}Z" fill="#7a5130" stroke="#3a2415" stroke-width="5"/><g fill="#d8a94c"><circle cx="${CX - 80}" cy="${y + 98}" r="8"/><circle cx="${CX + 80}" cy="${y + 98}" r="8"/></g>`,
      mage: `<path d="M${CX - 104} ${y} Q${CX} ${y + 120} ${CX + 104} ${y} L${CX + 44} 780 H${CX - 44}Z" fill="${light(c, 0.12)}"/><path d="M${CX - 104} ${y} Q${CX - 32} ${y + 90} ${CX - 44} 780M${CX + 104} ${y} Q${CX + 32} ${y + 90} ${CX + 44} 780" stroke="${p.accent}" stroke-width="8" fill="none"/><path d="M${CX} ${y + 80}l17 27-17 27-17-27Z" fill="${p.accent}"/>`,
      pretre: `${shirt}<path d="M${CX} ${y + 74}v92M${CX - 28} ${y + 102}h56" stroke="#d8b25c" stroke-width="12"/>`,
      pirate: `${collar}${shirt}<path d="M${CX - wide * 0.84} ${y + 62} L${CX + 96} 780" stroke="#c79a4b" stroke-width="22"/>`,
      herboriste: `${shirt}<path d="M${CX - 110} ${y + 16} Q${CX} ${y + 128} ${CX + 110} ${y + 16}" stroke="#a9c77a" stroke-width="9" fill="none"/><g fill="#8fb562"><ellipse cx="${CX - 40}" cy="${y + 66}" rx="10" ry="20" transform="rotate(30 ${CX - 40} ${y + 66})"/><ellipse cx="${CX + 6}" cy="${y + 78}" rx="10" ry="20"/><ellipse cx="${CX + 50}" cy="${y + 60}" rx="10" ry="20" transform="rotate(-34 ${CX + 50} ${y + 60})"/></g>`,
      ombre: `<path d="M${CX - 118} ${y + 8} Q${CX} ${y + 92} ${CX + 118} ${y + 8} Q${CX + 112} ${y + 104} ${CX} ${y + 124} Q${CX - 112} ${y + 104} ${CX - 118} ${y + 8}Z" fill="${light(c, 0.1)}"/>`,
      marchand: `${collar}${shirt}<path d="M${CX - 34} ${y + 116}q34 34 68 0" stroke="#e0b252" stroke-width="6" fill="none"/>`,
    }[look.outfit] || collar + shirt;
    return body + extra;
  }

  function headgear(p, look, s, top) {
    const w = s.w;
    if (look.species === "robot") return `<path d="M${CX} ${top + 4}v-62" stroke="#5a646e" stroke-width="9"/><circle cx="${CX}" cy="${top - 62}" r="12" fill="${p.eye}"/>`;
    if (p.hood) {
      const c = p.cloth;
      return `<path d="M${CX} ${top - 74} C${CX + w * 1.75} ${top - 66} ${CX + w * 1.75} ${top + s.h * 0.72} ${CX + w * 1.26} 610 Q${CX + w * 0.92} 566 ${CX + w * 0.9} ${top + s.h * 0.82} C${CX + w * 1.26} ${top + s.h * 0.4} ${CX + w * 0.94} ${top - 2} ${CX} ${top + 4}
        C${CX - w * 0.94} ${top - 2} ${CX - w * 1.26} ${top + s.h * 0.4} ${CX - w * 0.9} ${top + s.h * 0.82} Q${CX - w * 0.92} 566 ${CX - w * 1.26} 610 C${CX - w * 1.75} ${top + s.h * 0.72} ${CX - w * 1.75} ${top - 66} ${CX} ${top - 74}Z" fill="${c}"/>
        <path d="M${CX} ${top + 4} C${CX + w * 0.94} ${top - 2} ${CX + w * 1.26} ${top + s.h * 0.4} ${CX + w * 0.9} ${top + s.h * 0.82}M${CX} ${top + 4} C${CX - w * 0.94} ${top - 2} ${CX - w * 1.26} ${top + s.h * 0.4} ${CX - w * 0.9} ${top + s.h * 0.82}" stroke="${look.outfit === "mage" ? p.accent : light(c, 0.24)}" stroke-width="9" fill="none"/>`;
    }
    if (look.outfit === "pirate") {
      return `<path d="M${CX - w * 1.75} ${top + 44} Q${CX - w * 1.1} ${top - 98} ${CX} ${top - 98} Q${CX + w * 1.1} ${top - 98} ${CX + w * 1.75} ${top + 44} Q${CX} ${top - 6} ${CX - w * 1.75} ${top + 44}Z" fill="#221c22" stroke="#c79a4b" stroke-width="8"/><path d="M${CX - 20} ${top - 42}a20 20 0 1 1 40 0v14h-40ZM${CX - 30} ${top - 18}l60 14M${CX + 30} ${top - 18}l-60 14" fill="#e8dfc8" stroke="#e8dfc8" stroke-width="6"/>`;
    }
    if (look.outfit === "noble") {
      return `<path d="M${CX - w * 1.04} ${top + 42} Q${CX} ${top + 2} ${CX + w * 1.04} ${top + 42}" stroke="#e0b252" stroke-width="12" fill="none"/><path d="M${CX} ${top + 2}l13 19-13 21-13-21Z" fill="${p.accent}" stroke="#e0b252" stroke-width="4"/>`;
    }
    if (look.outfit === "soldat" && p.helmet) {
      return `<path d="M${CX - w * 1.14} ${top + s.h * 0.36} C${CX - w * 1.24} ${top - 58} ${CX - w * 0.5} ${top - 82} ${CX} ${top - 82} C${CX + w * 0.5} ${top - 82} ${CX + w * 1.24} ${top - 58} ${CX + w * 1.14} ${top + s.h * 0.36} Q${CX} ${top + s.h * 0.24} ${CX - w * 1.14} ${top + s.h * 0.36}Z" fill="#8794a2" stroke="#343d48" stroke-width="6"/>
        <path d="M${CX - 11} ${top + s.h * 0.27}h22l-5 ${s.h * 0.3}h-12Z" fill="#9aa7b4" stroke="#343d48" stroke-width="4"/><path d="M${CX} ${top - 80}V${top + s.h * 0.27}" stroke="#c3ced8" stroke-width="9"/>`;
    }
    if (look.outfit === "paysan") {
      return `<ellipse cx="${CX}" cy="${top + 34}" rx="${w * 1.85}" ry="30" fill="#b08d4c"/><path d="M${CX - w} ${top + 30} Q${CX - w * 0.9} ${top - 78} ${CX} ${top - 80} Q${CX + w * 0.9} ${top - 78} ${CX + w} ${top + 30} Q${CX} ${top + 54} ${CX - w} ${top + 30}Z" fill="#c6a25c"/><path d="M${CX - w} ${top + 26} Q${CX} ${top + 50} ${CX + w} ${top + 26}" stroke="#6e4b26" stroke-width="13" fill="none"/>`;
    }
    if (look.outfit === "herboriste") {
      return `<path d="M${CX - w * 1.12} ${top + s.h * 0.34} C${CX - w * 1.2} ${top - 46} ${CX - w * 0.5} ${top - 60} ${CX} ${top - 60} C${CX + w * 0.5} ${top - 60} ${CX + w * 1.2} ${top - 46} ${CX + w * 1.12} ${top + s.h * 0.34} Q${CX} ${top + 14} ${CX - w * 1.12} ${top + s.h * 0.34}Z" fill="${light(p.cloth, 0.22)}"/>`;
    }
    return "";
  }

  // Une bête ou une créature inconnue reste une silhouette : mieux vaut l'imaginer que la montrer mal.
  function beast(accent) {
    return `<path d="M60 780 Q70 560 150 470 L128 300 L214 372 Q300 326 386 372 L472 300 L450 470 Q530 560 540 780Z" fill="#0b0c12"/>
      <path d="M150 470 L128 300 L214 372" stroke="${accent}" stroke-width="5" fill="none" opacity="0.6"/>
      <path d="M212 468l58 24-50 12ZM388 468l-58 24 50 12Z" fill="#ffcf5a"/>
      <path d="M232 604q68 40 136 0l-12 30-16-15-17 24-23-21-23 21-17-24-16 15Z" fill="#d9d0bb"/>`;
  }

  /** Quelqu'un que l'on entend sans le voir : l'appareil, et le nom de celui qui parle. */
  function device(kind, name = "") {
    const safe = (s) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
    const lines = [];
    for (const word of String(name).split(/\s+/)) {
      const last = lines[lines.length - 1];
      if (last && (last + word).length < 13) lines[lines.length - 1] = `${last} ${word}`; else lines.push(word);
    }
    const shown = lines.slice(0, 3);
    const size = Math.min(40, 400 / Math.max(8, ...shown.map((l) => l.length)));
    const bars = (x, y, n, gap) => Array.from({ length: n }, (_, i) => {
      const h = 14 + 46 * Math.abs(Math.sin(i * 1.7 + 0.6));
      return `<rect x="${x + i * gap}" y="${y - h / 2}" width="${gap * 0.5}" height="${h}" rx="${gap * 0.25}" fill="#7fe3d4"/>`;
    }).join("");
    const waves = (x, side) => [0, 1, 2].map((i) => `<path d="M${x + side * i * 24} ${300 - 44 - i * 22}q${side * (22 + i * 8)} ${44 + i * 22} 0 ${88 + i * 44}"
      fill="none" stroke="#7fe3d4" stroke-width="9" stroke-linecap="round" opacity="${0.9 - i * 0.27}"/>`).join("");
    const body = kind === "speaker"
      ? `<rect x="190" y="110" width="220" height="380" rx="26" fill="#23262f" stroke="#59606f" stroke-width="8"/>
         <circle cx="300" cy="205" r="46" fill="#12141a" stroke="#59606f" stroke-width="8"/><circle cx="300" cy="205" r="15" fill="#59606f"/>
         <circle cx="300" cy="365" r="86" fill="#12141a" stroke="#59606f" stroke-width="10"/><circle cx="300" cy="365" r="52" fill="#1b1e27"/><circle cx="300" cy="365" r="24" fill="#59606f"/>`
      : `<g transform="rotate(-4 300 300)"><rect x="165" y="40" width="270" height="520" rx="42" fill="#15171e" stroke="#69707f" stroke-width="8"/>
         <rect x="183" y="60" width="234" height="480" rx="28" fill="url(#lueur)"/><rect x="262" y="72" width="76" height="12" rx="6" fill="#15171e"/>
         <text x="300" y="130" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="21" fill="#a9c7d6">Appel en cours</text>
         ${shown.map((l, i) => `<text x="300" y="${215 + (i - (shown.length - 1) / 2) * size * 1.15}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif"
            font-weight="700" font-size="${size}" fill="#fff">${safe(l)}</text>`).join("")}
         ${bars(208, 345, 12, 15.6)}
         <circle cx="300" cy="462" r="40" fill="#d8453f"/><path d="M276 470q24-20 48 0l-4 11-13-4v-8q-7-2-14 0v8l-13 4z" fill="#fff"/></g>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 600" width="600" height="600"><defs><linearGradient id="lueur" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#16414f"/><stop offset="1" stop-color="#0c1620"/></linearGradient></defs>${waves(470, 1)}${waves(130, -1)}${body}</svg>`;
  }

  function portrait(look, color = "#d4a853") {
    const r = random(look.seed || 1);
    const s = SPECIES[look.species] || SPECIES.humain;
    const accent = /^#[0-9a-f]{6}$/i.test(color) ? color : "#d4a853";
    const woman = Boolean(look.woman);
    const ghost = look.species === "spectre";
    const p = {
      woman, accent, skin: pick(r, s.skins), eye: pick(r, s.eyes), hair: pick(r, HAIR), style: Math.floor(r() * 3),
      scar: r() < 0.28 && !woman, cloth: mix(CLOTH[look.outfit] || CLOTH.voyageur, accent, 0.16),
      hood: ["mage", "ombre"].includes(look.outfit) || (look.outfit === "pretre" && r() < 0.6),
      helmet: r() < 0.55 && !woman && look.species !== "geant", beard: 0, bald: false, long: false,
    };
    if (look.old) p.hair = pick(r, ["#c9c5bd", "#a8a49c", "#e4e0d8"]);
    if (look.species === "ondine") p.hair = "#2f6f7c";
    if (look.species === "elfe") p.hair = pick(r, ["#e6d3a0", "#c8b9a0", "#3a2a24", "#d9dfe6"]);
    if (ghost) p.hair = "#c9e8ee";
    p.brow = dark(p.hair, look.old || ghost ? 0.3 : 0.42);
    p.long = woman || (look.species === "elfe") || r() < 0.18;
    if (!woman && !["elfe", "gobelin", "ondine", "robot"].includes(look.species)) {
      p.beard = look.species === "nain" ? 4 : pick(r, look.old ? [2, 3, 3] : [0, 0, 1, 2, 2, 3]);
      p.bald = look.species === "geant" ? r() < 0.7 : look.species !== "nain" && r() < 0.16;
    }
    if (look.species === "gobelin") p.bald = r() < 0.65;
    const top = 500 - s.h;
    const head = headPath(s.w, s.h, woman ? s.jaw * 0.8 : s.jaw, top);
    const neckW = woman ? 40 : look.species === "geant" ? 92 : 58;
    const defs = `<defs>
      <radialGradient id="aura" cx="50%" cy="44%" r="62%"><stop offset="0" stop-color="${mix(accent, "#1a1d29", 0.42)}"/><stop offset="0.62" stop-color="${mix(accent, "#10121b", 0.84)}"/><stop offset="1" stop-color="#090a10"/></radialGradient>
      <linearGradient id="skin" x1="0" x2="1" y1="0.1" y2="0.6"><stop offset="0" stop-color="${light(p.skin, 0.2)}"/><stop offset="0.5" stop-color="${p.skin}"/><stop offset="1" stop-color="${dark(p.skin, 0.44)}"/></linearGradient>
      <linearGradient id="cloth" x1="0" x2="1"><stop offset="0" stop-color="${light(p.cloth, 0.16)}"/><stop offset="0.55" stop-color="${p.cloth}"/><stop offset="1" stop-color="${dark(p.cloth, 0.5)}"/></linearGradient>
      <linearGradient id="fall" x1="0" x2="1"><stop offset="0.45" stop-color="#05060a" stop-opacity="0"/><stop offset="1" stop-color="#05060a" stop-opacity="0.55"/></linearGradient>
      <linearGradient id="foot" x1="0" x2="0" y1="0" y2="1"><stop offset="0.72" stop-color="#07080d" stop-opacity="0"/><stop offset="1" stop-color="#07080d" stop-opacity="0.92"/></linearGradient>
      <clipPath id="skull"><path d="${head}"/></clipPath></defs>`;
    const figure = look.species === "bete" ? beast(accent) : `<g ${ghost ? 'opacity="0.82"' : ""}>
      ${p.hood ? "" : hairBack(p, look, s, top)}
      <path d="M${CX - neckW} 420 L${CX - neckW - 12} 560 Q${CX} 622 ${CX + neckW + 12} 560 L${CX + neckW} 420Z" fill="${dark(p.skin, 0.32)}"/>
      ${clothes(p, look, s)}${ears(p, look, s, top)}
      <path d="${head}" fill="url(#skin)"/>
      <g clip-path="url(#skull)"><path d="M${CX + s.w * 0.42} ${top} Q${CX + s.w * 0.2} ${top + s.h * 0.5} ${CX + s.w * 0.46} ${top + s.h * 1.1} H${CX + s.w * 1.4} V${top}Z" fill="${dark(p.skin, 0.55)}" opacity="0.3"/></g>
      ${face(p, look, s, top)}${beard(p, s, top)}${p.hood ? "" : hairFront(p, look, s, top)}${headgear(p, look, s, top)}</g>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 760" width="600" height="760">${defs}
      <rect width="600" height="760" fill="url(#aura)"/>${figure}
      <rect width="600" height="760" fill="url(#fall)"/><rect width="600" height="760" fill="url(#foot)"/></svg>`;
  }

  // ===================== DÉCORS =====================

  const W = 1920;
  const H = 1080;
  const SKY = {
    jour: ["#5d7f9c", "#a9bcc0", "#e3d8b8"], aube: ["#3b4a70", "#b07a83", "#f2bd86"],
    crepuscule: ["#1f2447", "#7b4560", "#e08a55"], nuit: ["#070b1c", "#141d3b", "#2c3a5e"],
  };
  const INK = { jour: "#24302f", aube: "#251f33", crepuscule: "#1b1628", nuit: "#070a14" };

  const vertical = (id, stops) => `<linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1">${stops.map((c, i) => `<stop offset="${fix(i / (stops.length - 1))}" stop-color="${c}"/>`).join("")}</linearGradient>`;
  const glow = (id, color, power = 0.9) => `<radialGradient id="${id}"><stop offset="0" stop-color="${color}" stop-opacity="${power}"/><stop offset="0.35" stop-color="${color}" stop-opacity="${power * 0.38}"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></radialGradient>`;
  const halo = (id, x, y, rad) => `<circle cx="${x}" cy="${y}" r="${rad}" fill="url(#${id})"/>`;

  function ridge(r, y, height, color, step = 120) {
    let d = `M0 ${H} L0 ${fix(y)}`;
    for (let x = step; x <= W + step; x += step) d += ` Q${x - step / 2} ${fix(y - r() * height)} ${x} ${fix(y - r() * height * 0.6)}`;
    return `<path d="${d} L${W} ${H}Z" fill="${color}"/>`;
  }

  function sky(r, at) {
    const night = at === "nuit";
    const c = SKY[at];
    const x = 1180 + r() * 420;
    let stars = "";
    if (night) for (let i = 0; i < 130; i++) stars += `<circle cx="${fix(r() * W)}" cy="${fix(r() * 620)}" r="${fix(0.8 + r() * 2)}" fill="#dfe8ff" opacity="${fix(0.3 + r() * 0.7)}"/>`;
    const orb = night
      ? `${halo("orb", x, 240, 380)}<circle cx="${x}" cy="240" r="62" fill="#eef1f6"/><circle cx="${x + 20}" cy="226" r="11" fill="#c9d0dd"/><circle cx="${x - 20}" cy="258" r="8" fill="#c9d0dd"/>`
      : `${halo("orb", x, at === "jour" ? 230 : 610, 620)}<circle cx="${x}" cy="${at === "jour" ? 230 : 610}" r="58" fill="#fff1cf"/>`;
    let clouds = "";
    for (let i = 0; i < 9; i++) clouds += `<ellipse cx="${fix(r() * W)}" cy="${fix(120 + r() * 400)}" rx="${fix(180 + r() * 300)}" ry="${fix(10 + r() * 24)}" fill="${night ? "#2a3557" : light(c[2], 0.2)}" opacity="${fix(0.15 + r() * 0.24)}"/>`;
    return `<defs>${vertical("sky", c)}${glow("orb", night ? "#a9bde8" : "#ffdf9e", night ? 0.5 : 0.8)}</defs><rect width="${W}" height="${H}" fill="url(#sky)"/>${stars}${orb}${clouds}`;
  }

  const haze = (at, t) => mix(INK[at], SKY[at][1], t);

  function pine(x, y, h, color) {
    let d = "";
    for (let i = 0; i < 5; i++) {
      const w = h * (0.1 + i * 0.045);
      const t = y - h + i * h * 0.17;
      d += `M${fix(x)} ${fix(t)}L${fix(x + w)} ${fix(t + h * 0.27)}H${fix(x - w)}Z`;
    }
    return `<path d="${d}M${fix(x - h * 0.018)} ${fix(y - h * 0.08)}h${fix(h * 0.036)}V${fix(y)}h${fix(-h * 0.036)}Z" fill="${color}"/>`;
  }

  function trunk(r, x, w, color, rim) {
    const lean = (r() - 0.5) * 90;
    let branches = "";
    for (let i = 0; i < 4; i++) {
      const y = 80 + r() * 480;
      const s = r() < 0.5 ? -1 : 1;
      const l = 120 + r() * 220;
      branches += `<path d="M${fix(x + lean * (1 - y / H))} ${fix(y + 40)} q${fix(s * l * 0.5)} -20 ${fix(s * l)} ${fix(-90 - r() * 80)}" stroke="${color}" stroke-width="${fix(w * 0.17)}" fill="none" stroke-linecap="round"/>`;
    }
    return `${branches}<path d="M${fix(x - w * 0.95)} ${H} Q${fix(x - w * 0.4)} 800 ${fix(x - w * 0.42 + lean)} -10 H${fix(x + w * 0.42 + lean)} Q${fix(x + w * 0.4)} 800 ${fix(x + w * 1.05)} ${H}Z" fill="${color}"/>
      <path d="M${fix(x + w * 0.36 + lean)} -10 Q${fix(x + w * 0.34)} 800 ${fix(x + w * 0.8)} ${H}" stroke="${rim}" stroke-width="5" fill="none" opacity="0.4"/>`;
  }

  function house(r, x, y, w, h, color, lit) {
    const roof = h * (0.5 + r() * 0.35);
    let win = "";
    const cols = Math.max(1, Math.floor(w / 62));
    for (let i = 0; i < cols; i++) {
      for (let j = 0; j < Math.max(1, Math.floor(h / 92)); j++) {
        if (r() < 0.62) win += `<path d="M${fix(x + 24 + i * ((w - 40) / cols))} ${fix(y - h + 28 + j * 84)}h22v34h-22Z" fill="${r() < lit ? "#ffc766" : dark(color, 0.45)}"/>`;
      }
    }
    return `<path d="M${fix(x)} ${H}V${fix(y - h)}h${fix(w)}V${H}Z" fill="${color}"/><path d="M${fix(x - 18)} ${fix(y - h + 4)}L${fix(x + w / 2)} ${fix(y - h - roof)}L${fix(x + w + 18)} ${fix(y - h + 4)}Z" fill="${dark(color, 0.34)}"/>
      <path d="M${fix(x + w * 0.68)} ${fix(y - h - roof * 0.92)}h26v${fix(roof * 0.7)}h-26Z" fill="${dark(color, 0.34)}"/>${win}`;
  }

  const floor = (y, a, b) => `<defs>${vertical("floor", [a, b])}</defs><rect y="${y}" width="${W}" height="${H - y}" fill="url(#floor)"/>`;
  function planks(y, color) {
    let d = "";
    for (let i = -14; i <= 14; i++) d += `M${960 + i * 78} ${y}L${960 + i * 230} ${H}`;
    for (let i = 1; i < 5; i++) d += `M0 ${fix(y + (H - y) * (i / 5) ** 1.6)}H${W}`;
    return `<path d="${d}" stroke="${color}" stroke-width="4" fill="none" opacity="0.55"/>`;
  }

  function stones(r, y0, y1, color, line) {
    let out = `<rect y="${y0}" width="${W}" height="${y1 - y0}" fill="${color}"/>`;
    let d = "";
    for (let y = y0, row = 0; y < y1; y += 74, row++) {
      d += `M0 ${y}H${W}`;
      for (let x = (row % 2) * 85 + r() * 20; x < W; x += 170) {
        d += `M${fix(x)} ${y}v74`;
        if (r() < 0.24) out += `<rect x="${fix(x)}" y="${y}" width="168" height="74" fill="${r() < 0.5 ? light(color, 0.08) : dark(color, 0.18)}"/>`;
      }
    }
    return `${out}<path d="${d}" stroke="${line}" stroke-width="5" fill="none" opacity="0.6"/>`;
  }

  function hearth(x, y, w, h, stone) {
    return `<path d="M${x - w * 0.72} ${y}V${y - h * 1.18}H${x + w * 0.72}V${y}Z" fill="${stone}"/><path d="M${x - w * 0.84} ${y - h * 1.18}h${w * 1.68}v-34h${-w * 1.68}Z" fill="${light(stone, 0.12)}"/>
      <path d="M${x - w * 0.42} ${y - h * 1.2}L${x - w * 0.3} 0h${w * 0.6}L${x + w * 0.42} ${y - h * 1.2}Z" fill="${dark(stone, 0.18)}"/>
      <path d="M${x - w * 0.5} ${y}V${y - h * 0.62}Q${x} ${y - h * 1.12} ${x + w * 0.5} ${y - h * 0.62}V${y}Z" fill="#0d0705"/>
      <path d="M${x - w * 0.36} ${y - 8}Q${x - w * 0.42} ${y - h * 0.4} ${x - w * 0.14} ${y - h * 0.62}Q${x - w * 0.12} ${y - h * 0.4} ${x} ${y - h * 0.78}Q${x + w * 0.06} ${y - h * 0.44} ${x + w * 0.2} ${y - h * 0.56}Q${x + w * 0.42} ${y - h * 0.3} ${x + w * 0.34} ${y - 8}Z" fill="#e8651d"/>
      <path d="M${x - w * 0.22} ${y - 8}Q${x - w * 0.2} ${y - h * 0.34} ${x - w * 0.02} ${y - h * 0.5}Q${x + w * 0.24} ${y - h * 0.24} ${x + w * 0.2} ${y - 8}Z" fill="#ffc34d"/>
      <path d="M${x - w * 0.4} ${y - 6}h${w * 0.8}" stroke="#3b2113" stroke-width="22" stroke-linecap="round"/>`;
  }

  function table(x, y, w, color, candle = true) {
    return `<ellipse cx="${x}" cy="${y + 172}" rx="${w * 0.62}" ry="24" fill="#000" opacity="0.4"/><path d="M${x - w * 0.36} ${y}l-22 170h26l26-170ZM${x + w * 0.36} ${y}l22 170h-26l-26-170Z" fill="${dark(color, 0.45)}"/>
      <path d="M${x - w / 2} ${y - 14}h${w}l16 28h${-w - 32}Z" fill="${color}"/><path d="M${x - w / 2 - 16} ${y + 14}h${w + 32}v13h${-w - 32}Z" fill="${dark(color, 0.35)}"/>
      ${candle ? `${halo("warm", x, y - 74, 190)}<path d="M${x - 8} ${y - 12}v-44h16v44Z" fill="#efe2c0"/><path d="M${x} ${y - 88}q13 20 0 32q-13-12 0-32Z" fill="#ffd36b"/>
      <path d="M${x + w * 0.2} ${y - 12}v-40h32v40ZM${x + w * 0.2 + 32} ${y - 44}q18 2 14 16t-14 8" fill="#8f6b3c" stroke="#5a3e20" stroke-width="5"/>` : ""}`;
  }

  const SCENES = {
    foret(r, at) {
      let far = "", mid = "", near = "";
      for (let i = 0; i < 46; i++) far += pine(r() * W, 700 + r() * 40, 190 + r() * 180, haze(at, 0.58));
      for (let i = 0; i < 30; i++) mid += pine(r() * W, 830 + r() * 40, 300 + r() * 270, haze(at, 0.3));
      for (const x of [70, 330, 1560, 1840]) near += trunk(r, x + (r() - 0.5) * 90, 70 + r() * 50, INK[at], SKY[at][2]);
      let fern = "";
      for (let i = 0; i < 70; i++) { const x = r() * W; fern += `M${fix(x)} ${H}q${fix((r() - 0.5) * 60)} -70 ${fix((r() - 0.5) * 170)} ${fix(-90 - r() * 80)}`; }
      return `${sky(r, at)}${ridge(r, 640, 190, haze(at, 0.76), 240)}${far}${ridge(r, 760, 50, haze(at, 0.44))}${mid}${ridge(r, 880, 60, haze(at, 0.16))}
        <path d="M850 ${H}Q930 960 900 900Q880 860 950 820L990 822Q950 868 1000 910Q1070 970 1150 ${H}Z" fill="${haze(at, 0.62)}" opacity="0.55"/>${near}<path d="${fern}" stroke="${dark(INK[at], 0.2)}" stroke-width="9" fill="none" stroke-linecap="round"/>`;
    },
    plaine(r, at) {
      let grass = "", trees = "";
      for (let i = 0; i < 200; i++) grass += `M${fix(r() * W)} ${H}q${fix((r() - 0.5) * 20)} -40 ${fix((r() - 0.5) * 60)} ${fix(-40 - r() * 80)}`;
      for (let i = 0; i < 9; i++) { const x = r() * W, y = 742 + r() * 40, k = 28 + r() * 36; trees += `<path d="M${fix(x)} ${fix(y + 40)}v-70" stroke="${haze(at, 0.2)}" stroke-width="9"/><circle cx="${fix(x)}" cy="${fix(y - k)}" r="${fix(k)}" fill="${haze(at, 0.26)}"/><circle cx="${fix(x + k * 0.7)}" cy="${fix(y - k * 0.6)}" r="${fix(k * 0.7)}" fill="${haze(at, 0.22)}"/>`; }
      let fence = "";
      for (let x = 60; x < 820; x += 120) fence += `M${x} 1010v-120`;
      return `${sky(r, at)}${ridge(r, 650, 170, haze(at, 0.72), 320)}${ridge(r, 730, 100, haze(at, 0.52), 260)}${trees}${house(r, 1300, 800, 170, 74, haze(at, 0.22), 0.9)}${ridge(r, 850, 70, haze(at, 0.32), 300)}
        <path d="M760 ${H}Q1010 950 1090 880Q1130 840 1240 812L1262 818Q1170 860 1150 900Q1110 970 1080 ${H}Z" fill="${haze(at, 0.66)}" opacity="0.7"/><path d="${fence}M40 920H830M40 965H830" stroke="${INK[at]}" stroke-width="13" fill="none"/>
        <path d="${grass}" stroke="${INK[at]}" stroke-width="6" fill="none"/>`;
    },
    ville(r, at) {
      const lit = at === "jour" ? 0.1 : 0.8;
      let far = "", mid = "";
      for (let x = -40; x < W; x += 100 + r() * 70) far += house(r, x, 760, 90 + r() * 70, 120 + r() * 200, haze(at, 0.52), lit);
      const left = [[-60, 330, 520], [250, 230, 390]], right = [[1660, 330, 560], [1440, 230, 400]];
      for (const [x, w, h] of [...left, ...right]) mid += house(r, x, 940, w, h, haze(at, 0.14), lit);
      let paving = "";
      for (let j = 0; j < 7; j++) for (let i = 0; i < 26; i++) paving += `M${fix(960 + (i - 13 + (j % 2) / 2) * (60 + j * 24))} ${fix(872 + j * j * 4.6)}h${34 + j * 13}`;
      return `${sky(r, at)}<defs>${glow("warm", "#ffb454", 0.75)}</defs><path d="M900 760V330l60-150 60 150V760Z" fill="${haze(at, 0.56)}"/><circle cx="960" cy="400" r="32" fill="${lit > 0.5 ? "#ffd98a" : haze(at, 0.8)}"/>${far}
        <rect y="850" width="${W}" height="230" fill="${haze(at, 0.26)}"/>${mid}<path d="${paving}" stroke="${haze(at, 0.44)}" stroke-width="9" stroke-linecap="round" opacity="0.6"/>
        ${[590, 1330].map((x) => `<path d="M${x} 960V640" stroke="${INK[at]}" stroke-width="13"/>${lit > 0.5 ? halo("warm", x, 622, 230) : ""}<path d="M${x - 24} 648l9-52h30l9 52Z" fill="${lit > 0.5 ? "#ffd68a" : haze(at, 0.5)}" stroke="${INK[at]}" stroke-width="7"/>`).join("")}`;
    },
    ruines(r, at) {
      const c = haze(at, 0.2);
      let blocks = "";
      for (let i = 0; i < 26; i++) { const x = r() * W, w = 40 + r() * 110; blocks += `<rect x="${fix(x)}" y="${fix(900 + r() * 130)}" width="${fix(w)}" height="${fix(w * 0.6)}" fill="${haze(at, 0.1 + r() * 0.16)}" transform="rotate(${fix((r() - 0.5) * 34)} ${fix(x)} 940)"/>`; }
      const arch = (x, k) => `<path d="M${x} 960V${960 - 380 * k}Q${x + 130 * k} ${960 - 610 * k} ${x + 260 * k} ${960 - 380 * k}V960h${-58 * k}V${960 - 360 * k}Q${x + 130 * k} ${960 - 520 * k} ${x + 58 * k} ${960 - 360 * k}V960Z" fill="${c}"/>`;
      return `${sky(r, at)}<defs>${glow("arc", "#7fd6ff", 0.7)}</defs>${ridge(r, 690, 240, haze(at, 0.68), 260)}${halo("arc", 965, 210, 300)}
        <path d="M830 870L862 300l-26-18 12-66 40 18 20-60 44 40 34-86 30 92 44-24 10 90-22 26 36 558Z" fill="${haze(at, 0.38)}"/><path d="M1000 870L980 300l54-44 22 30 36 584Z" fill="${haze(at, 0.24)}"/>
        <path d="M912 430h26v64h-26ZM956 580h26v64h-26ZM902 710h26v64h-26Z" fill="#a5e6ff"/>${ridge(r, 850, 60, haze(at, 0.3))}${arch(190, 1)}${arch(520, 0.72)}${arch(1420, 1.12)}
        <path d="M1300 960V640l34-22 30 34V960ZM1780 960V520l44-34 40 40V960Z" fill="${c}"/><rect y="945" width="${W}" height="140" fill="${haze(at, 0.12)}"/>${blocks}`;
    },
    lac(r, at) {
      const c = SKY[at];
      let waves = "", reeds = "";
      for (let i = 0; i < 90; i++) { const y = 700 + r() ** 1.5 * 340; waves += `M${fix(r() * W)} ${fix(y)}h${fix(40 + r() * 160)}`; }
      for (let i = 0; i < 60; i++) { const x = r() < 0.5 ? r() * 420 : W - r() * 420; reeds += `M${fix(x)} ${H}q8 -90 ${fix((r() - 0.5) * 70)} ${fix(-150 - r() * 130)}`; }
      return `${sky(r, at)}${ridge(r, 640, 260, haze(at, 0.66), 280)}${ridge(r, 690, 90, haze(at, 0.4), 200)}<defs>${vertical("water", [mix(c[2], c[0], 0.45), dark(c[0], 0.45)])}</defs><rect y="680" width="${W}" height="400" fill="url(#water)"/>
        <path d="${waves}" stroke="${light(c[2], 0.3)}" stroke-width="4" opacity="0.4" stroke-linecap="round"/><path d="M420 900l520 46 70-20 20 40-70 40-560-40Z" fill="${INK[at]}"/><path d="M480 960v100M700 980v90M900 1000v70" stroke="${INK[at]}" stroke-width="20"/>
        <path d="${reeds}" stroke="${INK[at]}" stroke-width="8" fill="none" stroke-linecap="round"/>`;
    },
    taverne(r) {
      let beams = "", bottles = "";
      for (let x = 60; x < W; x += 300) beams += `<rect x="${x}" y="0" width="44" height="780" fill="#2c1a10"/>`;
      for (let i = 0; i < 30; i++) { const h = 44 + r() * 40; const x = 1290 + (i % 15) * 34; const y = i < 15 ? 350 : 480; bottles += `<path d="M${x} ${y}v${fix(-h * 0.62)}l7-9v${fix(-h * 0.26)}h8v${fix(h * 0.26)}l7 9v${fix(h * 0.62)}Z" fill="${pick(r, ["#5d7a4a", "#8a4a2a", "#a88742", "#3f5a66", "#7a2f2f"])}"/>`; }
      return `<defs>${vertical("wall", ["#1d120c", "#5b3a22", "#6d4629"])}${glow("fire", "#ff9a3c", 0.95)}${glow("warm", "#ffc266", 0.6)}</defs><rect width="${W}" height="${H}" fill="url(#wall)"/>${beams}
        <rect y="70" width="${W}" height="52" fill="#26160d"/><rect y="560" width="${W}" height="26" fill="#2c1a10" opacity="0.6"/>${floor(780, "#4c301c", "#170d07")}${planks(780, "#1d1009")}
        <path d="M690 210h270v250h-270Z" fill="#20314d" stroke="#2c1a10" stroke-width="20"/><path d="M825 210v250M690 335h270" stroke="#2c1a10" stroke-width="12"/><path d="M700 220l110 90M835 345l110 90" stroke="#6f86ab" stroke-width="3" opacity="0.5"/>
        <path d="M1260 360h560v14h-560ZM1260 490h560v14h-560Z" fill="#2c1a10"/>${bottles}<path d="M1190 610h760v190h-760Z" fill="#4a2c18"/><path d="M1170 584h790v34h-790Z" fill="#7b5030"/><path d="M1250 640v140M1400 640v140M1550 640v140M1700 640v140" stroke="#2c1a10" stroke-width="8"/>
        ${hearth(370, 800, 330, 390, "#5a4c43")}${halo("fire", 370, 690, 720)}<ellipse cx="370" cy="860" rx="420" ry="70" fill="#ff9a3c" opacity="0.18"/>
        <path d="M960 0v120" stroke="#17100b" stroke-width="8"/><path d="M840 120h240l-24 26h-192Z" fill="#17100b"/>${[870, 960, 1050].map((x) => `${halo("warm", x, 92, 150)}<path d="M${x} 74q12 18 0 30q-12-12 0-30Z" fill="#ffd98a"/>`).join("")}
        ${table(860, 820, 330, "#7a5130")}${table(1480, 890, 420, "#6b4527")}`;
    },
    forge(r) {
      let tools = "";
      for (let i = 0; i < 8; i++) { const x = 1230 + i * 78; const l = 130 + r() * 110; tools += `<path d="M${x} 300v${fix(l)}" stroke="#6b4a2c" stroke-width="13"/><path d="M${x - 26} ${fix(300 + l)}h52v${fix(24 + r() * 22)}h-52Z" fill="#8a919b"/>`; }
      return `<defs>${glow("fire", "#ff7a26", 1)}${glow("warm", "#ffc266", 0.6)}</defs>${stones(r, 0, 800, "#3d3029", "#1d1511")}${floor(800, "#3a2a20", "#120b07")}<path d="M1190 280h640v24h-640Z" fill="#2a1a10"/>${tools}
        ${hearth(480, 810, 470, 440, "#554740")}${halo("fire", 480, 640, 900)}<path d="M1010 880h330q70 0 110-44h-110v-34h-330q-10 60-120 40q50 60 120 38ZM1090 880h180l30 90h-240Z" fill="#5f6874"/><path d="M1010 802h330v12h-330Z" fill="#a8b2be"/>
        <path d="M1040 970h280v110h-280Z" fill="#4a2f1b"/><path d="M1130 796h190" stroke="#ff8b34" stroke-width="15"/>${halo("fire", 1230, 792, 210)}<path d="M1560 830h230l-20 210h-190Z" fill="#5a3b22" stroke="#8a919b" stroke-width="12"/><ellipse cx="1675" cy="830" rx="115" ry="24" fill="#22384a"/>`;
    },
    salle(r) {
      const col = (x) => `<path d="M${x - 62} 850V230h124V850Z" fill="url(#col)"/><path d="M${x - 88} 230h176l-20-54h-136ZM${x - 88} 850h176v46h-176Z" fill="#59586a"/>`;
      return `<defs>${glow("fire", "#ffac4a", 0.85)}${glow("warm", "#ffc266", 0.6)}${glow("moon", "#8fb0e6", 0.65)}<linearGradient id="col"><stop offset="0" stop-color="#66657a"/><stop offset="0.5" stop-color="#4a495a"/><stop offset="1" stop-color="#252532"/></linearGradient></defs>
        ${stones(r, 0, 840, "#33323f", "#1c1b25")}${floor(840, "#3a3947", "#0e0e15")}<path d="M790 840V440q170-260 340 0V840Z" fill="#0c0d15"/><path d="M850 640V430q110-170 220 0V640Z" fill="#30466f"/><path d="M960 330V640M850 520h220" stroke="#16161f" stroke-width="14"/>
        ${halo("moon", 960, 500, 420)}<path d="M850 640h220l250 440H600Z" fill="#8fb0e6" opacity="0.13"/>
        ${[240, 580, 1340, 1680].map(col).join("")}<path d="M240 190Q410 20 580 190M1340 190Q1510 20 1680 190" stroke="#4a495a" stroke-width="42" fill="none"/>
        ${[410, 1510].map((x) => `${halo("fire", x, 430, 380)}<path d="M${x - 9} 470h18v120h-18ZM${x - 32} 452h64l-14 32h-36Z" fill="#17151b"/><path d="M${x} 372q38 48 12 82h-24q-28-32 12-82Z" fill="#ffb347"/>`).join("")}
        <path d="M780 870h360l26 50H754ZM800 920h320v76H800Z" fill="#5d5c6f"/><path d="M700 996h520v84H700Z" fill="#454455"/>`;
    },
    grotte(r) {
      const teeth = (y0, dir, n, color, size) => Array.from({ length: n }, () => { const x = r() * W, w = 30 + r() * 70, l = size * (0.4 + r()); return `<path d="M${fix(x - w)} ${y0}Q${fix(x - w * 0.2)} ${fix(y0 + dir * l * 0.5)} ${fix(x)} ${fix(y0 + dir * l)}Q${fix(x + w * 0.2)} ${fix(y0 + dir * l * 0.5)} ${fix(x + w)} ${y0}Z" fill="${color}"/>`; }).join("");
      let gems = "";
      for (let i = 0; i < 16; i++) { const x = r() < 0.5 ? r() * 560 : W - r() * 560; const y = 800 + r() * 190; const k = 20 + r() * 46; gems += `${i % 4 ? "" : halo("gem", fix(x), fix(y - k), 210)}<path d="M${fix(x)} ${fix(y)}l${fix(-k * 0.4)} ${fix(-k * 0.6)} ${fix(k * 0.4)} ${fix(-k * 1.6)} ${fix(k * 0.4)} ${fix(k * 1.6)}Z" fill="${pick(r, ["#6fe0d8", "#8fb8ff", "#58b9c9"])}"/>`; }
      return `<defs><radialGradient id="deep" cx="50%" cy="56%" r="66%"><stop offset="0" stop-color="#3f7480"/><stop offset="0.4" stop-color="#23394a"/><stop offset="1" stop-color="#0a0d15"/></radialGradient>${glow("gem", "#5fe6dc", 0.6)}${vertical("water", ["#4f9aa3", "#12323f"])}</defs>
        <rect width="${W}" height="${H}" fill="url(#deep)"/>${teeth(0, 1, 26, "#1f2f3d", 340)}${teeth(820, -1, 14, "#1f2f3d", 220)}<path d="M480 860Q960 760 1440 860Q1500 960 960 990Q420 960 480 860Z" fill="url(#water)"/><path d="M700 880h180M960 910h240M820 940h150" stroke="#b7f0ec" stroke-width="5" opacity="0.5"/>
        <path d="M0 0H430Q250 300 330 560Q200 800 400 ${H}H0ZM${W} 0H1480Q1690 260 1590 560Q1730 800 1500 ${H}H${W}Z" fill="#121a26"/>${teeth(0, 1, 15, "#121a26", 260)}<path d="M0 ${H}V960Q480 1010 960 1000T${W} 950V${H}Z" fill="#0c121b"/>${gems}`;
    },
    vaisseau(r) {
      let stars = "", rivets = "";
      for (let i = 0; i < 120; i++) { const a = r() * 6.283, d = Math.sqrt(r()); stars += `<circle cx="${fix(960 + Math.cos(a) * d * 330)}" cy="${fix(430 + Math.sin(a) * d * 210)}" r="${fix(1 + r() * 2.4)}" fill="#dfeaff" opacity="${fix(0.3 + r() * 0.7)}"/>`; }
      for (let i = 0; i < 12; i++) { const a = (i / 12) * Math.PI * 2; rivets += `<circle cx="${fix(960 + Math.cos(a) * 366)}" cy="${fix(430 + Math.sin(a) * 246)}" r="11" fill="#c79a5b"/>`; }
      return `<defs>${vertical("hull", ["#1a2129", "#3b4753", "#232c35"])}${glow("lamp", "#ffb45c", 0.8)}${glow("blue", "#58c8ff", 0.6)}</defs><rect width="${W}" height="${H}" fill="url(#hull)"/><ellipse cx="960" cy="430" rx="340" ry="220" fill="#0a1230"/>${stars}
        <circle cx="1080" cy="470" r="92" fill="#355b8c"/><path d="M1016 404a92 92 0 0 0 0 132a120 120 0 0 1 0-132Z" fill="#7fb0d8"/><ellipse cx="960" cy="430" rx="366" ry="246" fill="none" stroke="#7a5b38" stroke-width="52"/>${rivets}
        <path d="M0 0H470L330 760L0 960ZM${W} 0H1450L1590 760L${W} 960Z" fill="#2a343e"/><path d="M470 0L330 760L0 960M1450 0L1590 760L${W} 960" stroke="#56636f" stroke-width="12" fill="none"/>
        <path d="M0 170H440M0 220H430M1480 170H${W}M1490 220H${W}" stroke="#8a6540" stroke-width="26"/><path d="M330 760H1590L${W} ${H}H0Z" fill="#1b232b"/><path d="M430 800H1490M300 880H1620M130 980H1790M960 760V${H}M700 760L420 ${H}M1220 760L1500 ${H}" stroke="#4a5662" stroke-width="7"/>
        ${[200, 1720].map((x) => `${halo("lamp", x, 360, 300)}<rect x="${x - 40}" y="330" width="80" height="54" rx="14" fill="#ffd08a" stroke="#7a5b38" stroke-width="9"/>`).join("")}
        <path d="M70 560h180v150l-180 90ZM${W - 70} 560h-180v150l180 90Z" fill="#101a24" stroke="#56636f" stroke-width="8"/>${halo("blue", 160, 650, 190)}${halo("blue", 1760, 650, 190)}<path d="M95 600h110M95 630h70M95 660h120M1815 600h-110M1815 630h-70M1815 660h-120" stroke="#6fe0ff" stroke-width="9"/>`;
    },
    cyber(r) {
      const tower = (x, y, w, color, lit) => {
        let win = "";
        for (let j = y + 26; j < 900; j += 34) for (let i = x + 14; i < x + w - 18; i += 28) if (r() < lit) win += `M${fix(i)} ${fix(j)}h15`;
        return `<rect x="${fix(x)}" y="${fix(y)}" width="${fix(w)}" height="${fix(H - y)}" fill="${color}"/><path d="${win}" stroke="${pick(r, ["#ffd58a", "#7fe6ff", "#ff8ad0"])}" stroke-width="12" opacity="0.7"/>`;
      };
      let far = "", mid = "", rain = "";
      for (let x = -20; x < W; x += 80 + r() * 50) far += tower(x, 200 + r() * 320, 70 + r() * 70, "#2b2450", 0.22);
      for (let x = -40; x < W; x += 210 + r() * 160) mid += tower(x, 330 + r() * 300, 170 + r() * 90, "#15132e", 0.32);
      for (let i = 0; i < 110; i++) rain += `M${fix(r() * W)} ${fix(r() * H)}l-12 60`;
      const signs = [[330, 420, "#ff3f9d"], [800, 520, "#36e0ff"], [1290, 400, "#ff9b3d"], [1600, 540, "#a86bff"]].map(([x, y, c], i) => `<defs>${glow(`n${i}`, c, 0.7)}</defs>${halo(`n${i}`, x + 35, y + 90, 260)}<rect x="${x}" y="${y}" width="70" height="190" rx="9" fill="#0d0b1e" stroke="${c}" stroke-width="8"/><path d="M${x + 18} ${y + 36}h34M${x + 18} ${y + 70}h20v26h14M${x + 35} ${y + 118}v44M${x + 18} ${y + 140}h34" stroke="${c}" stroke-width="8" fill="none"/>`).join("");
      return `<defs>${vertical("sky", ["#0c0a22", "#3a1c5e", "#b2437f"])}${vertical("street", ["#241a44", "#0a0818"])}</defs><rect width="${W}" height="${H}" fill="url(#sky)"/>${far}${mid}${signs}<path d="M0 ${H}V930H${W}V${H}Z" fill="url(#street)"/>
        <path d="M330 940v110M365 940v90M835 940v120M1325 940v100M1635 940v120" stroke="#ff7ac0" stroke-width="16" opacity="0.35"/><path d="M0 760Q960 640 ${W} 760v34Q960 674 0 794Z" fill="#0b0a1b"/><path d="M0 776Q960 656 ${W} 776" stroke="#36e0ff" stroke-width="5" fill="none"/><path d="${rain}" stroke="#a9c9ff" stroke-width="3" opacity="0.3"/>`;
    },
  };

  /** Décor complet d'un lieu. L'intérieur ignore l'heure : une taverne reste éclairée par son feu. */
  function scene(kind, at, name) {
    const draw = SCENES[kind] || SCENES.plaine;
    const when = SKY[at] ? at : "jour";
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" preserveAspectRatio="xMidYMid slice">${draw(random(hash(name || kind)), when)}
      <defs><radialGradient id="vig" cx="50%" cy="46%" r="75%"><stop offset="0.5" stop-color="#05060b" stop-opacity="0"/><stop offset="1" stop-color="#05060b" stop-opacity="0.72"/></radialGradient></defs><rect width="${W}" height="${H}" fill="url(#vig)"/></svg>`;
  }

  window.TvArt = { scene, portrait, device, scenes: Object.keys(SCENES), species: [...Object.keys(SPECIES), "bete"] };
})();
