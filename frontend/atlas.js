/* La carte des lieux connus, dessinée de la même façon sur la télé, le PC et les téléphones. */
window.Atlas = (() => {
  const W = 230, H = 196, R = 50;
  const ICONS = { taverne: "🍺", forge: "🔨", foret: "🌲", grotte: "🕳️", ville: "🏘️", salle: "🚪", ruines: "🏚️", lac: "🌊", plaine: "🌾", vaisseau: "🚀", cyber: "🌃" };
  const NS = "http://www.w3.org/2000/svg";

  function el(tag, attrs = {}, ...inside) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    node.append(...inside);
    return node;
  }

  /** Coupe un nom en trois lignes au plus. */
  function wrap(name, width = 16) {
    const lines = [""];
    for (const word of String(name).split(/\s+/)) {
      const last = lines[lines.length - 1];
      if (last && last.length + word.length >= width) lines.push(word);
      else lines[lines.length - 1] = last ? `${last} ${word}` : word;
    }
    return lines.length > 3 ? [...lines.slice(0, 2), `${lines[2]}…`] : lines;
  }

  /** `least` : colonnes et lignes minimales, pour que trois lieux ne remplissent pas l'écran. `fresh` : lieux à faire apparaître. */
  function draw(atlas, { least = [1, 1], fresh = new Set(), picked = "", onPick = null } = {}) {
    const places = atlas?.places || [];
    const at = Object.fromEntries(places.map((p) => [p.id, [p.x * W, p.y * H]]));
    const xs = places.map((p) => p.x), ys = places.map((p) => p.y);
    const [x0, y0] = [Math.min(...xs), Math.min(...ys)];
    const [cols, rows] = [Math.max(...xs) - x0 + 1, Math.max(...ys) - y0 + 1];
    const [wide, high] = [Math.max(cols, least[0]), Math.max(rows, least[1])];
    const svg = el("svg", {
      class: "atlas", role: "group", "aria-label": "Carte des lieux connus", "data-cols": wide, "data-rows": high,
      viewBox: `${(x0 - (wide - cols) / 2 - 0.5) * W} ${(y0 - (high - rows) / 2 - 0.5) * H + 12} ${wide * W} ${high * H}`,
    }, el("defs", {}, el("clipPath", { id: "atlasRound", clipPathUnits: "objectBoundingBox" }, el("circle", { cx: 0.5, cy: 0.5, r: 0.5 }))));

    const state = Object.fromEntries(places.map((p) => [p.id, p.state]));
    for (const [a, b] of atlas?.links || []) {
      if (!at[a] || !at[b]) continue;
      const [[ax, ay], [bx, by]] = [at[a], at[b]];
      const blocked = places.some((p) => {
        if (p.id === a || p.id === b) return false;
        const [px, py] = at[p.id], [dx, dy] = [bx - ax, by - ay], t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy);
        return t > 0 && t < 1 && Math.hypot(ax + t * dx - px, ay + t * dy - py) < R;
      });
      // Un chemin n'est jamais tout à fait droit, et il contourne un lieu posé sur sa route au lieu de sembler y mener.
      const bend = (blocked ? 0.42 : 0.07) * (a < b ? 1 : -1);
      const mid = [(ax + bx) / 2 - (by - ay) * bend, (ay + by) / 2 + (bx - ax) * bend];
      const walked = state[a] !== "known" && state[b] !== "known";
      svg.append(el("path", { d: `M${ax} ${ay} Q${mid[0]} ${mid[1]} ${bx} ${by}`,
        class: `road ${walked ? "walked" : ""} ${fresh.has(a) || fresh.has(b) ? "fresh" : ""}` }));
    }
    for (const p of places) {
      const [x, y] = at[p.id];
      const r = p.room ? R * 0.74 : R;
      const g = el("g", { class: `spot ${p.state} ${fresh.has(p.id) ? "fresh" : ""} ${p.id === picked ? "picked" : ""}`, transform: `translate(${x} ${y - 14})` });
      const body = el("g", { class: "body" });
      body.append(el("circle", { r: r + 5, class: "ring" }));
      const icon = el("text", { class: "icon", y: r * 0.32, "font-size": r * 0.9 }, ICONS[p.scene] || "📍");
      body.append(icon);
      if (p.image) {
        const img = el("image", { href: `${p.image}&mini=1`, x: -r, y: -r, width: 2 * r, height: 2 * r, "clip-path": "url(#atlasRound)", preserveAspectRatio: "xMidYMid slice" });
        img.addEventListener("error", () => img.remove());
        body.append(img);
      }
      if (p.state === "here") body.append(el("text", { class: "pin", y: -r + 4, "font-size": 40 }, "📍"));
      const label = el("text", { class: "name", y: r + 27 });
      wrap(p.name).forEach((line, i) => label.append(el("tspan", { x: 0, dy: i ? 21 : 0 }, line)));
      body.append(label);
      g.append(body);
      if (onPick) {
        g.setAttribute("tabindex", "0");
        g.setAttribute("role", "button");
        g.setAttribute("aria-label", p.name + (p.state === "here" ? ", vous êtes ici" : p.state === "known" ? ", jamais visité" : ", déjà visité"));
        g.addEventListener("click", () => onPick(p));
        g.addEventListener("keydown", (e) => { if (["Enter", " "].includes(e.key)) { e.preventDefault(); onPick(p); } });
      }
      svg.append(g);
    }
    return svg;
  }

  /** Fenêtre de la carte, sur le PC et les téléphones. */
  function bind({ state, api, toast, travel }) {
    const $ = (id) => document.getElementById(id);
    const dialog = $("atlasDialog"), sheet = $("atlasSheet");
    let picked = "", drawn = "";

    function render(center = false) {
      if (!dialog.open) return;
      const atlas = state.snapshot?.atlas;
      const place = atlas?.places.find((p) => p.id === picked);
      const key = JSON.stringify([atlas, picked]);
      if (key !== drawn) {
        drawn = key;
        const svg = draw(atlas, { least: [3, 2], picked, onPick: (p) => { picked = p.id; render(); } });
        // Des noms lisibles sur un téléphone : la carte défile si elle est plus grande que l'écran.
        svg.style.minWidth = `${svg.dataset.cols * 118}px`;
        svg.style.minHeight = `${svg.dataset.rows * 101}px`;
        const [left, top] = [sheet.scrollLeft, sheet.scrollTop];
        sheet.replaceChildren(svg);
        [sheet.scrollLeft, sheet.scrollTop] = [left, top];
      }
      $("atlasInfo").textContent = !place ? "Touchez un lieu pour vous y rendre."
        : `${place.name} : ${{ here: "vous êtes ici.", visited: "déjà visité.", known: "on vous en a parlé, vous n'y êtes jamais allés." }[place.state]}`;
      $("atlasGoBtn").classList.toggle("hidden", !place || place.state === "here");
      if (center) sheet.querySelector(".spot.here")?.scrollIntoView({ block: "center", inline: "center" });
    }

    $("atlasBtn").onclick = () => {
      picked = drawn = "";
      dialog.showModal();
      render(true);
    };
    $("atlasCloseBtn").onclick = () => dialog.close();
    $("atlasGoBtn").onclick = () => {
      dialog.close();
      travel(picked);
    };
    $("atlasTvBtn").onclick = async () => {
      try {
        const { shown } = await api(`/api/campaigns/${state.campaignId}/atlas/show`, { method: "POST" });
        toast(shown ? "🗺️ La carte s'affiche sur la télé." : "Aucune télé n'est connectée.");
      } catch (err) {
        toast(err.message);
      }
    };
    return { render };
  }

  return { draw, bind };
})();
