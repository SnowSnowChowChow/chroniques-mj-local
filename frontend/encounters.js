/* Les personnages rencontrés, sur le PC et les téléphones. Le serveur n'envoie que ce que la table sait déjà. */
window.Encounters = (() => {
  function el(tag, cls, ...inside) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.append(...inside);
    return node;
  }

  function face(person) {
    const box = el("div", "met-face", person.name.slice(0, 1).toUpperCase());
    box.style.setProperty("--tint", person.color);
    if (person.image) {
      const img = el("img");
      img.alt = "";
      img.loading = "lazy";
      img.src = person.image;
      img.onerror = () => img.remove();
      box.append(img);
    }
    return box;
  }

  function row(label, value) {
    return el("div", "", el("dt", "", label), el("dd", "", value));
  }

  function card(person) {
    const where = person.here ? "Ici, avec vous" : person.place;
    const facts = el("dl", "met-facts");
    if (person.alive) facts.append(row("Envers vous", person.attitude));
    if (where && person.alive) facts.append(row(person.here ? "Où" : "Vu à", where));
    const node = el("article", `met-card ${person.here ? "here" : ""} ${person.alive ? "" : "dead"}`, face(person),
      el("div", "met-text", el("h4", "", person.name), el("p", "met-title", person.alive ? person.title : `${person.title} · décès`),
        el("p", "met-look", person.look), facts));
    return node;
  }

  function bind({ state }) {
    const $ = (id) => document.getElementById(id);
    const dialog = $("encountersDialog"), list = $("encountersList");
    let drawn = "";

    function render() {
      if (!dialog.open) return;
      const people = state.snapshot?.encounters || [];
      const key = JSON.stringify(people);
      if (key === drawn) return;
      drawn = key;
      const top = list.scrollTop;
      list.replaceChildren(...(people.length ? people.map(card)
        : [el("p", "muted", "Vous n'avez encore rencontré personne. Une fiche apparaît dès qu'un personnage vous parle.")]));
      list.scrollTop = top;
    }

    $("encountersBtn").onclick = () => {
      drawn = "";
      dialog.showModal();
      render();
      list.scrollTop = 0;
    };
    $("encountersCloseBtn").onclick = () => dialog.close();
    return { render };
  }

  return { bind };
})();
