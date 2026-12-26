/* Bouton « 📺 Télé » du PC : adresse à ouvrir sur le Fire Stick, autorisation de la télé, affichage et musique.
   Fichier autonome : il ajoute son bouton et sa fenêtre, sans toucher au reste de l'interface. */
(() => {
  "use strict";
  if (new URLSearchParams(location.search).get("mode") === "player") return;
  if (!["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)) return;

  const openQr = document.getElementById("openQrBtn");
  const button = document.createElement("button");
  button.className = "btn btn-outline btn-sm gm-only";
  button.id = "openTvBtn";
  button.title = "Afficher le décor, les personnages et la carte sur la télé (Fire Stick)";
  button.textContent = "📺 Télé";
  openQr?.after(button);

  const dialog = document.createElement("dialog");
  dialog.id = "tvDialog";
  dialog.innerHTML = `
    <style>
      #tvDialog { color: var(--text); background: #191a20; border: 1px solid var(--border); border-radius: 14px; padding: 24px; width: min(560px, 92vw); margin: auto; }
      #tvDialog::backdrop { background: #07070ac9; }
      #tvDialog h3 { color: var(--gold); }
      #tvDialog code { user-select: all; overflow-wrap: anywhere; }
      #tvPending { display: flex; flex-wrap: wrap; gap: 8px; }
    </style>
    <div class="stack-form">
      <h3>📺 Écran télé</h3>
      <p id="tvState" class="muted"></p>
      <div id="tvOff" hidden><p>L'écran télé est indisponible : l'accès Wi-Fi est coupé dans ⚙️, ou son port est déjà utilisé. Corrigez puis relancez Chroniques.</p></div>
      <div id="tvOn">
        <p>1. Sur la télé, ouvrez le navigateur du Fire Stick et tapez :</p>
        <p style="font-size:1.5rem;font-weight:700;text-align:center;user-select:all" id="tvAddress"></p>
        <p>2. Autorisez ici le code affiché par la télé :</p>
        <div id="tvPending"></div>
      </div>
      <label>Affichage
        <select id="tvShow">
          <option value="auto">Automatique : décor, puis carte pendant les combats</option>
          <option value="decor">Toujours le décor</option>
          <option value="carte">Carte sans les visages pendant les combats</option>
        </select>
      </label>
      <label>Carte de combat sur la télé
        <select id="tvRelief">
          <option value="3d">En relief (3D), à plat si la télé rame</option>
          <option value="2d">Toujours à plat (2D)</option>
        </select>
      </label>
      <label>Musique d'ambiance
        <select id="tvMusic"><option value="tv">Sur la télé</option><option value="off">Coupée sur la télé</option></select>
      </label>
      <label>Volume de la musique sur la télé <input id="tvVolume" type="range" min="0" max="100" step="5"></label>
      <p class="muted">Les voix restent sur le PC. Vos propres images et musiques : <code id="tvDir"></code></p>
      <div class="modal-footer">
        <button class="btn btn-outline" id="tvForget" type="button">Oublier les télés</button>
        <a class="btn btn-outline" href="/tv" target="_blank" rel="noopener">Aperçu sur ce PC</a>
        <button class="btn btn-gold" id="tvClose" type="button">Fermer</button>
      </div>
    </div>`;
  document.body.append(dialog);
  const $ = (id) => document.getElementById(id);
  let timer = 0;

  async function call(path, method = "GET", body) {
    const res = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Réglage refusé.");
    return data;
  }
  const attempt = (work) => async () => {
    try { await work(); await refresh(); } catch (err) { $("tvState").textContent = `⚠️ ${err.message}`; }
  };

  async function refresh() {
    const info = await call("/api/tv/host");
    $("tvOff").hidden = info.enabled;
    $("tvOn").hidden = !info.enabled;
    $("tvAddress").textContent = info.address;
    $("tvDir").textContent = info.media_dir;
    $("tvState").textContent = info.connected ? `✅ ${info.connected} écran${info.connected > 1 ? "s" : ""} connecté${info.connected > 1 ? "s" : ""}.`
      : info.known ? "Télé déjà autorisée, en attente de connexion." : "Aucune télé connectée.";
    const focus = document.activeElement?.id;
    if (focus !== "tvShow") $("tvShow").value = info.show;
    if (focus !== "tvRelief") $("tvRelief").value = info.relief ? "3d" : "2d";
    if (focus !== "tvMusic") $("tvMusic").value = info.music ? "tv" : "off";
    if (focus !== "tvVolume") $("tvVolume").value = info.volume;
    const codes = info.pending.join();
    if ($("tvPending").dataset.codes === codes) return;
    $("tvPending").dataset.codes = codes;
    $("tvPending").replaceChildren(...(info.pending.length ? info.pending.map((code) => {
      const ok = document.createElement("button");
      ok.type = "button";
      ok.className = "btn btn-gold";
      ok.textContent = `Autoriser la télé ${code}`;
      ok.onclick = attempt(async () => {
        await call("/api/tv/approve", "POST", { code });
        quietPc();
      });
      return ok;
    }) : [Object.assign(document.createElement("p"), { className: "muted", textContent: "Aucun code en attente." })]));
  }

  /** La musique passe sur la télé : le fond sonore du PC se tait pour ne pas jouer deux ambiances à la fois. */
  function quietPc() {
    const mode = $("sceneMode");
    if (!mode || mode.value === "off") return;
    mode.value = "off";
    mode.dispatchEvent(new Event("input"));
  }

  button.onclick = () => {
    dialog.showModal();
    attempt(async () => {})();
    clearInterval(timer);
    timer = setInterval(() => refresh().catch(() => {}), 1500);
  };
  dialog.onclose = () => clearInterval(timer);
  $("tvClose").onclick = () => dialog.close();
  $("tvForget").onclick = attempt(() => call("/api/tv/forget", "POST"));
  $("tvShow").onchange = attempt(() => call("/api/tv/options", "PATCH", { show: $("tvShow").value }));
  $("tvRelief").onchange = attempt(() => call("/api/tv/options", "PATCH", { relief: $("tvRelief").value === "3d" }));
  $("tvMusic").onchange = attempt(async () => {
    const on = $("tvMusic").value === "tv";
    await call("/api/tv/options", "PATCH", { music: on });
    if (on) quietPc();
  });
  $("tvVolume").onchange = attempt(() => call("/api/tv/options", "PATCH", { volume: Number($("tvVolume").value) }));
})();
