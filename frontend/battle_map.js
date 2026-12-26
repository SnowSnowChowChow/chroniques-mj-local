/* Carte de combat vue de dessus (SVG). Le serveur décide des positions et des cases accessibles : ici on dessine et on clique. */
(() => {
  "use strict";
  const CELL = 100;
  const THEMES = {
    foret: { ground: "#26382a", spot: "#2f4633", kind: "tree" },
    grotte: { ground: "#2b2a31", spot: "#36343e", kind: "rock" },
    interieur: { ground: "#3a2b20", spot: "#453427", kind: "crate" },
    ville: { ground: "#35373d", spot: "#40434a", kind: "crate" },
    vaisseau: { ground: "#1d2a36", spot: "#263746", kind: "crate" },
    route: { ground: "#3b3a2a", spot: "#4a4633", kind: "rock" },
    plaine: { ground: "#38402a", spot: "#434c32", kind: "rock" },
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);
  // Hasard stable : le décor ne bouge pas d'un affichage à l'autre.
  const noise = (x, y, n = 0) => {
    const v = Math.sin(x * 127.1 + y * 311.7 + n * 74.7) * 43758.5453;
    return v - Math.floor(v);
  };

  /** Une image peinte montre le lieu et ses bords. La grille n'en couvre que le centre dégagé : l'eau, les murs et les
      meubles peints tout autour restent hors des cases, donc on ne marche pas dessus. */
  const PAINTED = 0.72;
  const margins = (map) => [map.w, map.h].map((n) => (n / PAINTED - n) / 2);

  const OBSTACLES = {
    tree: (cx, cy, r) => `<circle cx="${cx + 6}" cy="${cy + 9}" r="44" fill="#0006"/>
      <circle cx="${cx}" cy="${cy}" r="43" fill="#3f6b41"/><circle cx="${cx - 9}" cy="${cy - 10}" r="${24 + r * 8}" fill="#568a55"/>
      <circle cx="${cx}" cy="${cy}" r="7" fill="#5b4229"/>`,
    rock: (cx, cy, r) => `<path d="M${cx - 42} ${cy + 22} L${cx - 26} ${cy - 30 - r * 8} L${cx + 14} ${cy - 40} L${cx + 42} ${cy - 4} L${cx + 28} ${cy + 36} L${cx - 20} ${cy + 40} Z" fill="#77757c"/>
      <path d="M${cx - 26} ${cy - 30 - r * 8} L${cx + 14} ${cy - 40} L${cx + 2} ${cy - 2} Z" fill="#98969d"/>`,
    crate: (cx, cy) => `<rect x="${cx - 38}" y="${cy - 38}" width="76" height="76" rx="6" fill="#6b4e2f" stroke="#3b2917" stroke-width="6"/>
      <path d="M${cx - 36} ${cy - 36} L${cx + 36} ${cy + 36} M${cx + 36} ${cy - 36} L${cx - 36} ${cy + 36}" stroke="#3b2917" stroke-width="6"/>`,
  };

  /** Repère court et unique de chaque pion : « Vr », « Vo », « Vo2 »… */
  function marks(combatants) {
    const seen = {};
    return Object.fromEntries((combatants || []).map((c) => {
      const base = c.name.slice(0, 2);
      seen[base] = (seen[base] || 0) + 1;
      return [c.id, seen[base] > 1 ? base[0] + seen[base] : base];
    }));
  }

  function token(c, mark, { current, target, big }) {
    const cx = (c.x + 0.5) * CELL;
    const cy = (c.y + 0.5) * CELL;
    if (c.fled) return "";
    if (!c.alive || c.hp <= 0) {
      return `<g opacity="0.55"><title>${esc(c.name)} (hors combat)</title>
        <path d="M${cx - 24} ${cy - 24} L${cx + 24} ${cy + 24} M${cx + 24} ${cy - 24} L${cx - 24} ${cy + 24}" stroke="#d8d2c4" stroke-width="10" stroke-linecap="round"/></g>`;
    }
    const hero = c.kind === "player";
    const side = hero ? "#2f5f96" : "#8e302c";
    const pct = Math.max(0, Math.min(1, c.hp / Math.max(1, c.hp_max)));
    const ring = 2 * Math.PI * 41;
    const hpColor = pct <= 0.3 ? "#f0746d" : pct <= 0.6 ? "#f0c25b" : "#62d39b";
    return `<g class="bm-token" ${hero ? "" : `data-foe="${esc(c.id)}"`}>
      <title>${esc(c.name)} — ${c.hp}/${c.hp_max} PV${c.held_by ? `, otage de ${esc(c.held_by)}` : ""}</title>
      ${target ? `<circle cx="${cx}" cy="${cy}" r="49" fill="none" stroke="#ff8a84" stroke-width="5" stroke-dasharray="14 9"/>` : ""}
      ${current ? `<circle cx="${cx}" cy="${cy}" r="49" fill="none" stroke="#f5cf80" stroke-width="7"/>` : ""}
      <circle cx="${cx}" cy="${cy}" r="41" fill="${side}" stroke="#0b0d13" stroke-width="9"/>
      ${c.image ? `<image href="${esc(c.image)}" x="${cx - 40}" y="${cy - 40}" width="80" height="80"/>
      <circle cx="${cx}" cy="${cy}" r="47" fill="none" stroke="${side}" stroke-width="5"/>` : ""}
      <circle cx="${cx}" cy="${cy}" r="41" fill="none" stroke="${hpColor}" stroke-width="8"
        stroke-dasharray="${ring * pct} ${ring}" transform="rotate(-90 ${cx} ${cy})"/>
      ${c.image ? `<circle cx="${cx - 33}" cy="${cy - 31}" r="18" fill="${side}" stroke="#0b0d13" stroke-width="3"/>
      <text x="${cx - 33}" y="${cy - 24}" text-anchor="middle" font-size="20" font-weight="700" fill="#fff">${esc(mark)}</text>`
      : `<text x="${cx}" y="${cy + 13}" text-anchor="middle" font-size="38" font-weight="700" fill="#fff">${esc(mark)}</text>`}
      ${c.held_by ? `<text x="${cx + 30}" y="${cy - 22}" text-anchor="middle" font-size="34">🔗</text>` : ""}
      ${big ? `<text x="${cx}" y="${cy + 70}" text-anchor="middle" class="bm-name">${esc(c.name.split(" ")[0])}</text>` : ""}
    </g>`;
  }

  /** Témoin de la scène : un pion gris, sans barre de vie, qu'on ne peut pas viser. */
  function bystander(b, mark, big) {
    const [cx, cy] = [(b.x + 0.5) * CELL, (b.y + 0.5) * CELL];
    return `<g class="bm-bystander"><title>${esc(b.name)} (ne se bat pas)</title>
      <circle cx="${cx}" cy="${cy}" r="35" fill="#565b66" stroke="#0b0d13" stroke-width="7"/>
      ${b.image ? `<image href="${esc(b.image)}" x="${cx - 33}" y="${cy - 33}" width="66" height="66"/>`
      : `<text x="${cx}" y="${cy + 11}" text-anchor="middle" font-size="30" font-weight="700" fill="#e4e6ea">${esc(mark)}</text>`}
      <circle cx="${cx}" cy="${cy}" r="35" fill="none" stroke="#aab0bc" stroke-width="5"/>
      ${big ? `<text x="${cx}" y="${cy + 62}" text-anchor="middle" class="bm-name">${esc(b.name.split(" ")[0])}</text>` : ""}
    </g>`;
  }

  function svg(combat, { canMove, targetId, big }) {
    const map = combat.map;
    const theme = THEMES[map.theme] || THEMES.plaine;
    const [w, h] = [map.w * CELL, map.h * CELL];
    let spots = "";
    // Fond peint du lieu s'il existe ; sinon, ou s'il ne se charge pas, le terrain dessiné.
    for (let x = 0; x < map.w && !map.image; x++) {
      for (let y = 0; y < map.h; y++) {
        const n = noise(x, y);
        if (n > 0.45) spots += `<circle cx="${(x + noise(x, y, 1)) * CELL}" cy="${(y + noise(x, y, 2)) * CELL}" r="${18 + n * 40}" fill="${theme.spot}"/>`;
      }
    }
    let lines = "";
    for (let x = 0; x <= map.w; x++) lines += `M${x * CELL} 0V${h}`;
    for (let y = 0; y <= map.h; y++) lines += `M0 ${y * CELL}H${w}`;
    const walls = (map.blocked || [])
      .map(([x, y]) => OBSTACLES[theme.kind]((x + 0.5) * CELL, (y + 0.5) * CELL, noise(x, y, 3))).join("");
    const reach = canMove
      ? (map.reach || []).map(([x, y]) => `<rect class="bm-reach" data-x="${x}" data-y="${y}" x="${x * CELL + 5}" y="${y * CELL + 5}" width="${CELL - 10}" height="${CELL - 10}" rx="10"/>`).join("")
      : "";
    const around = (map.bystanders || []).map((b, i) => ({ ...b, id: `temoin${i}` }));
    const mark = marks([...combat.combatants, ...around]);
    // Sous les cases accessibles : un témoin n'empêche jamais de cliquer la case où il se tient.
    const crowd = around.map((b) => bystander(b, mark[b.id], big)).join("");
    const current = combat.combatants[Number(combat.turn_index || 0)]?.id;
    // Les morts d'abord : un vivant posé sur la même case reste visible.
    const tokens = [...combat.combatants].filter((c) => c.x !== undefined).sort((a, b) => (a.hp > 0) - (b.hp > 0))
      .map((c) => token(c, mark[c.id], { current: c.id === current, target: c.id === targetId, big })).join("");
    const [mx, my] = margins(map).map((n) => n * CELL);
    const rim = map.image ? 45 : 0;
    const frame = `x="${-rim}" y="${-rim}" width="${w + 2 * rim}" height="${h + 2 * rim}"`;
    const edges = `${-rim} ${-rim} ${w + 2 * rim} ${h + 2 * rim}`;
    return `<svg viewBox="${edges}" role="img" aria-label="Carte de combat"><svg ${frame} viewBox="${edges}">
      <rect ${frame} fill="${theme.ground}"/>${spots}
      ${map.image ? `<image href="${esc(map.image)}" x="${-mx}" y="${-my}" width="${w + 2 * mx}" height="${h + 2 * my}" preserveAspectRatio="xMidYMid slice"/>` : ""}
      <path d="${lines}" stroke="${map.image ? "#ffffff40" : "#ffffff1c"}" stroke-width="2" fill="none"/>${walls}${crowd}${reach}${tokens}</svg></svg>`;
  }

  window.BattleMap = {
    marks,
    render(box, combat, options) {
      box.innerHTML = svg(combat, options);
      box.onclick = (ev) => {
        const foe = ev.target.closest("[data-foe]");
        if (foe) return options.onTarget(foe.dataset.foe);
        const cell = ev.target.closest(".bm-reach");
        if (cell) options.onMove(Number(cell.dataset.x), Number(cell.dataset.y));
      };
    },
  };
})();
