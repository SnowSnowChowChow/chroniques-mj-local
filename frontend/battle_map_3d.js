/* Carte de combat en relief. Mêmes données et mêmes règles que la carte à plat : le serveur décide, ici on dessine.
   Tout volume posé sur la grille est une case bloquée ; le décor en relief reste hors de la grille.
   L'image n'est recalculée que quand quelque chose bouge : au repos, la carte graphique ne fait rien.
   render() répond faux tant que le relief n'est pas prêt ou pas possible : battle_map.js dessine alors la carte à plat. */
(() => {
  "use strict";
  const LIB = "/static/vendor/three.min.js";
  const PITCH = [0.5, 1.35];
  const HOME = { yaw: -0.16, pitch: 0.84, zoom: 1 };
  const TILT = -0.3; // les figurines penchent un peu vers l'arrière, pour être vues d'en haut
  const SLOW_MS = 75; // au-delà de cette durée moyenne par image, on allège, puis on repasse à plat
  const THEMES = {
    foret: { ground: "#3c4a2c", spot: "#4b5c35", edge: "#2a2219", things: ["tree", "tree", "rock"], ring: "tree" },
    grotte: { ground: "#4a4540", spot: "#57514a", edge: "#26231f", things: ["rock", "spikes", "rock"], ring: "rock" },
    interieur: { ground: "#54402d", spot: "#614b35", edge: "#2b1f15", things: ["barrels", "crates", "table"], ring: "wall" },
    ville: { ground: "#55565a", spot: "#626368", edge: "#2c2c30", things: ["crates", "barrels", "crates"], ring: "" },
    vaisseau: { ground: "#33424f", spot: "#3d4e5d", edge: "#161d25", things: ["pod"], ring: "panel" },
    cimetiere: { ground: "#454a35", spot: "#515740", edge: "#26241b", things: ["grave", "grave", "rock"], ring: "" },
    plaine: { ground: "#566039", spot: "#647044", edge: "#352c1e", things: ["rock", "bush"], ring: "" },
  };
  // Fire Stick et autres petits appareils : 1 Go de mémoire pour tout. Dessin moins fin, textures réduites.
  const SMALL = /Silk|AFT[A-Z]|Android/i.test(navigator.userAgent);
  const STILL = 3; // dernier palier avant la carte à plat : une image fixe à chaque changement, sans animation
  const SIDE = { player: "#3b7cc4", enemy: "#b23a34" };

  let T = null; // three.js, chargé au premier combat
  let loading = false;
  let failure = "";
  let stage = null;
  let last = null; // derniers paramètres de render(), pour redessiner après un chargement ou un repli
  const noise = (x, y, n = 0) => window.BattleMap.noise(x, y, n);

  // ===================== CHARGEMENT ET REPLI =====================
  function load() {
    if (T || loading || failure) return;
    loading = true;
    const script = document.createElement("script");
    script.src = LIB;
    script.onload = () => { loading = false; T = window.THREE; redraw(); };
    script.onerror = () => { loading = false; giveUp("fichier absent"); };
    document.head.append(script);
  }

  function redraw() {
    if (last?.box.isConnected) window.BattleMap.render(last.box, last.combat, last.options);
  }

  function giveUp(why) {
    if (failure) return;
    failure = why;
    console.warn(`Carte en relief coupée : ${why}`);
    const options = last?.options;
    dispose();
    redraw();
    options?.onFallback?.(why);
  }

  function dispose() {
    if (!stage) return;
    const old = stage;
    stage = null;
    old.destroy();
  }

  // ===================== VOLUMES =====================
  /** Assemble des morceaux colorés en une seule géométrie : tout le décor part en un seul dessin. */
  function sculpt() {
    const position = [];
    const color = [];
    const tint = new T.Color();
    const v = new T.Vector3();
    return {
      add(geometry, hex, { x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0, sx = 1, sy = 1, sz = 1, rough = 0 } = {}) {
        const flat = geometry.index ? geometry.toNonIndexed() : geometry;
        const p = flat.attributes.position;
        const m = new T.Matrix4().makeRotationY(ry)
          .multiply(new T.Matrix4().makeRotationX(rx)).multiply(new T.Matrix4().makeRotationZ(rz));
        tint.set(hex);
        for (let i = 0; i < p.count; i++) {
          v.fromBufferAttribute(p, i);
          // Même point, même décalage : la roche se déforme sans se fendre.
          if (rough) v.multiplyScalar(1 + rough * (noise(Math.round(v.x * 50) + x * 9, Math.round(v.y * 50), Math.round(v.z * 50) + z * 9) - 0.5));
          v.set(v.x * sx, v.y * sy, v.z * sz).applyMatrix4(m);
          position.push(v.x + x, v.y + y, v.z + z);
          color.push(tint.r, tint.g, tint.b);
        }
        if (flat !== geometry) flat.dispose();
        geometry.dispose();
      },
      mesh() {
        const g = new T.BufferGeometry();
        g.setAttribute("position", new T.BufferAttribute(new Float32Array(position), 3));
        g.setAttribute("color", new T.BufferAttribute(new Float32Array(color), 3));
        g.computeVertexNormals();
        const mesh = new T.Mesh(g, new T.MeshLambertMaterial({ vertexColors: true }));
        mesh.castShadow = mesh.receiveShadow = true;
        return mesh;
      },
    };
  }

  const box = (w, h, d) => new T.BoxGeometry(w, h, d);
  const tube = (a, b, h, n = 8) => new T.CylinderGeometry(a, b, h, n);
  const THINGS = {
    tree(s, x, z, n, k = 1) {
      s.add(tube(0.07 * k, 0.12 * k, 0.5 * k, 6), "#4d3a27", { x, y: 0.25 * k, z });
      if (n > 0.4) {
        for (const [r, y, c] of [[0.47, 0.55, "#2f4a2c"], [0.37, 0.85, "#38583a"], [0.25, 1.13, "#446745"]]) {
          s.add(new T.ConeGeometry(r * k, 0.48 * k, 7), c, { x, y: y * k, z, ry: n * 6 + y });
        }
      } else {
        s.add(new T.IcosahedronGeometry(0.44 * k, 1), "#3d5a33", { x, y: 0.82 * k, z, ry: n * 9, rough: 0.35 });
        s.add(new T.IcosahedronGeometry(0.27 * k, 1), "#4d6d3e", { x: x + 0.14 * k, y: 1.13 * k, z: z - 0.08 * k, rough: 0.35 });
      }
    },
    bush(s, x, z, n) {
      s.add(new T.IcosahedronGeometry(0.4, 1), "#4a5d33", { x, y: 0.28, z, sy: 0.9, ry: n * 9, rough: 0.4 });
      s.add(new T.IcosahedronGeometry(0.24, 1), "#5b7040", { x: x + 0.2, y: 0.42, z: z + 0.14, rough: 0.4 });
    },
    rock(s, x, z, n, k = 1) {
      s.add(new T.IcosahedronGeometry(0.44 * k, 1), "#77716a", { x, y: 0.26 * k, z, sy: 0.85 + n * 0.55, ry: n * 9, rough: 0.5 });
      s.add(new T.IcosahedronGeometry(0.2 * k, 1), "#645f59", { x: x + 0.3 * k, y: 0.1, z: z + 0.26 * k, ry: n * 5, rough: 0.5 });
    },
    spikes(s, x, z, n) {
      for (const [dx, dz, r, h] of [[-0.08, -0.06, 0.25, 1.15], [0.23, 0.14, 0.17, 0.75], [-0.22, 0.24, 0.14, 0.5]]) {
        s.add(new T.ConeGeometry(r, h, 6), "#7b736a", { x: x + dx, y: h / 2, z: z + dz, ry: n * 6, rough: 0.12 });
      }
      s.add(new T.IcosahedronGeometry(0.42, 1), "#5f5851", { x, y: 0.02, z, sy: 0.35, rough: 0.4 });
    },
    crate(s, x, y, z, a, ry) {
      s.add(box(a, a, a), "#7a5a36", { x, y: y + a / 2, z, ry });
      const t = a * 0.13;
      for (const [u, w] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
        const [dx, dz] = [(u * (a - t)) / 2, (w * (a - t)) / 2];
        const spot = { x: x + dx * Math.cos(ry) + dz * Math.sin(ry), z: z - dx * Math.sin(ry) + dz * Math.cos(ry), ry };
        s.add(box(t * 1.35, a * 1.04, t * 1.35), "#4d3720", { ...spot, y: y + a / 2 });
      }
      for (const h of [t / 2, a - t / 2]) s.add(box(a * 1.05, t, a * 1.05), "#59412a", { x, y: y + h, z, ry });
      s.add(box(a * 0.84, t, a * 0.84), "#8a6841", { x, y: y + a - t * 0.3, z, ry });
    },
    crates(s, x, z, n) {
      THINGS.crate(s, x - 0.04, 0, z, 0.68, (n - 0.5) * 0.5);
      if (n > 0.65) THINGS.crate(s, x + 0.02, 0.68, z - 0.03, 0.32, n * 2.4);
    },
    barrel(s, x, z, k) {
      s.add(tube(0.2 * k, 0.24 * k, 0.33 * k, 10), "#7d5a34", { x, y: 0.5 * k, z });
      s.add(tube(0.24 * k, 0.2 * k, 0.33 * k, 10), "#70502d", { x, y: 0.17 * k, z });
      for (const y of [0.1, 0.34, 0.58]) s.add(tube(0.235 * k, 0.235 * k, 0.05 * k, 10), "#3a3733", { x, y: y * k, z, sx: y === 0.34 ? 1.06 : 0.98, sz: y === 0.34 ? 1.06 : 0.98 });
      s.add(tube(0.17 * k, 0.17 * k, 0.02, 10), "#94703f", { x, y: 0.67 * k, z });
    },
    barrels(s, x, z, n) {
      THINGS.barrel(s, x - 0.17, z - 0.12, 1.15);
      THINGS.barrel(s, x + 0.23, z + 0.06, 0.95);
      if (n > 0.5) THINGS.barrel(s, x - 0.1, z + 0.29, 0.75);
    },
    // Table renversée : on voit tout de suite qu'on s'abrite derrière et qu'on ne la traverse pas.
    table(s, x, z, n) {
      const ry = n > 0.5 ? 0.15 : Math.PI / 2 - 0.15;
      const at = (dx, y, dz) => ({ x: x + dx * Math.cos(ry) + dz * Math.sin(ry), y, z: z - dx * Math.sin(ry) + dz * Math.cos(ry), ry });
      s.add(box(0.92, 0.72, 0.09), "#75542f", at(0, 0.36, -0.12));
      for (const y of [0.18, 0.54]) s.add(box(0.94, 0.05, 0.11), "#4f3820", at(0, y, -0.12));
      for (const [dx, y] of [[-0.38, 0.1], [0.38, 0.1], [-0.38, 0.62], [0.38, 0.62]]) s.add(box(0.08, 0.08, 0.5), "#5d4228", at(dx, y, 0.16));
    },
    grave(s, x, z, n) {
      const lean = (n - 0.5) * 0.25;
      s.add(box(0.8, 0.12, 0.5), "#5c5b54", { x, y: 0.06, z });
      s.add(box(0.58, 0.62, 0.15), "#83827a", { x, y: 0.42, z: z - 0.06, rz: lean });
      s.add(tube(0.29, 0.29, 0.15, 12), "#83827a", { x: x - Math.sin(lean) * 0.3, y: 0.72, z: z - 0.06, rx: Math.PI / 2 });
      s.add(box(0.07, 0.36, 0.17), "#5f5e57", { x, y: 0.55, z: z - 0.05, rz: lean });
      s.add(box(0.25, 0.07, 0.17), "#5f5e57", { x, y: 0.61, z: z - 0.05, rz: lean });
    },
    pod(s, x, z, n) {
      s.add(box(0.8, 0.66 + n * 0.3, 0.72), "#66788a", { x, y: 0.33 + n * 0.15, z });
      s.add(box(0.84, 0.1, 0.76), "#36434f", { x, y: 0.05, z });
      s.add(box(0.82, 0.05, 0.74), "#66e4ff", { x, y: 0.46, z });
    },
  };

  /** Bordure basse, toujours hors de la grille : elle situe le lieu sans cacher la première rangée. */
  function border(s, kind, w, h, mx, my) {
    const [x0, x1, z0, z1] = [-mx - 0.45, w + mx + 0.45, -my - 0.45, h + my + 0.45];
    if (kind === "wall" || kind === "panel") {
      const [body, post, top] = kind === "wall" ? ["#4a3524", "#33241a", "#5f4630"] : ["#46586a", "#2b3743", "#66e4ff"];
      for (const [cx, cz, lx, lz] of [[(x0 + x1) / 2, z0, x1 - x0, 0.2], [(x0 + x1) / 2, z1, x1 - x0, 0.2], [x0, (z0 + z1) / 2, 0.2, z1 - z0], [x1, (z0 + z1) / 2, 0.2, z1 - z0]]) {
        s.add(box(lx, 0.55, lz), body, { x: cx, y: 0.275, z: cz });
        s.add(box(lx + 0.08, 0.07, lz + 0.08), top, { x: cx, y: 0.58, z: cz });
        const n = Math.round(Math.max(lx, lz) / 2.4);
        for (let i = 0; i <= n; i++) {
          s.add(box(0.3, 0.75, 0.3), post, { x: lx > lz ? x0 + (i * lx) / n : cx, y: 0.375, z: lx > lz ? cz : z0 + (i * lz) / n });
        }
      }
      return;
    }
    if (!kind) return;
    const spots = [];
    for (let x = x0; x <= x1; x += 0.95) spots.push([x, z0], [x, z1]);
    for (let z = z0 + 0.95; z < z1 - 0.4; z += 0.95) spots.push([x0, z], [x1, z]);
    for (const [x, z] of spots) {
      const n = noise(x, z, 7);
      if (kind === "tree" && n < 0.25) THINGS.bush(s, x, z, n);
      else THINGS[kind](s, x + (n - 0.5) * 0.3, z, noise(x, z, 8), kind === "tree" ? 0.75 + n * 0.3 : 0.9 + n * 0.6);
    }
  }

  // ===================== TEXTURES =====================
  function canvas(w, h) {
    const c = document.createElement("canvas");
    [c.width, c.height] = [Math.round(w), Math.round(h)];
    return [c, c.getContext("2d")];
  }

  function texture(c) {
    const t = new T.CanvasTexture(c);
    t.colorSpace = T.SRGBColorSpace;
    t.anisotropy = 4;
    return t;
  }

  /** Sol : l'image peinte du lieu si elle existe, sinon un terrain moucheté, puis les lignes des cases. */
  function paintGround(map, theme, picture, mx, my) {
    const cell = SMALL ? 56 : 88;
    const [fw, fh] = [map.w + 2 * mx, map.h + 2 * my];
    const [c, g] = canvas(fw * cell, fh * cell);
    if (picture) {
      const k = Math.max(c.width / picture.width, c.height / picture.height);
      g.drawImage(picture, (c.width - picture.width * k) / 2, (c.height - picture.height * k) / 2, picture.width * k, picture.height * k);
    } else {
      g.fillStyle = theme.ground;
      g.fillRect(0, 0, c.width, c.height);
      for (let i = 0; i < 420; i++) {
        g.globalAlpha = 0.12 + noise(i, 1) * 0.3;
        g.fillStyle = noise(i, 2) > 0.4 ? theme.spot : theme.edge;
        g.beginPath();
        g.ellipse(noise(i, 3) * c.width, noise(i, 4) * c.height, 4 + noise(i, 5) ** 3 * 70, 3 + noise(i, 6) ** 3 * 46, noise(i, 7) * 3, 0, 7);
        g.fill();
      }
      g.globalAlpha = 1;
    }
    // L'image s'efface vers ses bords et se fond dans le décor, sans socle ni coupure nette.
    if (picture) {
      g.globalCompositeOperation = "destination-out";
      for (const [x, y, w, h, dx, dy] of [[0, 0, mx, 0, 1, 0], [c.width / cell, 0, mx, 0, -1, 0], [0, 0, 0, my, 0, 1], [0, c.height / cell, 0, my, 0, -1]]) {
        const [ox, oy, span] = [x * cell, y * cell, (w || h) * cell * 0.92];
        const fade = g.createLinearGradient(ox, oy, ox + dx * span, oy + dy * span);
        fade.addColorStop(0, "#000");
        fade.addColorStop(0.25, "#000c");
        fade.addColorStop(1, "#0000");
        g.fillStyle = fade;
        g.fillRect(0, 0, c.width, c.height);
      }
      g.globalCompositeOperation = "source-over";
    }
    g.strokeStyle = "#ffffff38";
    g.lineWidth = 2;
    g.beginPath();
    for (let x = 0; x <= map.w; x++) { g.moveTo((mx + x) * cell, my * cell); g.lineTo((mx + x) * cell, (my + map.h) * cell); }
    for (let y = 0; y <= map.h; y++) { g.moveTo(mx * cell, (my + y) * cell); g.lineTo((mx + map.w) * cell, (my + y) * cell); }
    g.stroke();
    return texture(c);
  }

  /** Figurine de carton : le personnage détouré, cerné à la couleur de son camp. */
  function paintFigure(img, side) {
    const H = SMALL ? 224 : 320;
    const [raw, rg] = canvas((H * img.width) / img.height, H);
    rg.drawImage(img, 0, 0, raw.width, H);
    const px = rg.getImageData(0, 0, raw.width, H).data;
    let [x0, x1, y0, y1] = [raw.width, 0, H, 0];
    for (let y = 0; y < H; y += 2) {
      for (let x = 0; x < raw.width; x += 2) {
        if (px[(y * raw.width + x) * 4 + 3] < 90) continue;
        x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      }
    }
    if (x1 <= x0 || y1 <= y0) return null;
    const pad = 9;
    const [w, h] = [x1 - x0, y1 - y0];
    const [mask, mg] = canvas(w, h);
    mg.drawImage(raw, x0, y0, w, h, 0, 0, w, h);
    mg.globalCompositeOperation = "source-in";
    mg.fillStyle = side;
    mg.fillRect(0, 0, w, h);
    const [c, g] = canvas(w + 2 * pad, h + pad);
    for (let a = 0; a < 6.28; a += 0.4) g.drawImage(mask, pad + Math.cos(a) * 6, pad + Math.sin(a) * 6);
    g.drawImage(raw, x0, y0, w, h, pad, pad, w, h);
    return c;
  }

  function paintLabel(piece, text, pct, big) {
    const [c, g] = canvas(256, 84);
    g.textAlign = "center";
    g.lineJoin = "round";
    let size = big ? 38 : 50;
    do g.font = `700 ${size}px "Segoe UI", Roboto, sans-serif`; while (g.measureText(text).width > 244 && (size -= 2) > 18);
    g.lineWidth = 9;
    g.strokeStyle = "#05060a";
    g.strokeText(text, 128, 46);
    g.fillStyle = "#fff";
    g.fillText(text, 128, 46);
    g.fillStyle = "#05060a";
    g.fillRect(48, 60, 160, 20);
    g.fillStyle = pct <= 0.3 ? "#f0746d" : pct <= 0.6 ? "#f0c25b" : "#62d39b";
    g.fillRect(52, 64, 152 * pct, 12);
    return texture(c);
  }

  /** « Capitaine Harl » s'affiche « Harl » ; « Garde roux » et « Garde noir », « roux » et « noir ». */
  function shortNames(list) {
    const TITLES = /^(?:capitaine|sergent|fr[èe]re|s(?:œ|oe)ur|m[èe]re|p[èe]re|vieux|vieille|dame|lady|sire|ma[îi]tre|docteur)\s+/i;
    const first = (c) => c.name.replace(TITLES, "").split(" ")[0];
    return Object.fromEntries(list.map((c) => {
      const twins = list.filter((o) => first(o) === first(c)).length > 1;
      const rest = c.name.replace(TITLES, "").slice(first(c).length).trim();
      return [c.id, !twins || !rest ? first(c) : /^#?\d+$/.test(rest) ? `${first(c)} ${rest}` : rest];
    }));
  }

  /** Chemin affiché pour un pion qui a bougé : il contourne les obstacles, comme dans les règles. */
  function route(map, from, to) {
    const key = (c) => c[0] + c[1] * map.w;
    const walls = new Set((map.blocked || []).map(key));
    const back = new Map([[key(from), null]]);
    const queue = [from];
    while (queue.length) {
      const here = queue.shift();
      if (key(here) === key(to)) {
        const path = [];
        for (let c = here; c; c = back.get(key(c))) path.unshift(c);
        return path;
      }
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]]) {
        const next = [here[0] + dx, here[1] + dy];
        if (next[0] < 0 || next[1] < 0 || next[0] >= map.w || next[1] >= map.h || back.has(key(next)) || walls.has(key(next))) continue;
        if (dx && dy && walls.has(key([next[0], here[1]])) && walls.has(key([here[0], next[1]]))) continue;
        back.set(key(next), here);
        queue.push(next);
      }
    }
    return [from, to];
  }

  // ===================== SCÈNE =====================
  function createStage() {
    // Sans vraie carte graphique, le navigateur refuse ici et la carte reste à plat.
    const renderer = new T.WebGLRenderer({ alpha: true, antialias: true, failIfMajorPerformanceCaveat: true });
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = T.PCFShadowMap;
    const view = renderer.domElement;
    const host = document.createElement("div");
    host.className = "bm3d";
    host.style.cssText = "position:relative;width:100%;overflow:hidden;border-radius:10px;";
    view.style.cssText = "display:block;position:absolute;inset:0;width:100%;height:100%;touch-action:none;";
    const tools = document.createElement("div");
    tools.style.cssText = "position:absolute;right:6px;bottom:6px;display:flex;gap:4px;";
    host.append(view, tools);

    const scene = new T.Scene();
    const camera = new T.PerspectiveCamera(34, 1, 0.5, 120);
    const sun = new T.DirectionalLight("#ffe3b8", 2.5);
    sun.castShadow = true;
    sun.shadow.mapSize.setScalar(SMALL ? 512 : 1024);
    renderer.shadowMap.autoUpdate = false; // recalculées au départ et à la fin d'un mouvement, pas à chaque image
    sun.shadow.bias = -0.002;
    scene.add(new T.HemisphereLight("#dfe6ff", "#6b5a48", 1.9), sun, sun.target);

    let options = {};
    let map = null;
    let board = null;
    let boardKey = "";
    let reach = null;
    let reachKey = "";
    let level = 0; // 0 : complet, 1 : sans ombres et moins fin, 2 : au plus léger, 3 : image fixe
    let frame = 0;
    let dead = false;
    let turnKey = "";
    let margin = [0, 0];
    const eye = { ...HOME, yaw: HOME.yaw - 0.5, zoom: 1.12 };
    const goal = { ...HOME };
    const focus = new T.Vector3();
    const focusGoal = new T.Vector3();
    const pieces = new Map();
    const pictures = new Map();
    const ray = new T.Raycaster();
    const floor = new T.Plane(new T.Vector3(0, 1, 0), 0);
    const hover = new T.Mesh(new T.PlaneGeometry(0.94, 0.94).rotateX(-Math.PI / 2),
      new T.MeshBasicMaterial({ color: "#f5cf80", transparent: true, opacity: 0.5, depthWrite: false }));
    hover.visible = false;
    scene.add(hover);

    const drop = (thing) => {
      if (!thing) return;
      thing.removeFromParent();
      thing.traverse((o) => {
        o.geometry?.dispose();
        for (const m of [o.material].flat()) if (m) { m.map?.dispose(); m.dispose(); }
        o.dispose?.();
      });
    };

    function picture(url, done) {
      if (!url) return done(null);
      const known = pictures.get(url);
      if (known) return known.waiting.push(done);
      const entry = { img: null, waiting: [done] };
      pictures.set(url, entry);
      const img = new Image();
      const end = (ok) => {
        entry.img = ok ? img : null;
        const { waiting } = entry;
        entry.waiting = null;
        pictures.delete(url); // la texture réduite suffit : l'image d'origine peut quitter la mémoire
        if (!dead) { waiting.forEach((f) => f(entry.img)); wake(); }
      };
      img.onload = () => end(true);
      img.onerror = () => end(false);
      img.src = url;
    }

    // ---------- Plateau ----------
    function buildBoard() {
      const key = JSON.stringify([map.w, map.h, map.theme, map.blocked, map.image]);
      if (key === boardKey) return;
      boardKey = key;
      picture(map.image, (img) => {
        if (boardKey !== key) return;
        drop(board);
        const theme = THEMES[map.theme] || THEMES.plaine;
        // Le tour de l'image peinte (murs, eau, meubles) déborde de la grille : on ne marche pas dessus.
        margin = img ? window.BattleMap.margins(map) : [0.15, 0.15];
        const [mx, my] = margin;
        board = new T.Group();
        const s = sculpt();
        const wide = theme.ring ? 0.95 : 0.12;
        const melted = Boolean(img);
        if (!melted) s.add(box(map.w + 2 * (mx + wide), 0.5, map.h + 2 * (my + wide)), theme.edge, { x: map.w / 2, y: -0.27, z: map.h / 2 });
        for (const [x, y] of map.blocked || []) {
          THINGS[theme.things[Math.floor(noise(x, y, 4) * theme.things.length)]](s, x + 0.5, y + 0.5, noise(x, y, 3));
        }
        if (!melted) border(s, theme.ring, map.w, map.h, mx, my);
        const top = new T.Mesh(new T.PlaneGeometry(map.w + 2 * mx, map.h + 2 * my).rotateX(-Math.PI / 2),
          new T.MeshLambertMaterial({ map: paintGround(map, theme, img, mx, my), transparent: melted }));
        top.position.set(map.w / 2, 0, map.h / 2);
        top.receiveShadow = true;
        top.renderOrder = -1; // sous les cases bleues et les anneaux, transparents eux aussi
        board.add(s.mesh(), top);
        scene.add(board);
        sun.position.set(map.w / 2 - 5, 11, map.h / 2 + 5);
        sun.target.position.set(map.w / 2, 0, map.h / 2);
        const cam = sun.shadow.camera;
        const r = Math.hypot(map.w / 2 + mx + 1, map.h / 2 + my + 1);
        Object.assign(cam, { left: -r, right: r, top: r, bottom: -r, near: 1, far: 30 });
        cam.updateProjectionMatrix();
        wake();
      });
    }

    function buildReach() {
      const cells = options.canMove ? map.reach || [] : [];
      const key = JSON.stringify(cells);
      if (key === reachKey) return;
      reachKey = key;
      hover.visible = false;
      drop(reach);
      reach = null;
      if (!cells.length) return;
      reach = new T.InstancedMesh(new T.PlaneGeometry(0.88, 0.88).rotateX(-Math.PI / 2),
        new T.MeshBasicMaterial({ color: "#6ea1e5", transparent: true, opacity: 0.34, depthWrite: false }), cells.length);
      cells.forEach(([x, y], i) => reach.setMatrixAt(i, new T.Matrix4().makeTranslation(x + 0.5, 0.015, y + 0.5)));
      scene.add(reach);
    }

    // ---------- Figurines ----------
    const flatRing = (a, b, color) => {
      const ring = new T.Mesh(new T.RingGeometry(a, b, 40).rotateX(-Math.PI / 2),
        new T.MeshBasicMaterial({ color, transparent: true, depthWrite: false }));
      ring.position.y = 0.03;
      return ring;
    };

    function addPiece(c) {
      const color = SIDE[c.kind] || SIDE.enemy;
      const p = { id: c.id, kind: c.kind, group: new T.Group(), stand: new T.Group(), path: null, tip: 0, tipGoal: 0, labelKey: "", face: null };
      const base = new T.Mesh(tube(0.4, 0.44, 0.09, 28), new T.MeshLambertMaterial({ color }));
      base.position.y = 0.045;
      base.castShadow = base.receiveShadow = true;
      p.base = base;
      p.stand.position.y = 0.08;
      p.now = flatRing(0.47, 0.57, "#ffd977");
      p.aim = flatRing(0.6, 0.67, "#ff6a60");
      p.label = new T.Sprite(new T.SpriteMaterial({ transparent: true, depthTest: false }));
      p.label.renderOrder = 10;
      p.group.add(base, p.stand, p.now, p.aim, p.label);
      p.group.position.set(c.x + 0.5, 0, c.y + 0.5);
      scene.add(p.group);
      pieces.set(c.id, p);
      return p;
    }

    /** Personnage détouré, sinon son visage en médaillon, sinon un pion sculpté. */
    function dress(p, c) {
      const url = c.figure || c.image || "";
      if (p.face === url) return;
      p.face = url;
      p.tall = c.figure ? 1.65 : 1.15;
      const color = SIDE[c.kind] || SIDE.enemy;
      picture(url, (img) => {
        if (p.face !== url || !pieces.has(p.id)) return;
        [...p.stand.children].forEach(drop);
        const art = img && paintFigure(img, color);
        if (!art) {
          p.tall = 1.05;
          const s = sculpt();
          s.add(tube(0.13, 0.31, 0.6, 12), color, { y: 0.3 });
          s.add(tube(0.2, 0.15, 0.08, 12), "#d8c9a4", { y: 0.62 });
          s.add(new T.SphereGeometry(0.2, 14, 10), color, { y: 0.8 });
          const pawn = s.mesh();
          pawn.receiveShadow = false;
          p.stand.add(pawn);
          return;
        }
        const h = Math.min(p.tall, (1.3 * art.height) / art.width);
        p.tall = h;
        const card = new T.Mesh(new T.PlaneGeometry((h * art.width) / art.height, h).translate(0, h / 2, 0),
          new T.MeshBasicMaterial({ map: texture(art), alphaTest: 0.5, side: T.DoubleSide }));
        card.castShadow = true;
        if (!SMALL) card.userData.art = art; // sert aux clics, inutile sur la télé
        p.stand.add(card);
      });
    }

    function placePieces(combat) {
      const list = combat.combatants.filter((c) => c.x !== undefined && !c.fled);
      const marks = window.BattleMap.marks(combat.combatants);
      const names = options.big ? shortNames(combat.combatants) : marks;
      const current = combat.combatants[Number(combat.turn_index || 0)]?.id;
      for (const [id, p] of pieces) if (!list.some((c) => c.id === id)) { drop(p.group); pieces.delete(id); }
      for (const c of list) {
        const fresh = !pieces.has(c.id);
        const p = pieces.get(c.id) || addPiece(c);
        dress(p, c);
        if (!fresh && (p.x !== c.x || p.y !== c.y)) p.path = { cells: route(map, [p.x, p.y], [c.x, c.y]), t: 0 };
        [p.x, p.y] = [c.x, c.y];
        const down = !c.alive || c.hp <= 0;
        p.down = down;
        p.tipGoal = down ? 1 : 0;
        if (fresh) p.tip = p.tipGoal;
        p.now.visible = c.id === current && !down;
        p.aim.visible = c.id === options.targetId && !down;
        p.label.visible = !down;
        const pct = Math.max(0, Math.min(1, c.hp / Math.max(1, c.hp_max)));
        const text = `${c.held_by ? "🔗 " : c.yielded ? "🏳️ " : ""}${names[c.id]}`;
        const key = `${text}|${pct}|${options.big}`;
        if (key !== p.labelKey) {
          p.labelKey = key;
          p.label.material.map?.dispose();
          p.label.material.map = paintLabel(p, text, pct, options.big);
          p.label.material.needsUpdate = true;
        }
        if (p.now.visible) focusGoal.set(c.x + 0.5, 0, c.y + 0.5);
      }
    }

    // ---------- Caméra ----------
    const aim = new T.Vector3();
    function placeCamera() {
      const [mx, my] = margin;
      const near = Math.max(0, Math.min(1, (1 - eye.zoom) * 1.8));
      const center = aim.set(map.w / 2, 0.2, map.h / 2).lerp(focus, near);
      const back = new T.Vector3(Math.sin(eye.yaw) * Math.cos(eye.pitch), Math.sin(eye.pitch), Math.cos(eye.yaw) * Math.cos(eye.pitch));
      const right = new T.Vector3(Math.cos(eye.yaw), 0, -Math.sin(eye.yaw));
      const up = back.clone().cross(right);
      const ty = Math.tan((camera.fov * Math.PI) / 360) * 0.97;
      const tx = ty * camera.aspect;
      // Recul juste suffisant pour que la grille et les noms tiennent dans l'écran, quel que soit l'angle.
      let d = 1;
      const ring = !map.image && (THEMES[map.theme] || THEMES.plaine).ring;
      const [ex, ey] = ring ? [mx + 0.9, my + 0.9] : [Math.min(mx, 0.5), Math.min(my, 0.4)];
      for (const x of [-ex, map.w + ex]) for (const z of [-ey, map.h + ey]) for (const y of ring ? [-0.2, 0.6] : [-0.2, 1.5]) {
        const p = new T.Vector3(x - map.w / 2, y - 0.2, z - map.h / 2);
        d = Math.max(d, Math.abs(p.dot(right)) / tx + p.dot(back), Math.abs(p.dot(up)) / ty + p.dot(back));
      }
      camera.position.copy(center).addScaledVector(back, d * eye.zoom);
      camera.lookAt(center);
      for (const p of pieces.values()) {
        // Un vaincu tombe sur le côté, couché au sol et grisé.
        p.stand.rotation.set(TILT + (-1.5 - TILT) * p.tip, eye.yaw, -1.5 * p.tip, "YXZ");
        p.stand.scale.setScalar(1 - 0.35 * p.tip);
        p.stand.position.set(-0.5 * p.tip * Math.cos(eye.yaw), 0.08, 0.5 * p.tip * Math.sin(eye.yaw));
        p.base.visible = p.tip < 0.5;
        for (const o of p.stand.children) o.material.color.setScalar(1 - 0.62 * p.tip);
        const size = options.big ? 1.55 : 1.9;
        p.label.scale.set(size, (size * 84) / 256, 1);
        p.label.position.set(0, (p.tall || 1) + 0.62, 0);
      }
    }

    const ease = (from, to, dt, speed) => {
      const next = from + (to - from) * (1 - Math.exp(-dt * speed));
      return Math.abs(to - next) < 0.002 ? to : next;
    };

    /** Avance les animations. Vrai tant que quelque chose bouge encore. */
    function advance(dt) {
      let moving = false;
      for (const k of ["yaw", "pitch", "zoom"]) {
        eye[k] = ease(eye[k], goal[k], dt, 4);
        moving = moving || eye[k] !== goal[k];
      }
      if (focus.distanceTo(focusGoal) > 0.01) {
        focus.lerp(focusGoal, 1 - Math.exp(-dt * 4));
        moving = moving || eye.zoom < 1;
      } else focus.copy(focusGoal);
      for (const p of pieces.values()) {
        if (p.path) {
          const { cells } = p.path;
          p.path.t = Math.min(cells.length - 1, p.path.t + dt * 5);
          const i = Math.min(cells.length - 2, Math.floor(p.path.t));
          const k = p.path.t - i;
          const [a, b] = [cells[i], cells[i + 1]];
          p.group.position.set(a[0] + (b[0] - a[0]) * k + 0.5, Math.sin(k * Math.PI) * 0.12, a[1] + (b[1] - a[1]) * k + 0.5);
          if (p.path.t >= cells.length - 1) p.path = null;
          moving = true;
        } else p.group.position.set(p.x + 0.5, 0, p.y + 0.5);
        if (p.tip !== p.tipGoal) { p.tip = ease(p.tip, p.tipGoal, dt, 5); moving = true; }
      }
      return moving;
    }

    // ---------- Dessin à la demande ----------
    const pace = { at: 0, n: 0, sum: 0, warm: 0, trial: false };
    function draw() {
      if (dead || !map) return;
      placeCamera();
      renderer.render(scene, camera);
    }

    function wake() {
      if (frame || dead) return;
      Object.assign(pace, { at: 0, warm: Math.min(pace.warm, 2) });
      renderer.shadowMap.needsUpdate = true;
      frame = requestAnimationFrame(step);
    }

    function step(now) {
      frame = 0;
      if (dead) return;
      if (level === STILL) { still(); return; }
      const ms = pace.at ? now - pace.at : 16;
      pace.at = now;
      const moving = advance(Math.min(ms, 100) / 1000);
      if (!moving) renderer.shadowMap.needsUpdate = true;
      draw();
      // Après un allègement, on dessine jusqu'au verdict, même si plus rien ne bouge.
      if (watch(ms) && (moving || pace.trial)) frame = requestAnimationFrame(step);
    }

    /** Appareil trop lent pour animer : tout saute à sa place finale, en une seule image. Le combat est au tour par tour. */
    let heavy = 0;
    function still() {
      Object.assign(eye, { yaw: goal.yaw, pitch: goal.pitch, zoom: goal.zoom });
      focus.copy(focusGoal);
      for (const p of pieces.values()) {
        p.path = null;
        p.tip = p.tipGoal;
        p.group.position.set(p.x + 0.5, 0, p.y + 0.5);
      }
      const start = performance.now();
      renderer.shadowMap.needsUpdate = true;
      draw();
      // Lire un point oblige la carte graphique à finir : on mesure le vrai temps de l'image.
      const gl = renderer.getContext();
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
      heavy = performance.now() - start > 1000 ? heavy + 1 : 0;
      if (heavy >= 3) giveUp("affichage trop lent");
    }

    /** Surveille la fluidité pendant les mouvements : on allège, puis on passe aux images fixes. */
    function watch(ms) {
      if (document.hidden || ms > 2500) { Object.assign(pace, { n: 0, sum: 0, warm: 0 }); return true; }
      if (pace.warm++ < 4) return true; // premières images : textures et programmes se chargent
      pace.n += 1;
      pace.sum += ms;
      if (pace.n < 12 && !(pace.sum > 1200 && pace.n >= 3)) return true;
      const mean = pace.sum / pace.n;
      Object.assign(pace, { n: 0, sum: 0, trial: mean > SLOW_MS });
      if (!pace.trial) return true;
      setLevel(level < 2 && mean > 2 * SLOW_MS ? 2 : level + 1);
      if (level === STILL) pace.trial = false;
      return true;
    }

    function setLevel(n) {
      level = n;
      sun.castShadow = n === 0 || n === STILL;
      renderer.shadowMap.needsUpdate = true;
      pace.warm = 0;
      resize();
    }

    function resize() {
      const [w, h] = [host.clientWidth, host.clientHeight];
      if (!w || !h) return;
      const most = SMALL ? 0.6e6 : 2.1e6;
      const ratio = Math.min(devicePixelRatio || 1, 1.5, Math.sqrt(most / (w * h))) * [1, 0.7, 0.5, 0.8][level];
      renderer.setPixelRatio(ratio);
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      draw();
    }
    const watcher = new ResizeObserver(resize);
    watcher.observe(host);

    // ---------- Souris et doigts ----------
    /** Le vide autour d'un personnage détouré laisse passer le clic vers celui de derrière. */
    const solid = ({ object, uv }) => {
      const { art } = object.userData;
      if (!art) return true;
      const [x, y] = [uv.x * (art.width - 1), (1 - uv.y) * (art.height - 1)];
      return art.getContext("2d").getImageData(Math.round(x), Math.round(y), 1, 1).data[3] > 90;
    };
    const pointer = new T.Vector2();
    function under(ev) {
      const r = view.getBoundingClientRect();
      pointer.set(((ev.clientX - r.left) / r.width) * 2 - 1, 1 - ((ev.clientY - r.top) / r.height) * 2);
      ray.setFromCamera(pointer, camera);
      const foes = [...pieces.values()].filter((p) => p.kind !== "player" && !p.down);
      let best = null;
      for (const p of foes) {
        const hit = ray.intersectObjects([p.base, ...p.stand.children], false).find(solid);
        if (hit && (!best || hit.distance < best.distance)) best = { distance: hit.distance, foe: p.id };
      }
      if (best) return best;
      const at = ray.ray.intersectPlane(floor, new T.Vector3());
      if (!at) return {};
      const cell = [Math.floor(at.x), Math.floor(at.z)];
      const foe = foes.find((p) => p.x === cell[0] && p.y === cell[1]);
      if (foe) return { foe: foe.id };
      return options.canMove && (map.reach || []).some(([x, y]) => x === cell[0] && y === cell[1]) ? { cell } : {};
    }

    let grab = null;
    view.addEventListener("pointerdown", (ev) => {
      if (!options.interactive) return;
      grab = { x: ev.clientX, y: ev.clientY, yaw: goal.yaw, pitch: goal.pitch, far: false };
      view.setPointerCapture(ev.pointerId);
    });
    view.addEventListener("pointermove", (ev) => {
      if (!options.interactive) return;
      if (grab) {
        const [dx, dy] = [ev.clientX - grab.x, ev.clientY - grab.y];
        grab.far = grab.far || Math.hypot(dx, dy) > 6;
        if (!grab.far) return;
        goal.yaw = grab.yaw - dx * 0.008;
        goal.pitch = Math.max(PITCH[0], Math.min(PITCH[1], grab.pitch + dy * 0.006));
        view.style.cursor = "grabbing";
        wake();
        return;
      }
      const { foe, cell } = under(ev);
      view.style.cursor = foe ? "crosshair" : cell ? "pointer" : "grab";
      const shown = hover.visible ? `${hover.position.x}|${hover.position.z}` : "";
      hover.visible = Boolean(cell);
      if (cell) hover.position.set(cell[0] + 0.5, 0.02, cell[1] + 0.5);
      if (shown !== (cell ? `${hover.position.x}|${hover.position.z}` : "")) draw();
    });
    view.addEventListener("pointerup", (ev) => {
      const click = grab && !grab.far;
      grab = null;
      if (!click) return;
      const { foe, cell } = under(ev);
      if (foe) options.onTarget?.(foe);
      else if (cell) options.onMove?.(...cell);
    });
    view.addEventListener("pointercancel", () => { grab = null; });
    view.addEventListener("wheel", (ev) => {
      // Dans le petit panneau, la molette continue de faire défiler la page.
      if (!options.interactive || !options.big) return;
      ev.preventDefault();
      goal.zoom = Math.max(0.4, Math.min(1.15, goal.zoom * Math.exp(ev.deltaY * 0.0012)));
      wake();
    }, { passive: false });

    const turn = (by) => { goal.yaw += by; wake(); };
    for (const [icon, title, act] of [
      ["↺", "Tourner la vue vers la gauche", () => turn(-Math.PI / 4)],
      ["⌂", "Revenir à la vue de départ", () => {
        eye.yaw -= Math.round((eye.yaw - HOME.yaw) / (2 * Math.PI)) * 2 * Math.PI;
        Object.assign(goal, HOME);
        wake();
      }],
      ["↻", "Tourner la vue vers la droite", () => turn(Math.PI / 4)],
    ]) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-sm btn-outline";
      b.style.background = "#0b0d13cc";
      b.textContent = icon;
      b.title = title;
      b.setAttribute("aria-label", title);
      b.onclick = act;
      tools.append(b);
    }

    const lost = (ev) => { ev.preventDefault(); setTimeout(() => giveUp("carte graphique indisponible"), 0); };
    view.addEventListener("webglcontextlost", lost);

    return {
      turn,
      info: () => ({ level, calls: renderer.info.render.calls, triangles: renderer.info.render.triangles,
        frames: renderer.info.render.frame, size: [view.width, view.height], memory: { ...renderer.info.memory } }),
      /** Où une case se trouve à l'écran (pour les essais). */
      locate(x, y) {
        const p = new T.Vector3(x + 0.5, 0, y + 0.5).project(camera);
        const r = view.getBoundingClientRect();
        return [r.left + ((p.x + 1) / 2) * r.width, r.top + ((1 - p.y) / 2) * r.height];
      },
      setLevel,
      update(into, combat, opts) {
        options = opts;
        map = combat.map;
        host.style.height = opts.big ? "100%" : "auto";
        host.style.aspectRatio = opts.big ? "" : "4 / 3";
        host.style.alignSelf = opts.big ? "stretch" : "";
        tools.style.display = opts.interactive ? "flex" : "none";
        if (host.parentElement !== into || into.children.length > 1) into.replaceChildren(host);
        buildBoard();
        placePieces(combat);
        buildReach();
        // La télé n'a pas de souris : la vue glisse un peu à chaque tour pour montrer le relief.
        const key = `${combat.round}|${combat.turn_index}`;
        if (opts.tv && turnKey && key !== turnKey) {
          const n = Number(combat.turn_index || 0) + Number(combat.round || 0);
          goal.yaw += [0.2, 0, -0.2, 0][n % 4] - (goal.sway || 0);
          goal.sway = [0.2, 0, -0.2, 0][n % 4];
        }
        turnKey = key;
        resize();
        wake();
      },
      destroy() {
        dead = true;
        cancelAnimationFrame(frame);
        watcher.disconnect();
        view.removeEventListener("webglcontextlost", lost);
        for (const child of [...scene.children]) drop(child);
        renderer.dispose();
        renderer.forceContextLoss();
        host.remove();
      },
    };
  }

  window.BattleMap3D = {
    /** Vrai si la carte est affichée en relief ; faux si l'appelant doit la dessiner à plat. */
    render(into, combat, options) {
      last = { box: into, combat, options };
      if (failure) return false;
      if (!T) { load(); return false; }
      try {
        stage = stage || createStage();
        stage.update(into, combat, options);
        return true;
      } catch (err) {
        console.warn(err);
        failure = "relief non pris en charge";
        dispose();
        options.onFallback?.(failure);
        return false;
      }
    },
    preload: load,
    /** Fin du combat : rend toute la mémoire de la carte graphique. */
    close() { last = null; dispose(); },
    /** Nouvel essai demandé à la main après un repli. */
    retry() { failure = ""; },
    turn(by) { stage?.turn(by); },
    get failure() { return failure; },
    get stage() { return stage; }, // pour les essais
  };
})();
