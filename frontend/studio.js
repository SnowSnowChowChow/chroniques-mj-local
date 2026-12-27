/* Écran « Création de l'univers en cours » : le même fichier sert au PC, aux téléphones et à la télé.
   Bloc indépendant : il interroge le serveur et ne touche à rien d'autre dans la page. */
(() => {
  const onTv = location.pathname === "/tv" || !document.getElementById("warmupBtn");
  const css = document.createElement("style");
  css.textContent = `
  #studio { position: fixed; inset: 0; z-index: 9000; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 1.2em; padding: 6vh 6vw; text-align: center; color: #f3ecdd; font-size: ${onTv ? "1.6vw" : "16px"};
    background: radial-gradient(ellipse at 50% 35%, #2a2035, #0b0a11 70%); overflow: auto; }
  #studio[hidden], #studioAsk[hidden] { display: none; }
  #studio h2 { margin: 0; font: 700 2em Cinzel, Georgia, "Noto Serif", serif; color: #f8dca0; }
  #studio ul { display: flex; flex-wrap: wrap; justify-content: center; gap: 1.2em; margin: 0; padding: 0; list-style: none; }
  #studio li { width: ${onTv ? "15vw" : "min(26vw, 170px)"}; }
  #studio .frame { position: relative; aspect-ratio: 7 / 9; border: 2px solid #6d5a37; border-radius: .5em; overflow: hidden; background: #17131f; }
  #studio .frame img { width: 100%; height: 100%; object-fit: cover; display: block; animation: studioIn 1.6s ease-out; }
  #studio .frame i { position: absolute; inset: 0; display: grid; place-items: center; font-size: 3em; font-style: normal; color: #6d5a37; }
  #studio .now .frame { border-color: #f8dca0; }
  #studio .now .frame::after { content: ""; position: absolute; inset: 0; background: linear-gradient(#f8dca055, transparent); animation: studioGlow 1.6s ease-in-out infinite alternate; }
  #studio li strong { display: block; margin-top: .5em; overflow-wrap: anywhere; }
  #studio li span { font-size: .85em; color: #cfc4ae; }
  #studio progress { width: min(80%, 34em); height: .7em; accent-color: #d4a853; }
  #studio p { margin: 0; }
  #studio button { margin-top: .4em; padding: .7em 1.2em; border: 1px solid #6d5a37; border-radius: .5em; background: none; color: inherit; font: inherit; cursor: pointer; }
  #studioAsk { position: fixed; left: 50%; bottom: 14px; transform: translateX(-50%); z-index: 800; display: flex; gap: .8em; align-items: center;
    padding: .6em 1em; border: 1px solid #6d5a37; border-radius: .6em; background: #1b1624; color: #f3ecdd; }
  @keyframes studioIn { from { opacity: 0; } }
  @keyframes studioGlow { from { opacity: .15; } to { opacity: .8; } }
  @media (prefers-reduced-motion: reduce) { #studio * { animation: none !important; } }`;
  document.head.append(css);

  const make = (tag, text = "") => Object.assign(document.createElement(tag), { textContent: text });
  const box = Object.assign(make("section"), { id: "studio", hidden: true });
  box.setAttribute("role", "status");
  const list = make("ul"), bar = make("progress"), says = make("p"), hide = make("button", "Continuer sans attendre");
  bar.max = 100;
  box.append(make("h2", "Création de l'univers en cours"), list, bar, says);
  if (!onTv) box.append(hide);
  const ask = Object.assign(make("div"), { id: "studioAsk", hidden: true });
  const askText = make("span"), paint = make("button", "Peindre maintenant"), later = make("button", "Plus tard");
  for (const b of [paint, later]) b.className = "btn btn-outline btn-sm";
  ask.append(askText, paint, later);
  document.body.append(box, ask);

  let hidden = false, last = "", refused = "";
  hide.onclick = () => { hidden = true; box.hidden = true; };
  later.onclick = () => { refused = askText.textContent; ask.hidden = true; };
  paint.onclick = async () => {
    ask.hidden = true;
    hidden = false;
    await fetch("/api/studio/paint", { method: "POST" }).catch(() => {});
    look();
  };

  const WORDS = { attente: "En attente", peinture: "Portrait en cours…", pret: "Prêt", echec: "Visage provisoire" };
  // Un joueur qui remplit encore sa fiche n'est pas dérangé.
  const filling = () => !onTv && !!document.querySelector(".modal:not(.hidden), dialog[open]");

  function draw(s) {
    if (!s.active) {
      box.hidden = true;
      hidden = false;
      const names = (s.missing || []).join(", ");
      askText.textContent = names ? `Portrait à peindre : ${names}. La partie s'arrête environ deux minutes.` : "";
      ask.hidden = !names || refused === askText.textContent;
      return;
    }
    ask.hidden = true;
    bar.value = Math.max(3, Math.min(97, s.percent));
    const left = s.seconds_left > 75 ? `Encore ${Math.round(s.seconds_left / 60)} minutes environ.` : "Encore une minute environ.";
    says.textContent = s.waking ? "Le maître du jeu s'installe. Encore quelques secondes." : `Le peintre travaille sur vos héros. ${left}`;
    const key = JSON.stringify(s.steps);
    if (key !== last) {
      last = key;
      list.replaceChildren(...s.steps.map((step) => {
        const item = make("li"), frame = make("div");
        item.className = step.state === "peinture" ? "now" : "";
        frame.className = "frame";
        if (!step.image) frame.append(make("i", "✦"));
        else frame.append(Object.assign(make("img"), { src: step.image, alt: "" }));
        item.append(frame, make("strong", step.name), make("span", WORDS[step.state] || ""));
        return item;
      }));
    }
    box.hidden = hidden || filling();
  }

  async function look() {
    try {
      const res = await fetch("/api/studio", { cache: "no-store" });
      if (res.ok) draw(await res.json());
    } catch { box.hidden = true; }
  }
  (async function loop() {
    for (;;) {
      if (!document.hidden) await look();
      await new Promise((done) => setTimeout(done, box.hidden ? 3000 : 1000));
    }
  })();
})();