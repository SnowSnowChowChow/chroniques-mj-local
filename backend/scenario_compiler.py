"""Compilateur / Importateur de Scénarios Humains (PDF / Markdown / TXT / JSON) — Anti-Slop.

Pipeline hors-partie :
1. Extraction propre du texte (PyMuPDF `fitz` multi-colonnes pour les PDF JDR, ou Markdown/TXT).
2. Détection de langue (FR / EN) et traduction/adaptation fidèle en français naturel.
3. Compilation structurée (1 passe ou map-reduce si PDF long) en un **Pack Scénario JSON** :
   - Lieux connectés (graphe navigable)
   - PNJ avec les 3 champs stricts (`motivations`, `knows`, `secrets` + `crack_condition`)
     et casting automatique sur la banque locale de voix FR (`.npz`)
   - Graphe de Nœuds (`story_nodes`) avec indices découvrables, flags et rencontres prêtes
   - Horloges de Menace (`threat_clocks`, façon *Blades in the Dark*)
   - Quêtes, prétirés et scène d'ouverture multi-voix.
4. Sauvegarde réutilisable dans `data/scenarios/<pack_id>.json` et instanciation immédiate dans SQLite.

Usage CLI :
    python -m backend.scenario_compiler chemin/du/scenario.pdf --load-db
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

from . import belongings
from .config import DATA_DIR, SCENARIOS_DIR, settings
from .database import Database, new_id
from .llama_service import llama_service
from .story_director import slugify_key
from .voice_bank import detect_universe_slug, voice_bank
from .world_engine import AVATAR_PALETTE, WorldEngine, _to_int

logger = logging.getLogger("chroniques.compiler")

_FR_STOPWORDS = {
    "le", "la", "les", "de", "des", "du", "un", "une", "et", "dans", "pour",
    "avec", "sur", "que", "qui", "est", "sont", "pas", "vous", "ils", "elle",
}
_EN_STOPWORDS = {
    "the", "and", "of", "to", "in", "is", "are", "for", "with", "that", "this",
    "from", "they", "you", "their", "have", "not", "into", "room", "door",
}


def detect_language(text: str) -> str:
    """Détecte de façon déterministe si le scénario source est en français ('fr') ou anglais ('en')."""
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]+", (text or "").lower())
    sample = words[:1200]
    if not sample:
        return "fr"
    fr_hits = sum(1 for w in sample if w in _FR_STOPWORDS)
    en_hits = sum(1 for w in sample if w in _EN_STOPWORDS)
    return "en" if en_hits > fr_hits * 1.15 else "fr"


def _clean_extracted_text(raw: str) -> str:
    txt = raw.replace("\r\n", "\n").replace("\r", "\n")
    # Recoller les césures typographiques de PDF ("don-\njon" -> "donjon")
    txt = re.sub(r"([A-Za-zÀ-ÿ])-\n([a-zà-ÿ])", r"\1\2", txt)
    # Normaliser les ligatures courantes
    for a, b in (("\ufb01", "fi"), ("\ufb02", "fl"), ("\u00a0", " "), ("\u200b", "")):
        txt = txt.replace(a, b)
    txt = re.sub(r"[ \t]{2,}", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def extract_source_text(filename: str, raw_bytes: bytes) -> tuple[str, dict[str, Any]]:
    """Extrait le texte d'un fichier `.pdf`, `.md`, `.txt` ou `.json`.

    Retourne `(text, metadata)`. Pour `.json`, `metadata["precompiled_pack"]` contient le dict déjà structuré.
    """
    ext = Path(filename or "scenario.txt").suffix.lower()

    if ext == ".json":
        obj = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(obj, dict):
            raise ValueError("Le fichier JSON doit contenir un objet Pack Scénario.")
        return "", {"format": "json", "pages": 0, "precompiled_pack": obj}

    if ext == ".pdf":
        try:
            import pymupdf as fitz  # PyMuPDF (API moderne sans FutureWarning)
        except ImportError:
            try:
                import fitz  # type: ignore[no-redef]
            except ImportError as exc:
                raise RuntimeError("PyMuPDF (pymupdf/fitz) est requis pour lire les fichiers PDF.") from exc

        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        pages_out: list[str] = []
        try:
            for idx, page in enumerate(doc):
                # Lecture par blocs en ordre naturel (gère les mises en page 2 colonnes des modules JDR)
                width = float(page.rect.width or 600.0)
                blocks = [b for b in page.get_text("blocks") if b[6] == 0 and str(b[4]).strip()]
                # Détecter si la page a 2 colonnes nettes
                left_col = [b for b in blocks if b[2] <= width * 0.54]
                right_col = [b for b in blocks if b[0] >= width * 0.46]
                spanning = [b for b in blocks if b not in left_col and b not in right_col]
                if len(left_col) >= 2 and len(right_col) >= 2:
                    ordered = (
                        sorted(spanning, key=lambda b: (round(b[1], 1), round(b[0], 1)))
                        + sorted(left_col, key=lambda b: (round(b[1], 1), round(b[0], 1)))
                        + sorted(right_col, key=lambda b: (round(b[1], 1), round(b[0], 1)))
                    )
                else:
                    ordered = sorted(blocks, key=lambda b: (round(b[1], 1), round(b[0], 1)))
                page_txt = "\n\n".join(str(b[4]).strip() for b in ordered)
                if page_txt.strip():
                    pages_out.append(f"--- PAGE {idx + 1} ---\n{page_txt}")
            page_count = len(doc)
        finally:
            doc.close()

        full_text = _clean_extracted_text("\n\n".join(pages_out))
        if not full_text:
            raise ValueError("Aucun texte extractible trouvé dans ce PDF (PDF scanné image ?).")
        return full_text, {"format": "pdf", "pages": page_count, "language": detect_language(full_text)}

    # Markdown ou texte brut
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        decoded = raw_bytes.decode("latin-1", errors="replace")
    clean = _clean_extracted_text(decoded)
    if not clean:
        raise ValueError("Le fichier scénario est vide.")
    return clean, {
        "format": ext.lstrip(".") or "txt",
        "pages": max(1, len(clean) // 2500),
        "language": detect_language(clean),
    }


def _extract_json_block(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    # Retirer les clôtures ```json ... ```
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    for cand in (raw,):
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        candidate = m.group(0)
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except Exception:
            # Réparation simple des virgules traînantes JSON
            fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                obj = json.loads(fixed)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
    return None


def _split_into_chunks(text: str, max_chars: int = 9500) -> list[str]:
    """Conserve chaque caractère, y compris les paragraphes sans saut de ligne."""
    if max_chars < 1:
        raise ValueError("Taille de bloc invalide")
    chunks = []
    start = 0
    while start + max_chars < len(text):
        end = start + max_chars
        for separator in ("\n\n", "\n", ". ", " "):
            cut = text.rfind(separator, start + max_chars // 2, end)
            if cut >= 0:
                end = cut + len(separator)
                break
        chunks.append(text[start:end])
        start = end
    return chunks + [text[start:]]


async def _condense_source(
    source: str,
    *,
    checkpoint_path: Path | None = None,
    on_progress: Callable[[int, int, int], None] | None = None,
) -> str:
    """Réduire par niveaux avec reprise sur dernier bloc validé et suivi de progression."""
    chunks = _split_into_chunks(source)
    if len(chunks) == 1:
        return source

    src_hash = hashlib.sha1(source.encode("utf-8")).hexdigest()[:16]
    saved_cp: dict[str, Any] = {}
    if checkpoint_path and checkpoint_path.is_file():
        try:
            loaded = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("src_hash") == src_hash:
                saved_cp = loaded
        except Exception:
            saved_cp = {}

    def _save_cp(lvl: int, done_map: dict[str, str]) -> None:
        if not checkpoint_path:
            return
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        checkpoint_path.write_text(
            json.dumps({"src_hash": src_hash, "level": lvl, "summaries": done_map}, ensure_ascii=False),
            encoding="utf-8",
        )

    level = 1
    while True:
        done_map: dict[str, str] = (
            dict(saved_cp.get("summaries") or {})
            if saved_cp.get("level") == level
            else {}
        )
        summaries = []
        for i, chunk in enumerate(chunks, 1):
            key = str(i)
            label = f"niveau {level}, bloc {i}/{len(chunks)}"
            if on_progress:
                on_progress(level, i, len(chunks))
            if key in done_map and done_map[key].strip():
                logger.info("Reprise compilation (%s — bloc déjà validé)", label)
                summaries.append(done_map[key].strip())
                continue
            logger.info("Compilation du scénario, %s", label)
            try:
                result = await llama_service.chat(
                    system_prompt="Archiviste JDR. Résume fidèlement en français sans rien inventer.",
                    user_prompt=(
                        f"Condense ce texte ({label}) en moins de 2400 caractères. "
                        "Conserve les noms, lieux, connexions, enjeux, PNJ, secrets, objets, "
                        "indices et leurs conséquences, statistiques, chronologie et dénouement. "
                        "Garde les références de pages disponibles. Fusionne les doublons.\n"
                        f"TEXTE SOURCE :\n{chunk}"
                    ),
                    temperature=0.25, max_tokens=900,
                )
                if not result or not result.strip():
                    raise ValueError("résumé vide")
            except Exception as exc:
                _save_cp(level, done_map)
                raise RuntimeError(f"Compilation interrompue ({label}) : {exc}") from exc
            cleaned = result.strip()
            done_map[key] = cleaned
            _save_cp(level, done_map)
            summaries.append(cleaned)
        combined = "\n\n".join(summaries)
        if len(combined) <= 11500:
            if checkpoint_path and checkpoint_path.is_file():
                checkpoint_path.unlink(missing_ok=True)
            return combined
        reduced = _split_into_chunks(combined)
        if len(reduced) >= len(chunks):
            raise RuntimeError(f"Résumés trop longs au niveau {level}, aucune partie supprimée.")
        chunks = reduced
        saved_cp = {}
        level += 1


def validate_scenario_pack(pack: dict[str, Any]) -> dict[str, Any]:
    """Validateur post-compilation anti-slop : vérifie cohérence lieux, PNJ, flags et rencontres."""
    errors: list[str] = []
    warnings: list[str] = []

    locs = pack.get("locations") or []
    npcs = pack.get("npcs") or []
    nodes = pack.get("story_nodes") or []
    clocks = pack.get("threat_clocks") or []

    if not locs:
        errors.append("Aucun lieu défini dans le pack.")
    loc_keys = {l.get("key") for l in locs if isinstance(l, dict) and l.get("key")}
    first_loc_key = locs[0].get("key") if locs and isinstance(locs[0], dict) else ""

    if first_loc_key and not any(n.get("location_key") == first_loc_key for n in npcs if isinstance(n, dict)):
        warnings.append("Aucun PNJ d'accueil dans le lieu de départ (acte 1).")

    produced_flags: set[str] = set()
    for n in nodes:
        if not isinstance(n, dict):
            continue
        for uf in n.get("unlock_flags") or []:
            produced_flags.add(str(uf))
        for c in n.get("clues") or []:
            if isinstance(c, dict) and c.get("flag"):
                produced_flags.add(str(c["flag"]))
    for clk in clocks:
        if isinstance(clk, dict) and clk.get("trigger_flag"):
            produced_flags.add(str(clk["trigger_flag"]))

    for n in nodes:
        if not isinstance(n, dict):
            continue
        lkey = n.get("location_key")
        if lkey and lkey not in loc_keys:
            errors.append(f"Nœud {n.get('node_key')} pointe vers un lieu inexistant ({lkey}).")
        req = [str(r) for r in (n.get("required_flags") or []) if str(r).strip()]
        if req and n.get("status") != "locked":
            warnings.append(f"Nœud {n.get('node_key')} a des prérequis ({req}) mais n'est pas verrouillé.")
        for rf in req:
            if rf not in produced_flags:
                errors.append(f"Prérequis impossible sur {n.get('node_key')} : flag '{rf}' jamais produit.")
        enc = n.get("encounter") or {}
        if isinstance(enc, dict):
            for en in enc.get("enemies") or []:
                if not isinstance(en, dict) or not en.get("name"):
                    errors.append(f"Ennemi mal formé dans {n.get('node_key')} : {en!r}")

    for npc in npcs:
        if isinstance(npc, dict) and npc.get("location_key") not in loc_keys:
            errors.append(f"PNJ {npc.get('name')} placé dans un lieu inexistant ({npc.get('location_key')}).")

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


def _pick_narrator_voice_id(genre: str, tone: str) -> str:
    low = f"{genre} {tone}".lower()
    if voice_bank.has_ready_bank():
        candidates: list[str] = []
        if any(w in low for w in ("cyberpunk", "neon", "néon", "shadowrun")):
            candidates = ["narr_cyberpunk_noir", "narrateur_horreur", "narrateur_cinema"]
        elif any(w in low for w in ("warhammer", "grimdark", "vieux monde")):
            candidates = ["narr_warhammer_sombre", "narrateur_cinema"]
        elif any(w in low for w in ("cthulhu", "lovecraft", "horreur", "enquête", "enquete", "1920", "mothership")):
            candidates = ["narrateur_horreur", "narr_cthulhu_feutre", "narr_polar_cynique"]
        elif any(w in low for w in ("féerie", "conte", "steampunk", "flamboyant", "pulp", "lady blackbird")):
            candidates = ["narratrice_conteuse", "narrateur_cinema"]
        elif any(w in low for w in ("médiéval", "medieval")):
            candidates = ["narr_medieval_epique", "narrateur_cinema"]
        else:
            candidates = ["narrateur_cinema"]
        for cid in candidates:
            entry = voice_bank.get(cid)
            if entry and entry.get("locked"):
                return cid
        return "narrateur_cinema"
    return "Ryan"


def _heuristic_compile_markdown_or_text(
    text: str,
    title_hint: str = "",
    filename_fallback: str = "Scénario Importé",
    genre_hint: str = "Dark Fantasy / OSR",
    tone_hint: str = "Tendu, fidèle au module humain",
) -> dict[str, Any]:
    """Compilation déterministe de secours (sans LLM) pour Markdown structuré ou mode hors-ligne."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    first_h1 = next((l.lstrip("#").strip() for l in lines if re.match(r"^#\s+", l)), "")
    title = title_hint.strip() or first_h1 or filename_fallback or "Scénario Importé"

    # Extraire les sections ## comme lieux / nœuds
    sections: list[tuple[str, str]] = []
    cur_title = "Point de Départ"
    cur_body: list[str] = []
    for line in lines:
        if re.match(r"^#{1,3}\s+", line):
            if cur_body:
                sections.append((cur_title, " ".join(cur_body)[:700]))
                cur_body = []
            cur_title = re.sub(r"^#{1,3}\s+", "", line).strip()
        else:
            cur_body.append(line)
    if cur_body:
        sections.append((cur_title, " ".join(cur_body)[:700]))

    if not sections:
        sections = [("Lieu Principal", text[:700])]

    # Filtrer les sections trop courtes et caper à 8 lieux
    usable = [(t, b) for t, b in sections if len(b) >= 30][:8] or sections[:4]

    locations: list[dict[str, Any]] = []
    story_nodes: list[dict[str, Any]] = []
    for idx, (sec_title, sec_body) in enumerate(usable):
        lkey = slugify_key(f"loc_{idx + 1}_{sec_title}")
        nkey = slugify_key(f"node_{idx + 1}_{sec_title}")
        locations.append(
            {
                "key": lkey,
                "name": sec_title[:80],
                "description": sec_body[:380],
                "atmosphere": "Ambiance fidèle au scénario source.",
                "danger_level": min(5, 1 + idx // 2),
                "connects_to": [],
                "discovered": idx < 2,
            }
        )
        story_nodes.append(
            {
                "node_key": nkey,
                "title": sec_title[:80],
                "location_key": lkey,
                "node_type": "climax" if idx == len(usable) - 1 and len(usable) > 1 else "scene",
                "status": "active" if idx == 0 else "available",
                "summary": sec_body[:320],
                "clues": [
                    {
                        "id": f"clue_{idx + 1}",
                        "text": f"Élément clé caché dans {sec_title}",
                        "flag": f"flag_{idx + 1}",
                        "skill": "Investigation",
                        "dc": 12,
                        "found": False,
                    }
                ],
                "required_flags": [],
                "unlock_flags": [f"visited_{idx + 1}"],
                "connected_nodes": [],
                "gm_notes": sec_body[320:650],
            }
        )

    for idx in range(len(locations)):
        conns = []
        if idx > 0:
            conns.append(locations[idx - 1]["key"])
        if idx + 1 < len(locations):
            conns.append(locations[idx + 1]["key"])
        locations[idx]["connects_to"] = conns
        if idx + 1 < len(story_nodes):
            story_nodes[idx]["connected_nodes"] = [story_nodes[idx + 1]["node_key"]]

    first_loc_key = locations[0]["key"]
    return {
        "pack_id": slugify_key(title),
        "title": title,
        "original_title": title,
        "author": "Auteur humain (import local)",
        "license": "Import utilisateur",
        "source_url": "",
        "source_language": detect_language(text),
        "genre": genre_hint,
        "tone": tone_hint,
        "pitch": usable[0][1][:320],
        "world_lore": " ".join(b for _, b in usable[:3])[:900],
        "gm_secret_plot": usable[-1][1][:600],
        "time_of_day": "Crépuscule",
        "weather": "Atmosphère tendue",
        "locations": locations,
        "npcs": [
            {
                "key": "npc_temoin",
                "name": "Le Témoin",
                "role": "Contact initial",
                "location_key": first_loc_key,
                "personality": "Sur ses gardes, pragmatique.",
                "motivations": "Survivre et obtenir l'aide des aventuriers.",
                "knows": usable[0][1][:220],
                "secrets": "Il sait que le danger est plus proche qu'il n'y paraît.",
                "crack_condition": "Persuasion ou Intuition DD 12.",
                "relation": 5,
                "mood": "Tendu",
                "voice_hint": "homme mûr, voix grave",
            }
        ],
        "story_nodes": story_nodes,
        "threat_clocks": [
            {
                "clock_key": "clk_menace_principale",
                "title": "Escalade de la Menace",
                "description": "La situation se détériore si le groupe échoue ou tarde trop.",
                "segments_max": 4,
                "hidden": False,
                "advance_on": ["failed_roll", "time_advance", "stagnation"],
                "milestones": [{"at": 2, "event": "Les adversaires repèrent la présence du groupe et se réorganisent."}],
                "trigger_event": "La menace passe à l'offensive directe contre les aventuriers !",
                "trigger_flag": "threat_escalated",
                "stop_flag": f"visited_{len(story_nodes)}",
            }
        ],
        "quests": [
            {
                "title": f"Objectif — {title}",
                "description": usable[0][1][:240],
                "objectives": [n["title"] for n in story_nodes[:4]],
                "reward": "Survie & trésors du scénario",
            }
        ],
        "intro_narration": usable[0][1][:420],
    }


async def compile_text_to_pack(
    source_text: str,
    *,
    filename: str = "scenario.md",
    title_override: str = "",
    genre_override: str = "",
    tone_override: str = "",
    author_override: str = "",
    license_override: str = "",
    source_url: str = "",
    use_ai: bool = True,
) -> dict[str, Any]:
    """Compile un texte brut de scénario (FR ou EN) en Pack Scénario structuré 100 % français."""
    src_lang = detect_language(source_text)
    default_title = title_override.strip() or Path(filename).stem.replace("_", " ").replace("-", " ").title()

    if not use_ai:
        pack = _heuristic_compile_markdown_or_text(
            source_text,
            title_hint=title_override.strip(),
            filename_fallback=default_title,
            genre_hint=genre_override or "Fantasy / OSR",
            tone_hint=tone_override or "Immersif",
        )
        return normalize_scenario_pack(
            pack,
            author=author_override,
            license_str=license_override,
            source_url=source_url,
            source_language=src_lang,
        )

    # Un bloc déjà résumé n'est jamais refait : relancer le même fichier reprend là où il s'était arrêté.
    source_id = hashlib.sha1(source_text.encode("utf-8")).hexdigest()[:16]
    condensed_source = await _condense_source(
        source_text, checkpoint_path=DATA_DIR / "compile_checkpoints" / f"{source_id}.json"
    )
    ai_failures: list[str] = []

    lang_instruction = (
        "Le scénario source est en ANGLAIS : traduis et adapte TOUT (titres, lieux, descriptions, indices, horloges, PNJ, narration d'ouverture) dans un FRANÇAIS littéraire, idiomatique et percutant."
        if src_lang == "en"
        else "Le scénario source est en FRANÇAIS : préserve fidèlement son style, ses noms propres, ses secrets et sa noirceur."
    )

    universe = detect_universe_slug(f"{genre_override} {default_title}")
    voice_catalog_hint = ", ".join(
        v["id"] for v in voice_bank.list_voices()
        if v.get("locked") and not v["id"].startswith("narr")
        and (not universe or universe in v["universes"] or "universel" in v["universes"])
    ) or "laisser vide pour le casting automatique"
    shared_sys = "Tu es un compilateur JSON strict pour le moteur JDR Chroniques. Réponds UNIQUEMENT par un objet JSON valide, concis, en français."
    shared_prefix = (
        f"SCÉNARIO SOURCE ({'EN -> traduire intégralement en FRANÇAIS' if src_lang == 'en' else 'FR'}) :\n"
        f"{condensed_source}\n\n"
        f"CONSIGNE : {lang_instruction} Reste fidèle au module humain, sans clichés IA, concis (1-2 phrases courtes par champ).\n"
    )

    # PASSE 1 : Métadonnées, Lieux connectés, Quête & Narration d'ouverture (~900 tokens)
    overrides_txt = " ".join(
        x
        for x in (
            f"Titre souhaité: {title_override}." if title_override else "",
            f"Genre souhaité: {genre_override}." if genre_override else "",
            f"Ton souhaité: {tone_override}." if tone_override else "",
        )
        if x
    )
    pass_1_prompt = (
        shared_prefix
        + f"""{overrides_txt}
TÂCHE 1/3 : Produis les métadonnées, 4 à 6 lieux fidèles au module, la quête principale et l'ouverture en JSON strict :
{{
  "title": "Titre en français",
  "original_title": "Titre original",
  "author": "Auteur du module",
  "genre": "Genre précis",
  "tone": "Ton bref",
  "pitch": "Accroche courte joueurs (2 phrases, sans spoiler)",
  "world_lore": "Contexte joueurs (2-3 phrases)",
  "gm_secret_plot": "Vérité cachée complète du module pour le MJ (3-5 phrases)",
  "time_of_day": "Crépuscule",
  "weather": "Ambiance météo brève",
  "locations": [
    {{
      "key": "loc_1",
      "name": "Nom du lieu",
      "description": "Description concrète (1-2 phrases)",
      "atmosphere": "Sons et odeurs (1 phrase)",
      "danger_level": 2,
      "connects_to": ["loc_2"],
      "discovered": true
    }}
  ],
  "quests": [
    {{"title": "Objectif principal", "description": "Enjeu clair", "objectives": ["Piste 1", "Piste 2", "Piste 3"], "reward": "Récompense / enjeu"}}
  ],
  "intro_narration": "Ouverture immersive de 2-3 phrases au présent."
}}"""
    )

    generated: dict[str, Any] | None = None
    try:
        raw_1 = await llama_service.chat(
            system_prompt=shared_sys,
            user_prompt=pass_1_prompt,
            temperature=0.3,
            max_tokens=2400,
            json_mode=True,
        )
        generated = _extract_json_block(raw_1)
        if not generated:
            logger.warning("Passe 1 JSON non parsable (len=%d): %s", len(raw_1), raw_1[:240])
            ai_failures.append("lieux et intrigue")
    except Exception as exc:
        logger.warning("Compilation LLM Passe 1 échouée (%s), repli déterministe activé.", exc)
        ai_failures.append("lieux et intrigue")

    # PASSE 2 : PNJ enrichis (motivations/knows/secrets/crack_condition + voix FR) (~900 tokens, KV-cache hit !)
    if generated and generated.get("locations"):
        loc_summary = ", ".join(
            f"{l.get('key', f'loc_{i+1}')}={l.get('name', '')}"
            for i, l in enumerate(generated["locations"])
            if isinstance(l, dict)
        )
        pass_2_prompt = (
            shared_prefix
            + f"""TÂCHE 2/3 : Pour « {generated.get('title', default_title)} », génère 3 à 5 PNJ / factions clés du module + 1 réplique d'ouverture en JSON strict.
Clés de lieux EXACTES pour `location_key` : {loc_summary}
Voix FR disponibles pour `voice_speaker` (choisir une voix différente par PNJ) : {voice_catalog_hint}

Format JSON :
{{
  "npcs": [
    {{
      "key": "npc_1",
      "name": "Nom du PNJ",
      "role": "Rôle exact",
      "location_key": "loc_1",
      "public_look": "Apparence visible au premier regard, sans rien trahir de ses secrets (1 phrase)",
      "personality": "Tempérament (1 phrase)",
      "motivations": "Ce qu'il veut",
      "knows": "Ce qu'il sait",
      "secrets": "Ce qu'il cache",
      "crack_condition": "Condition concrète pour qu'il craque (preuve ou jet DD)",
      "relation": 0,
      "mood": "Humeur",
      "hp_max": 18,
      "ac": 12,
      "attack_bonus": 3,
      "damage_dice": "1d6+1",
      "voice_hint": "timbre bref",
      "voice_speaker": "id_banque_fr"
    }}
  ],
  "intro_npc_line": {{"npc_name": "Nom du 1er PNJ en loc_1", "emotion": "émotion", "text": "Première réplique directe (1-2 phrases)."}}
}}"""
        )
        try:
            raw_2 = await llama_service.chat(
                system_prompt=shared_sys,
                user_prompt=pass_2_prompt,
                temperature=0.3,
                max_tokens=2200,
                json_mode=True,
            )
            npc_obj = _extract_json_block(raw_2)
            if npc_obj:
                if npc_obj.get("npcs"):
                    generated["npcs"] = npc_obj["npcs"]
                if npc_obj.get("intro_npc_line"):
                    generated["intro_npc_line"] = npc_obj["intro_npc_line"]
            else:
                logger.warning("Passe 2 JSON non parsable (len=%d): %s", len(raw_2), raw_2[:240])
                ai_failures.append("personnages")
        except Exception as exc:
            logger.warning("Compilation LLM Passe 2 échouée: %s", exc)
            ai_failures.append("personnages")

        # PASSE 3a : Graphe de Nœuds (`story_nodes` uniquement, KV-cache hit -> jamais tronqué !)
        npc_summary = ", ".join(
            str(n.get("name", "")) for n in (generated.get("npcs") or []) if isinstance(n, dict)
        )
        pass_3a_prompt = (
            shared_prefix
            + f"""TÂCHE 3/4 : (le dernier nœud est le dénouement : "node_type": "climax", "status": "locked", et ses `required_flags` reprennent le `flag` d'un indice ou un `unlock_flags` d'un nœud précédent) Pour « {generated.get('title', default_title)} », construis le graphe de 4 à 6 nœuds (`story_nodes`, 1 phrase concise par champ) en JSON strict.
Clés de lieux EXACTES pour `location_key` : {loc_summary}
PNJ créés : {npc_summary}

Format JSON :
{{
  "story_nodes": [
    {{
      "node_key": "node_1",
      "title": "Titre de la scène",
      "location_key": "loc_1",
      "node_type": "scene",
      "status": "active",
      "summary": "Enjeu / dilemme concret (1 phrase)",
      "clues": [
        {{"id": "clue_1", "text": "Indice concret court", "flag": "slug_flag", "skill": "Perception", "dc": 12}}
      ],
      "required_flags": [],
      "unlock_flags": ["flag_1"],
      "connected_nodes": ["node_2"],
      "encounter": {{"reason": "Motif si combat", "enemies": [{{"name": "Ennemi", "hp_max": 14, "ac": 12, "attack_bonus": 3, "damage_dice": "1d6+1"}}]}},
      "gm_notes": "Piège ou solution rusée (1 phrase)"
    }}
  ]
}}"""
        )
        try:
            raw_3a = await llama_service.chat(
                system_prompt=shared_sys,
                user_prompt=pass_3a_prompt,
                temperature=0.3,
                max_tokens=2600,
                json_mode=True,
            )
            nodes_obj = _extract_json_block(raw_3a)
            if nodes_obj and nodes_obj.get("story_nodes"):
                generated["story_nodes"] = nodes_obj["story_nodes"]
            else:
                logger.warning("Passe 3a JSON non parsable (len=%d): %s", len(raw_3a), raw_3a[:200])
                ai_failures.append("scènes et indices")
        except Exception as exc:
            logger.warning("Compilation LLM Passe 3a échouée: %s", exc)
            ai_failures.append("scènes et indices")

        # PASSE 3b : Horloges de Menace (`threat_clocks`, ~400 tokens, KV-cache hit !)
        flag_hints = ", ".join(
            str(f)
            for n in (generated.get("story_nodes") or [])
            if isinstance(n, dict)
            for f in (n.get("unlock_flags") or [])
        )[:300]
        pass_3b_prompt = (
            shared_prefix
            + f"""TÂCHE 4/4 : Pour « {generated.get('title', default_title)} », construis 2 à 3 **Horloges de Menace** (`threat_clocks`, façon Blades in the Dark) en JSON strict.
Flags existants réutilisables pour `stop_flag` : {flag_hints or 'scenario_resolved'}

Format JSON :
{{
  "threat_clocks": [
    {{
      "clock_key": "clk_1",
      "title": "Titre de l'horloge",
      "description": "Menace en coulisses (1 phrase)",
      "segments_max": 4,
      "hidden": false,
      "advance_on": ["failed_roll", "time_advance", "stagnation"],
      "milestones": [{{"at": 2, "event": "Signe avant-coureur concret"}}],
      "trigger_event": "Événement dramatique concret à l'échéance",
      "trigger_flag": "flag_declenche",
      "stop_flag": "flag_arret"
    }}
  ]
}}"""
        )
        try:
            raw_3b = await llama_service.chat(
                system_prompt=shared_sys,
                user_prompt=pass_3b_prompt,
                temperature=0.3,
                max_tokens=1400,
                json_mode=True,
            )
            clk_obj = _extract_json_block(raw_3b)
            if clk_obj and clk_obj.get("threat_clocks"):
                generated["threat_clocks"] = clk_obj["threat_clocks"]
            else:
                logger.warning("Passe 3b JSON non parsable (len=%d): %s", len(raw_3b), raw_3b[:200])
                ai_failures.append("menaces")
        except Exception as exc:
            logger.warning("Compilation LLM Passe 3b échouée: %s", exc)
            ai_failures.append("menaces")

        # Garde-fou déterministe : garantir au moins des nœuds et 1 horloge si la passe 3a/3b a échoué
        if not generated.get("story_nodes"):
            generated["story_nodes"] = [
                {
                    "node_key": slugify_key(f"node_{i + 1}_{l.get('name', 'scene')}"),
                    "title": l.get("name", f"Scène {i + 1}"),
                    "location_key": l.get("key", f"loc_{i + 1}"),
                    "node_type": "climax" if i == len(generated["locations"]) - 1 else "scene",
                    "status": "active" if i == 0 else "available",
                    "summary": l.get("description", ""),
                    "clues": [],
                    "required_flags": [],
                    "unlock_flags": [f"explored_{i + 1}"],
                    "connected_nodes": [],
                    "gm_notes": l.get("atmosphere", ""),
                }
                for i, l in enumerate(generated["locations"])
                if isinstance(l, dict)
            ]
        if not generated.get("threat_clocks"):
            generated["threat_clocks"] = [
                {
                    "clock_key": "clk_tension_scenario",
                    "title": "Escalade de la Menace",
                    "description": "Les forces adverses réagissent pendant que le temps file.",
                    "segments_max": 4,
                    "hidden": False,
                    "advance_on": ["failed_roll", "time_advance", "stagnation"],
                    "milestones": [{"at": 2, "event": "La pression monte : un signe concret avertit d'un danger imminent."}],
                    "trigger_event": "La menace principale frappe directement les aventuriers !",
                    "trigger_flag": "threat_triggered",
                    "stop_flag": "",
                }
            ]

    if not generated or not generated.get("locations"):
        generated = _heuristic_compile_markdown_or_text(
            source_text,
            title_hint=title_override.strip(),
            filename_fallback=default_title,
            genre_hint=genre_override or "Dark Fantasy / OSR",
            tone_hint=tone_override or "Immersif",
        )

    if title_override.strip():
        generated["title"] = title_override.strip()
    if genre_override.strip():
        generated["genre"] = genre_override.strip()
    if tone_override.strip():
        generated["tone"] = tone_override.strip()
    if ai_failures:
        generated["compile_warnings"] = [
            f"L'IA n'a pas su lire : {', '.join(ai_failures)}. Cette partie vient d'un découpage automatique, à relire."
        ]

    return normalize_scenario_pack(
        generated,
        author=author_override,
        license_str=license_override,
        source_url=source_url,
        source_language=src_lang,
    )


def repair_story_graph(nodes: list[dict[str, Any]], clocks: list[dict[str, Any]]) -> list[str]:
    """Rend le scénario finissable : un dénouement existe, et aucune scène n'attend un fait impossible."""
    notes: list[str] = []
    if len(nodes) > 1 and not any(n["node_type"] == "climax" for n in nodes):
        nodes[-1]["node_type"] = "climax"
        notes.append(f"Aucun dénouement indiqué : « {nodes[-1]['title']} » en tient lieu.")
    produced = {c["trigger_flag"] for c in clocks if c.get("trigger_flag")}
    for n in nodes:
        produced.update(n["unlock_flags"])
        produced.update(c["flag"] for c in n["clues"] if c.get("flag"))
    for n in nodes:
        own = set(n["unlock_flags"]) | {c["flag"] for c in n["clues"] if c.get("flag")}
        elsewhere = {f for o in nodes if o is not n
                     for f in [*o["unlock_flags"], *(c["flag"] for c in o["clues"] if c.get("flag"))]}
        impossible = [f for f in n["required_flags"]
                      if f not in produced or (f in own and f not in elsewhere)]
        if impossible:
            n["required_flags"] = [f for f in n["required_flags"] if f not in impossible]
            if not n["required_flags"] and n["status"] == "locked":
                n["status"] = "available"
            notes.append(f"« {n['title']} » attendait un fait que rien ne produit ({', '.join(impossible)}) : condition retirée.")
    return notes


def normalize_scenario_pack(
    pack: dict[str, Any],
    *,
    author: str = "",
    license_str: str = "",
    source_url: str = "",
    source_language: str = "",
) -> dict[str, Any]:
    """Valide et normalise un Pack Scénario (clés uniques, sorties bidirectionnelles, voix, horloges)."""
    out = dict(pack)
    title = str(out.get("title") or "Scénario sans titre").strip()
    out["title"] = title
    out["pack_id"] = slugify_key(out.get("pack_id") or title)
    out["original_title"] = str(out.get("original_title") or title).strip()
    out["author"] = author.strip() or str(out.get("author") or "Auteur humain").strip()
    out["license"] = license_str.strip() or str(out.get("license") or "Gratuit / Communauté").strip()
    out["source_url"] = source_url.strip() or str(out.get("source_url") or "").strip()
    out["source_language"] = source_language or str(out.get("source_language") or "fr")
    out["genre"] = str(out.get("genre") or "Fantasy / OSR").strip()
    out["tone"] = str(out.get("tone") or "Immersif et tendu").strip()
    out["pitch"] = str(out.get("pitch") or title).strip()
    out["world_lore"] = str(out.get("world_lore") or out["pitch"]).strip()
    out["gm_secret_plot"] = str(out.get("gm_secret_plot") or "").strip()
    out["time_of_day"] = str(out.get("time_of_day") or "Crépuscule").strip()
    out["weather"] = str(out.get("weather") or "Atmosphère chargée").strip()
    out["narrator_voice_id"] = str(
        out.get("narrator_voice_id") or _pick_narrator_voice_id(out["genre"], out["tone"])
    ).strip()

    # 1. Lieux + sorties bidirectionnelles garanties
    raw_locs = out.get("locations") or []
    norm_locs: list[dict[str, Any]] = []
    seen_loc_keys: set[str] = set()
    for i, loc in enumerate(raw_locs):
        if not isinstance(loc, dict) or not loc.get("name"):
            continue
        k = slugify_key(loc.get("key") or f"loc_{i + 1}_{loc['name']}")
        if k in seen_loc_keys:
            k = f"{k}_{i + 1}"
        seen_loc_keys.add(k)
        norm_locs.append(
            {
                "key": k,
                "name": str(loc["name"]).strip(),
                "description": str(loc.get("description") or "").strip(),
                "atmosphere": str(loc.get("atmosphere") or "").strip(),
                "danger_level": max(1, min(5, _to_int(loc.get("danger_level"), 1))),
                "connects_to": [slugify_key(c) for c in (loc.get("connects_to") or []) if str(c).strip()],
                "discovered": bool(loc.get("discovered", i < 2)),
            }
        )
    if not norm_locs:
        norm_locs.append(
            {
                "key": "loc_depart",
                "name": "Point de Départ",
                "description": out["pitch"],
                "atmosphere": "Tension latente.",
                "danger_level": 1,
                "connects_to": [],
                "discovered": True,
            }
        )

    loc_by_key = {l["key"]: l for l in norm_locs}
    # Garder uniquement des connexions valides et assurer la réciprocité
    for l in norm_locs:
        valid_conns = [c for c in l["connects_to"] if c in loc_by_key and c != l["key"]]
        l["connects_to"] = list(dict.fromkeys(valid_conns))
    for l in norm_locs:
        for target_k in l["connects_to"]:
            if l["key"] not in loc_by_key[target_k]["connects_to"]:
                loc_by_key[target_k]["connects_to"].append(l["key"])
    # S'assurer qu'aucun lieu n'est complètement isolé s'il y a > 1 lieu
    if len(norm_locs) > 1:
        for i, l in enumerate(norm_locs):
            if not l["connects_to"]:
                neighbor = norm_locs[max(0, i - 1) if i > 0 else 1]
                l["connects_to"].append(neighbor["key"])
                neighbor["connects_to"].append(l["key"])
    norm_locs[0]["discovered"] = True
    out["locations"] = norm_locs
    first_loc_key = norm_locs[0]["key"]

    # 2. PNJ enrichis
    norm_npcs: list[dict[str, Any]] = []
    for i, n in enumerate(out.get("npcs") or []):
        if not isinstance(n, dict) or not n.get("name"):
            continue
        lkey = slugify_key(n.get("location_key") or first_loc_key)
        if lkey not in loc_by_key:
            lkey = first_loc_key
        norm_npcs.append(
            {
                "key": slugify_key(n.get("key") or f"npc_{i + 1}_{n['name']}"),
                "name": str(n["name"]).strip(),
                "role": str(n.get("role") or "Personnage").strip(),
                "public_role": str(n.get("public_role") or "").strip(),  # titre montré aux joueurs
                "role_reveal": slugify_key(str(n.get("role_reveal") or "")) if n.get("role_reveal") else "",
                "public_look": str(n.get("public_look") or "").strip(),  # ce que l'on voit de lui, sans rien trahir
                "location_key": lkey,
                "personality": str(n.get("personality") or "").strip(),
                "motivations": str(n.get("motivations") or n.get("ce_qu_il_veut") or "").strip(),
                "knows": str(n.get("knows") or n.get("ce_qu_il_sait") or "").strip(),
                "secrets": str(n.get("secrets") or n.get("ce_qu_il_cache") or "").strip(),
                "crack_condition": str(n.get("crack_condition") or n.get("condition_craquage") or "").strip(),
                "relation": max(-100, min(100, _to_int(n.get("relation")))),
                "mood": str(n.get("mood") or "Neutre").strip(),
                "hp_max": max(6, _to_int(n.get("hp_max"), 16)),
                "ac": max(9, min(20, _to_int(n.get("ac"), 12))),
                "attack_bonus": max(0, min(10, _to_int(n.get("attack_bonus"), 3))),
                "damage_dice": str(n.get("damage_dice") or "1d6+1").strip(),
                "equipment": belongings.clean(n.get("equipment")),
                "gold": max(0, min(500, _to_int(n.get("gold")))),
                "voice_hint": str(n.get("voice_hint") or "").strip(),
                "voice_speaker": str(n.get("voice_speaker") or "").strip(),
                "voice_fx": str(n.get("voice_fx") or "").strip(),
            }
        )
    out["npcs"] = norm_npcs

    # 3. Nœuds d'histoire
    norm_nodes: list[dict[str, Any]] = []
    seen_nkeys: set[str] = set()
    for i, node in enumerate(out.get("story_nodes") or []):
        if not isinstance(node, dict) or not node.get("title"):
            continue
        nk = slugify_key(node.get("node_key") or node.get("key") or f"node_{i + 1}_{node['title']}")
        if nk in seen_nkeys:
            nk = f"{nk}_{i + 1}"
        seen_nkeys.add(nk)
        lkey = slugify_key(node.get("location_key") or "") if node.get("location_key") else ""
        if lkey and lkey not in loc_by_key:
            lkey = first_loc_key if i == 0 else ""

        clues_clean: list[dict[str, Any]] = []
        for ci, c in enumerate(node.get("clues") or []):
            if isinstance(c, str) and c.strip():
                clues_clean.append(
                    {
                        "id": f"{nk}_c{ci + 1}",
                        "text": c.strip(),
                        "flag": slugify_key(f"clue_{nk}_{ci + 1}"),
                        "skill": "Investigation",
                        "dc": 12,
                        "found": False,
                    }
                )
            elif isinstance(c, dict) and c.get("text"):
                clues_clean.append(
                    {
                        "id": slugify_key(c.get("id") or f"{nk}_c{ci + 1}"),
                        "text": str(c["text"]).strip(),
                        "flag": slugify_key(c.get("flag") or "") if c.get("flag") else "",
                        "skill": str(c.get("skill") or "Investigation").strip(),
                        "dc": max(5, min(25, _to_int(c.get("dc"), 12))) if c.get("dc") else 0,
                        "found": bool(c.get("found", False)),
                        **({"item": str(c["item"]).strip()} if c.get("item") else {}),
                    }
                )

        status = str(node.get("status") or ("active" if i == 0 else "available")).lower()
        if status not in ("locked", "available", "active", "resolved"):
            status = "available"
        req_flags = [slugify_key(f) for f in (node.get("required_flags") or []) if str(f).strip()]
        if req_flags and status in ("available", "active"):
            status = "locked"
        elif status == "active" and i > 0 and lkey and lkey != first_loc_key:
            status = "available"

        raw_enc = node.get("encounter") if isinstance(node.get("encounter"), dict) else {}
        norm_enemies: list[dict[str, Any]] = []
        npc_by_low = {n["name"].lower(): n for n in norm_npcs}
        for en in raw_enc.get("enemies") or []:
            if isinstance(en, str) and en.strip():
                matched_npc = npc_by_low.get(en.strip().lower())
                norm_enemies.append(
                    {
                        "name": matched_npc["name"] if matched_npc else en.strip(),
                        "hp_max": matched_npc["hp_max"] if matched_npc else 14,
                        "ac": matched_npc["ac"] if matched_npc else 12,
                        "attack_bonus": matched_npc["attack_bonus"] if matched_npc else 3,
                        "damage_dice": matched_npc["damage_dice"] if matched_npc else "1d6+1",
                    }
                )
            elif isinstance(en, dict) and en.get("name"):
                norm_enemies.append(
                    {
                        "name": str(en["name"]).strip(),
                        "hp_max": max(4, _to_int(en.get("hp_max"), 14)),
                        "ac": max(8, min(22, _to_int(en.get("ac"), 12))),
                        "attack_bonus": max(0, min(12, _to_int(en.get("attack_bonus"), 3))),
                        "damage_dice": str(en.get("damage_dice") or "1d6+1").strip(),
                    }
                )
        enc = {"reason": str(raw_enc.get("reason") or node["title"]).strip(), "enemies": norm_enemies} if norm_enemies else {}
        norm_nodes.append(
            {
                "node_key": nk,
                "title": str(node["title"]).strip(),
                "location_key": lkey,
                "node_type": str(node.get("node_type") or "scene").strip(),
                "status": status,
                "summary": str(node.get("summary") or "").strip(),
                "clues": clues_clean,
                "required_flags": req_flags,
                "unlock_flags": [slugify_key(f) for f in (node.get("unlock_flags") or []) if str(f).strip()],
                "connected_nodes": [slugify_key(cn) for cn in (node.get("connected_nodes") or []) if str(cn).strip()],
                "encounter": enc if enc.get("enemies") else {},
                "gm_notes": str(node.get("gm_notes") or "").strip(),
                "order_index": i + 1,
            }
        )
    if norm_nodes and not any(n["status"] == "active" for n in norm_nodes):
        norm_nodes[0]["status"] = "active"
    out["story_nodes"] = norm_nodes

    # 4. Horloges de Menace
    norm_clocks: list[dict[str, Any]] = []
    seen_ckeys: set[str] = set()
    for i, clk in enumerate(out.get("threat_clocks") or []):
        if not isinstance(clk, dict) or not clk.get("title"):
            continue
        ck = slugify_key(clk.get("clock_key") or clk.get("key") or f"clk_{i + 1}_{clk['title']}")
        if ck in seen_ckeys:
            ck = f"{ck}_{i + 1}"
        seen_ckeys.add(ck)
        seg_max = max(2, min(12, _to_int(clk.get("segments_max"), 4)))
        milestones = []
        for ms in clk.get("milestones") or []:
            if isinstance(ms, dict) and ms.get("event"):
                at = max(1, min(seg_max - 1, _to_int(ms.get("at"), seg_max // 2)))
                milestones.append({"at": at, "event": str(ms["event"]).strip()})
        adv_on = [str(a).strip() for a in (clk.get("advance_on") or ["failed_roll", "time_advance", "stagnation"]) if str(a).strip()]
        norm_clocks.append(
            {
                "clock_key": ck,
                "title": str(clk["title"]).strip(),
                "description": str(clk.get("description") or "").strip(),
                "segments_filled": max(0, min(seg_max, _to_int(clk.get("segments_filled")))),
                "segments_max": seg_max,
                "status": "active",
                "hidden": bool(clk.get("hidden", i > 0)),
                "advance_on": adv_on,
                "milestones": milestones,
                "trigger_event": str(clk.get("trigger_event") or f"{clk['title']} atteint son point de rupture !").strip(),
                "trigger_flag": slugify_key(clk["trigger_flag"]) if clk.get("trigger_flag") else "",
                "stop_flag": slugify_key(clk["stop_flag"]) if clk.get("stop_flag") else "",
            }
        )
    out["threat_clocks"] = norm_clocks

    out["quests"] = out.get("quests") if isinstance(out.get("quests"), list) else []
    out["pregen_players"] = out.get("pregen_players") if isinstance(out.get("pregen_players"), list) else []
    out["intro_narration"] = str(out.get("intro_narration") or out["pitch"]).strip()
    return out


def save_scenario_pack(pack: dict[str, Any], directory: Path = SCENARIOS_DIR) -> Path:
    """Sauvegarde un Pack Scénario compilé dans `data/scenarios/<pack_id>.json`."""
    directory.mkdir(parents=True, exist_ok=True)
    pid = slugify_key(pack.get("pack_id") or pack.get("title") or "scenario")
    pack["pack_id"] = pid
    out_path = directory / f"{pid}.json"
    if out_path.is_file():
        out_path.replace(out_path.with_suffix(".json.bak"))  # L'ancienne version reste récupérable.
    out_path.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def list_scenario_library(directory: Path = SCENARIOS_DIR) -> list[dict[str, Any]]:
    """Liste tous les packs de scénarios humains compilés disponibles dans `data/scenarios/`."""
    if not directory.exists():
        return []
    items: list[dict[str, Any]] = []
    for p in sorted(directory.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("title"):
                continue
            items.append(
                {
                    "pack_id": data.get("pack_id") or p.stem,
                    "title": data.get("title", p.stem),
                    "original_title": data.get("original_title", ""),
                    "author": data.get("author", "Auteur humain"),
                    "license": data.get("license", ""),
                    "source_url": data.get("source_url", ""),
                    "genre": data.get("genre", ""),
                    "tone": data.get("tone", ""),
                    "pitch": data.get("pitch", ""),
                    "locations_count": len(data.get("locations") or []),
                    "npcs_count": len(data.get("npcs") or []),
                    "nodes_count": len(data.get("story_nodes") or []),
                    "clocks_count": len(data.get("threat_clocks") or []),
                    "pregen_count": len(data.get("pregen_players") or []),
                    "path": str(p),
                }
            )
        except Exception as exc:
            logger.warning("Pack scénario illisible %s: %s", p.name, exc)
    return items


def load_scenario_pack_by_id(pack_id: str, directory: Path = SCENARIOS_DIR) -> dict[str, Any] | None:
    safe_id = slugify_key(pack_id)
    p = directory / f"{safe_id}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


SOURCE_CATALOG_PATH = SCENARIOS_DIR / "source_catalog.json"


def catalog_pdf_path(item: dict[str, Any]) -> Path:
    rel = Path(item["rel_path"])
    return SCENARIOS_DIR / rel.relative_to("data/scenarios")


def list_source_catalog(category: str = "") -> dict[str, Any]:
    """Retourne le catalogue des 50 scénarios PDF humains téléchargés localement par catégorie."""
    if not SOURCE_CATALOG_PATH.exists():
        return {"count": 0, "categories": [], "scenarios": []}
    try:
        raw = json.loads(SOURCE_CATALOG_PATH.read_text(encoding="utf-8"))
        all_items = raw.get("scenarios") or []
    except Exception:
        return {"count": 0, "categories": [], "scenarios": []}

    compiled_ids = {p.stem for p in SCENARIOS_DIR.glob("*.json") if p.name != "source_catalog.json"}
    cat_counts: dict[str, dict[str, Any]] = {}
    enriched: list[dict[str, Any]] = []
    for item in all_items:
        c = item.get("category", "autre")
        clabel = item.get("category_label", c)
        if c not in cat_counts:
            cat_counts[c] = {"slug": c, "label": clabel, "count": 0}
        cat_counts[c]["count"] += 1
        file_exists = catalog_pdf_path(item).is_file()
        if not file_exists:
            continue
        pack_guess = slugify_key(item.get("title", ""))
        item_copy = {**item, "compiled": pack_guess in compiled_ids}
        if not category or category == "all" or c == category:
            enriched.append(item_copy)

    return {
        "count": len(enriched),
        "total": len(all_items),
        "categories": list(cat_counts.values()),
        "scenarios": enriched,
    }


def get_source_catalog_item(source_id: str) -> dict[str, Any] | None:
    if not SOURCE_CATALOG_PATH.exists():
        return None
    try:
        raw = json.loads(SOURCE_CATALOG_PATH.read_text(encoding="utf-8"))
        for item in raw.get("scenarios") or []:
            if item.get("source_id") == source_id:
                return item
    except Exception:
        return None
    return None


def instantiate_scenario_pack(
    db: Database,
    engine: WorldEngine,
    pack: dict[str, Any],
    *,
    campaign_id: str | None = None,
) -> dict[str, Any]:
    """Instancie un Pack Scénario normalisé en campagne jouable complète dans SQLite."""
    norm = normalize_scenario_pack(pack)
    camp_id = campaign_id or new_id("camp")

    narr_sp = voice_bank.narrator_voice() or norm.get("narrator_voice_id") or _pick_narrator_voice_id(norm["genre"], norm["tone"])
    narr_entry = voice_bank.get(narr_sp) if voice_bank.has_ready_bank() else None
    narr_fx = (narr_entry or {}).get("default_fx", "narrator")
    if not voice_bank.has_ready_bank() and narr_sp.startswith("narrat"):
        narr_sp = "Ryan"

    source_label = f"{norm['original_title']} — {norm['author']}"
    if norm.get("license"):
        source_label += f" ({norm['license']})"

    db.create_campaign(
        {
            "id": camp_id,
            "title": norm["title"],
            "genre": norm["genre"],
            "tone": norm["tone"],
            "pitch": norm["pitch"],
            "world_lore": norm["world_lore"],
            "gm_secret_plot": norm["gm_secret_plot"],
            "day": 1,
            "time_of_day": norm["time_of_day"],
            **({"world_minutes": max(0, min(1439, _to_int(norm["start_minutes"], 1110)))} if norm.get("start_minutes") is not None else {}),
            "weather": norm["weather"],
            "source_scenario": source_label,
            "director_meta": {
                "pack_id": norm["pack_id"],
                "author": norm["author"],
                "license": norm["license"],
                "source_url": norm["source_url"],
                "original_title": norm["original_title"],
                "turns_without_progress": 0,
                "total_turns": 0,
                "pending_events": [],
                # Facultatif : objectifs successifs ({"flag", "text"}) et personnages dont une scène ne peut se passer.
                "goals": [g for g in norm.get("goals") or [] if isinstance(g, dict)],
                "needs": norm.get("needs") if isinstance(norm.get("needs"), dict) else {},
                # Facultatif aussi : niveau de départ, actes fermés, fins prévues, drapeau gagné par un combat.
                "start_level": max(1, min(5, _to_int(norm.get("start_level"), 1))),
                "gated": bool(norm.get("gated")),
                "endings": [e for e in norm.get("endings") or [] if isinstance(e, dict) and e.get("text")],
                "closing_deals": [d for d in norm.get("closing_deals") or [] if isinstance(d, dict) and d.get("with") and d.get("node") and d.get("flag")],
                "win_flags": {str(n.get("node_key")): str(n["win_flag"]) for n in pack.get("story_nodes") or [] if isinstance(n, dict) and n.get("win_flag")},
            },
            "narrator_voice": {
                "speaker": narr_sp,
                "style": f"Voix cinématique de narrateur français ({norm['genre']}, {norm['tone']}).",
                "fx": narr_fx,
            },
        }
    )

    # 1. Créer les lieux et résoudre les connexions
    loc_key_to_id: dict[str, str] = {}
    for loc in norm["locations"]:
        loc_key_to_id[loc["key"]] = new_id("loc")

    first_loc_id = ""
    for loc in norm["locations"]:
        lid = loc_key_to_id[loc["key"]]
        if not first_loc_id:
            first_loc_id = lid
        conns = [loc_key_to_id[c] for c in loc["connects_to"] if c in loc_key_to_id]
        db.upsert_location(
            camp_id,
            {
                "id": lid,
                "name": loc["name"],
                "description": loc["description"],
                "atmosphere": loc["atmosphere"],
                "danger_level": loc["danger_level"],
                "connections": conns,
                "discovered": loc["discovered"],
            },
        )
    db.update_campaign(camp_id, {"current_location_id": first_loc_id})

    # 2. Créer les PNJ avec casting automatique sur la Banque de Voix FR verrouillée
    use_bank = settings.get("tts_engine", "qwen3_bank") == "qwen3_bank" and voice_bank.has_ready_bank()
    used_voices: set[str] = {narr_sp}
    npc_name_to_id: dict[str, str] = {}

    for i, npc in enumerate(norm["npcs"]):
        lid = loc_key_to_id.get(npc["location_key"], first_loc_id)
        hint = f"{npc['name']} {npc['role']} {npc.get('voice_hint', '')} {npc['personality']}"
        raw_sp = npc.get("voice_speaker", "")
        if use_bank and raw_sp and raw_sp not in used_voices and any(
            v["id"] == raw_sp and v.get("locked") for v in voice_bank.list_voices()
        ):
            sp = voice_bank.resolve_voice_id(raw_sp, hint)
            entry = voice_bank.get(sp) or {}
            style = npc.get("voice_hint") or entry.get("archetype") or "Voix française verrouillée"
            fx = npc.get("voice_fx") or entry.get("default_fx", "none")
        else:
            sp, style, fx = engine.pick_voice_for_npc(camp_id, hint)
            if npc.get("voice_fx"):
                fx = npc["voice_fx"]
            if npc.get("voice_hint"):
                style = npc["voice_hint"]
        used_voices.add(sp)

        created_npc = db.upsert_npc(
            camp_id,
            {
                "name": npc["name"],
                "role": npc["role"],
                "public_role": npc["public_role"],
                "role_reveal": npc["role_reveal"],
                "public_look": npc["public_look"],
                "location_id": lid,
                "personality": npc["personality"],
                "motivations": npc["motivations"],
                "knows": npc["knows"],
                "secrets": npc["secrets"],
                "crack_condition": npc["crack_condition"],
                "relation": npc["relation"],
                "mood": npc["mood"],
                "hp_max": npc["hp_max"],
                "ac": npc["ac"],
                "attack_bonus": npc["attack_bonus"],
                "damage_dice": npc["damage_dice"],
                "inventory": npc["equipment"],
                "gold": npc["gold"],
                "met_by_party": lid == first_loc_id,
                "voice_speaker": sp,
                "voice_style": style,
                "voice_fx": fx,
                "avatar_color": AVATAR_PALETTE[i % len(AVATAR_PALETTE)],
            },
        )
        npc_name_to_id[created_npc["name"].lower()] = created_npc["id"]

    # 3. Nœuds d'histoire
    for node in norm["story_nodes"]:
        lid = loc_key_to_id.get(node.get("location_key", ""), "")
        db.upsert_story_node(
            camp_id,
            {
                "node_key": node["node_key"],
                "title": node["title"],
                "location_id": lid,
                "node_type": node["node_type"],
                "status": node["status"],
                "summary": node["summary"],
                "clues": node["clues"],
                "required_flags": node["required_flags"],
                "unlock_flags": node["unlock_flags"],
                "connected_nodes": node["connected_nodes"],
                "encounter": node["encounter"],
                "gm_notes": node["gm_notes"],
                "order_index": node["order_index"],
            },
        )

    # 4. Horloges de Menace
    for clk in norm["threat_clocks"]:
        # La malédiction du module de Prescott commence après une heure dans la tour, et le lac supporte 1d3 vœux.
        if (norm["pack_id"] == "la_fleche_aveugle_au_ciel" and clk["clock_key"] == "clk_cecite_bleu"
                and "loc_camp_ricalu" in loc_key_to_id):
            meta = db.get_campaign(camp_id)["director_meta"]
            meta["exposure_clock"] = {
                "key": clk["clock_key"], "minutes": 60, "outside_minutes": 0,
                "locations": [lid for key, lid in loc_key_to_id.items() if key != "loc_camp_ricalu"],
            }
            meta["spire_state"] = {
                "spark_active": False,
                "last_room_num": 0,
                "spark_power": 0,
                "wishes_limit": engine.rng.randint(1, 3),
                "wishes_made": 0,
            }
            db.update_campaign(camp_id, {"director_meta": meta})
            clk = {**clk, "advance_on": ["exposure"], "milestones": []}
        db.upsert_threat_clock(camp_id, clk)

    # 5. Quêtes
    for q in norm["quests"]:
        if isinstance(q, dict) and q.get("title"):
            db.upsert_quest(
                camp_id,
                {
                    "title": q["title"],
                    "description": q.get("description", ""),
                    "status": "active",
                    "objectives": q.get("objectives", []),
                    "reward": q.get("reward", ""),
                },
            )

    # 6. Personnages prétirés : proposés aux joueurs, absents de la partie tant que personne ne les prend
    meta = (db.get_campaign(camp_id) or {}).get("director_meta") or {}
    meta["ready_heroes"] = [
        {
            "name": pj["name"],
            "archetype": pj.get("archetype", "Aventurier"),
            "race": pj.get("race", "Humain"),
            "hp_max": _to_int(pj.get("hp_max"), 22),
            "ac": _to_int(pj.get("ac"), 14),
            "gold": _to_int(pj.get("gold"), 25),
            "stats": pj.get("stats") or {"FOR": 12, "DEX": 13, "CON": 12, "INT": 12, "SAG": 12, "CHA": 12},
            "proficient_skills": pj.get("proficient_skills") or [],
            "inventory": pj.get("inventory") or [],
            "backstory": pj.get("backstory", ""),
            "look": str(pj.get("look") or "")[:200],
            "gender": pj.get("gender") if pj.get("gender") in ("homme", "femme") else "",
            "avatar_color": pj.get("avatar_color") or AVATAR_PALETTE[i % len(AVATAR_PALETTE)],
        }
        for i, pj in enumerate(norm.get("pregen_players") or []) if isinstance(pj, dict) and pj.get("name")
    ]
    db.update_campaign(camp_id, {"director_meta": meta})

    # 7. Messages d'ouverture multi-voix
    db.add_message(
        camp_id,
        {
            "role": "narrator",
            "speaker_id": "narrator",
            "speaker_name": "Maître du Jeu",
            "emotion": "immersif et cinématique",
            "text": norm["intro_narration"],
            "location_id": first_loc_id,
        },
    )
    intro_npc = norm.get("intro_npc_line")
    if isinstance(intro_npc, dict) and intro_npc.get("text"):
        nname = str(intro_npc.get("npc_name") or "").strip()
        nid = npc_name_to_id.get(nname.lower(), "")
        if not nid and nname:
            for k_name, v_id in npc_name_to_id.items():
                if nname.lower() in k_name or k_name.split()[0] == nname.lower().split()[0]:
                    nid = v_id
                    break
        npc_obj = db.get_npc(nid) if nid else None
        db.add_message(
            camp_id,
            {
                "role": "npc",
                "speaker_id": npc_obj["id"] if npc_obj else "narrator",
                "speaker_name": npc_obj["name"] if npc_obj else (nname or "Maître du Jeu"),
                "emotion": str(intro_npc.get("emotion") or "expressif"),
                "text": str(intro_npc["text"]).strip(),
                "location_id": first_loc_id,
            },
        )

    engine.director.sync_graph(camp_id)
    return engine.get_snapshot(camp_id)


async def import_scenario_file(
    db: Database,
    engine: WorldEngine,
    *,
    filename: str,
    raw_bytes: bytes,
    title_override: str = "",
    genre_override: str = "",
    tone_override: str = "",
    author_override: str = "",
    license_override: str = "",
    source_url: str = "",
    use_ai: bool = True,
    save_pack: bool = True,
) -> dict[str, Any]:
    """Pipeline complet : fichier (.pdf/.md/.txt/.json) → Pack Scénario compilé → Campagne SQLite."""
    text, meta = extract_source_text(filename, raw_bytes)
    if meta.get("precompiled_pack"):
        pack = normalize_scenario_pack(
            meta["precompiled_pack"],
            author=author_override,
            license_str=license_override,
            source_url=source_url,
        )
    else:
        pack = await compile_text_to_pack(
            text,
            filename=filename,
            title_override=title_override,
            genre_override=genre_override,
            tone_override=tone_override,
            author_override=author_override,
            license_override=license_override,
            source_url=source_url,
            use_ai=use_ai,
        )

    repairs = repair_story_graph(pack["story_nodes"], pack["threat_clocks"])
    validation = validate_scenario_pack(pack)
    validation["warnings"] = [*pack.pop("compile_warnings", []), *repairs, *validation["warnings"]]
    pack_path = save_scenario_pack(pack) if save_pack else None
    snapshot = instantiate_scenario_pack(db, engine, pack)
    return {
        "pack": pack,
        "pack_path": str(pack_path) if pack_path else "",
        "meta": {k: v for k, v in meta.items() if k != "precompiled_pack"},
        "validation": validation,
        "snapshot": snapshot,
    }


def _cli() -> None:
    parser = argparse.ArgumentParser(description="Compile un scénario JDR (PDF/MD/TXT/JSON) pour Chroniques.")
    parser.add_argument("file", type=Path, help="Chemin du fichier scénario (.pdf, .md, .txt, .json)")
    parser.add_argument("--title", default="", help="Titre français personnalisé")
    parser.add_argument("--genre", default="", help="Genre du scénario")
    parser.add_argument("--author", default="", help="Auteur du module")
    parser.add_argument("--license", default="", help="Licence du module")
    parser.add_argument("--no-ai", action="store_true", help="Compilation heuristique sans appel LLM")
    parser.add_argument("--load-db", action="store_true", help="Instancier directement dans data/chroniques.db")
    args = parser.parse_args()

    raw = args.file.read_bytes()

    async def _run() -> None:
        db = Database()
        eng = WorldEngine(db)
        if args.load_db:
            res = await import_scenario_file(
                db,
                eng,
                filename=args.file.name,
                raw_bytes=raw,
                title_override=args.title,
                genre_override=args.genre,
                author_override=args.author,
                license_override=args.license,
                use_ai=not args.no_ai,
                save_pack=True,
            )
            print(f"Pack compilé : {res['pack_path']}")
            print(f"Campagne créée : {res['snapshot']['campaign']['id']} — {res['snapshot']['campaign']['title']}")
        else:
            txt, meta = extract_source_text(args.file.name, raw)
            if meta.get("precompiled_pack"):
                pack = normalize_scenario_pack(meta["precompiled_pack"])
            else:
                pack = await compile_text_to_pack(
                    txt,
                    filename=args.file.name,
                    title_override=args.title,
                    genre_override=args.genre,
                    author_override=args.author,
                    license_override=args.license,
                    use_ai=not args.no_ai,
                )
            p = save_scenario_pack(pack)
            print(f"Pack compilé : {p} ({len(pack['locations'])} lieux, {len(pack['npcs'])} PNJ, {len(pack['story_nodes'])} nœuds, {len(pack['threat_clocks'])} horloges)")

    asyncio.run(_run())


if __name__ == "__main__":
    _cli()
