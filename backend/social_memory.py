"""Mémoire sociale des PNJ : témoins directs, promesses, actes hostiles et rumeurs avec source.

Règles déterministes (0 Go VRAM, < 1 ms) :
1. Un PNJ présent lors d'une promesse ou d'un acte marquant en est témoin direct (`witness_npc_ids`).
2. Un PNJ absent n'en a AUCUNE connaissance tant que personne ne lui a rapporté l'information.
3. Lorsqu'un joueur (ou un autre personnage) rapporte un fait à un PNJ absent, ce dernier l'enregistre
   dans `heard_by[npc_id] = {"source": ...}` et peut citer exactement sa source.
4. Si une promesse est rompue (ou un acte hostile commis devant témoins), les relations et le contexte
   des PNJ présents reflètent l'événement pour qu'ils réagissent selon leurs motivations propres.
"""
from __future__ import annotations

import re
from typing import Any

from .database import Database
from .story_director import affirmed_clauses, statements, wish_done

_SERVICE = r"(?:rapport|ram[èe]n|aid|prot[ée]g|pai|rembours|rend|sauv|retrouv|veng|livr|d[ée]fend|escort|libér)"
_RE_PROMISE = re.compile(
    r"\b(?:je\s+(?:(?:te|vous|lui|leur|le)\s+)?(?:promets|jure)(?!\s+(?:rien|pas|que\s+c['’]))|je\s+m['’]engage|"
    r"nous\s+(?:(?:te|vous|lui|leur)\s+)?(?:promettons|jurons|nous\s+engageons)|"
    r"parole\s+d['’]honneur|je\s+(?:(?:te|vous|lui)\s+)?donne\s+ma\s+parole|"
    r"je\s+(?:(?:te|vous|lui|leur|la|le|les)\s+|l['’]|t['’])" + _SERVICE + r"\w*rai|"
    r"je\s+(?:vais|compte)\s+(?:te|vous|lui)\s+(?:l[ea]s?\s+)?" + _SERVICE + r"\w*[er]|"
    r"march[ée]\s+conclu|affaire\s+conclue|c['’]est\s+(?:promis|jur[ée])|"
    r"compte(?:z)?\s+sur\s+(?:moi|nous)|(?:tu\s+as|vous\s+avez)\s+(?:ma|notre)\s+parole|"
    r"je\s+m['’]en\s+(?:occupe|charge))\b",
    re.IGNORECASE,
)

_RE_BREACH_EXPLICIT = re.compile(
    r"\b(?:je\s+(?:romps|trahis|renie|brise)\s+(?:ma\s+parole|mon\s+serment|ma\s+promesse)|"
    r"tant\s+pis\s+pour\s+(?:ma\s+promesse|le\s+serment)|"
    r"je\s+garde\s+l['’](?:objet|or|argent|broche)\s+pour\s+moi|"
    r"je\s+ne\s+(?:tiendrai|respecterai)\s+pas\s+(?:ma\s+promesse|mon\s+serment))\b",
    re.IGNORECASE,
)

_RE_HOSTILE_ACT = re.compile(
    r"\bj(?:e\s+(?:(?:l[ea]s?|lui|leur|te|vous)\s+|[lt]['’])?|['’])"
    r"(?:attaque|agresse|frappe(?!\s+(?:à|au|aux)\b)|poignarde|égorge|étrangle|assomme|gifle|blesse|tue|menace|dérobe|"
    r"vole(?!\s+(?:au|à|vers|en)\b)|tire(?:\s+dessus|\s+sur|\s+une))\b|"
    r"\bje\s+vais\s+(?:l[ea]s?|te|vous|lui)\s+(?:tuer|égorger|poignarder|frapper)\b|"
    r"couteau\s+sous\s+(?:la|ta|votre)\s+gorge|prends?\s+en\s+otage",
    re.IGNORECASE,
)
# « je menace » est ici l'acte lui-même : seules la négation et l'hypothèse le retirent.
_RE_NOT_DONE = re.compile(r"\b(?:ne|pas|jamais|si|s['’]ils?|avant\s+d[e'’]|sans)\b|\bn['’]", re.IGNORECASE)

_STOPWORDS = {
    "dans", "avec", "pour", "sans", "plus", "mais", "comme", "cette", "votre", "vous",
    "nous", "elle", "sont", "fait", "faire", "dire", "rien", "tout", "tous", "très",
    "bien", "aussi", "alors", "avant", "après", "promets", "promis", "jure", "juré",
    "parole", "serment", "promesse",
}


_RE_COMMITS = re.compile(
    r"\b(?:\w{2,}r(?:ai|as|a|ons|ez|ont)|honneur|vais|allons|promet\w*|promis\w*|jur\w+|engage\w*|comptez?|parole|conclue?|accord|accepte\w*)\b",
    re.IGNORECASE)


def _keywords(text: str) -> set[str]:
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]{4,}", (text or "").lower())
    return {w for w in words if w not in _STOPWORDS}


def _said(summary: str) -> str:
    """Les paroles rapportées, sans la formule qui les entoure ni le nom de celui qui parle."""
    found = re.search(r"«\s*(.+?)\s*»", summary, re.S)
    return found[1] if found else summary


def _target(present: list[dict[str, Any]], text: str, interlocutor: dict[str, Any] | None = None) -> str:
    if interlocutor:
        return interlocutor["id"]
    low = text.lower()
    for npc in present:
        first = npc["name"].split()[0].lower()
        if npc["name"].lower() in low or (len(first) >= 3 and re.search(rf"\b{re.escape(first)}\b", low)):
            return npc["id"]
    pointing = re.search(r"\b(?:je\s+(?:l[ea]|lui|te|vous)|je\s+(?:vais\s+)?[lt]['’]|compte|parole|marché)\b|\bje\s+[lt]['’]", low)
    return present[0]["id"] if len(present) == 1 and pointing else ""


def _same_promise(facts: list[dict[str, Any]], actor: str, target_id: str, text: str) -> bool:
    words = _keywords(text)
    for sf in facts:
        if sf["kind"] != "promise" or sf["status"] != "active" or sf["actor_name"] != actor:
            continue
        known = _keywords(_said(sf["summary"]))
        same_words = _said(sf["summary"]).casefold() == text[:240].strip().casefold()
        close = words and known and len(words & known) / len(words | known) >= 0.7
        if same_words or (close and sf["target_npc_id"] == target_id):
            return True
    return False


def checked_proposals(proposals: Any, snapshot: dict[str, Any], player_text: str) -> dict[str, str]:
    """Événements sociaux repérés par le modèle, gardés seulement si le joueur a prononcé ces mots devant ce PNJ.

    Le modèle comprend les tournures que les règles ignorent ; il ne peut en revanche rien inventer.
    """
    def norm(text: Any) -> str:
        return re.sub(r"\W+", " ", str(text or "").casefold()).strip()

    kept: dict[str, str] = {}
    spoken = " ".join(norm(s) for s in statements(player_text))
    for item in proposals if isinstance(proposals, list) else []:
        if not isinstance(item, dict) or item.get("type") not in ("promesse", "rupture", "hostile"):
            continue
        quote, name = norm(item.get("mots")), norm(item.get("pnj"))
        npc = next((n for n in snapshot.get("present_npcs") or [] if norm(n["name"]) == name), None)
        # « Nous dormons ici » n'engage à rien : une promesse parle de l'avenir ou donne sa parole.
        if item["type"] == "promesse" and not _RE_COMMITS.search(str(item.get("mots"))):
            continue
        if npc and len(quote.split()) >= 3 and quote in spoken and not (
            item["type"] == "hostile" and _RE_NOT_DONE.search(str(item.get("mots")))
        ):
            kept.setdefault(item["type"], npc["id"])
    return kept


def record_turn_social_events(
    db: Database,
    snapshot: dict[str, Any],
    actor_name: str,
    player_text: str,
    narration_text: str = "",
    *,
    action_type: str = "narrative",
    interlocutor: dict[str, Any] | None = None,
    proposals: Any = None,
    weighed: bool = False,
) -> list[str]:
    """Enregistre promesses, actes devant témoins, ruptures et transmissions de rumeurs.

    `weighed` : l'acte a déjà été pesé par `consequences`, il ne doit pas compter deux fois.
    """
    camp = snapshot["campaign"]
    campaign_id = camp["id"]
    loc_id = camp.get("current_location_id", "")
    present_npcs = list(snapshot.get("present_npcs") or [])
    present_ids = [n["id"] for n in present_npcs]
    facts_log: list[str] = []

    txt = (player_text or "").strip()
    if not txt:
        return facts_log

    existing_facts = db.list_social_facts(campaign_id)
    txt_kw = _keywords(txt)
    proposed = checked_proposals(proposals, snapshot, txt)

    # 1. Transmission de rumeurs / promesses à un PNJ qui n'en était PAS témoin
    #    (Si le joueur évoque devant des PNJ présents un fait connu d'une autre scène)
    targets_listening = [interlocutor] if interlocutor else present_npcs
    if txt_kw and targets_listening:
        for sf in existing_facts:
            sf_kw = _keywords(_said(sf["summary"]))
            if not sf_kw:
                continue
            overlap = txt_kw & sf_kw
            has_distinctive = any(len(w) >= 5 or any(ch.isdigit() for ch in w) for w in overlap)
            if has_distinctive and (len(overlap) >= 2 or (len(sf_kw) == 1 and overlap)):
                for listener in targets_listening:
                    if not listener:
                        continue
                    lid = listener["id"]
                    if lid != sf["target_npc_id"] and lid not in sf["witness_npc_ids"] and lid not in sf["heard_by"]:
                        db.transmit_social_fact(sf["id"], lid, source_name=actor_name)
                        facts_log.append(
                            f"🗣️ Rumeur transmise à {listener['name']} (source : {actor_name})."
                        )

    # 2. Enregistrement d'une nouvelle promesse / serment devant les témoins présents UNIQUEMENT
    promised = any(_RE_PROMISE.search(s) for s in statements(txt)) or "promesse" in proposed
    if promised and present_ids:
        target_id = _target(present_npcs, txt, interlocutor) or proposed.get("promesse", "")
        if not target_id and len(present_ids) == 1:
            target_id = present_ids[0]
        if not _same_promise(existing_facts, actor_name, target_id, txt):
            db.add_social_fact(
                campaign_id,
                {
                    "kind": "promise",
                    "actor_name": actor_name,
                    "target_npc_id": target_id,
                    "summary": f"{actor_name} a déclaré : « {txt[:240]} »",
                    "status": "active",
                    "location_id": loc_id,
                    "witness_npc_ids": present_ids,
                },
            )
            facts_log.append(f"🤝 Engagement retenu par {len(present_ids)} témoin(s) présent(s).")

    # 3. Détection de rupture de promesse (explicite ou contradiction directe comme faire un vœu après avoir juré de détruire l'autel)
    explicit_breach = any(_RE_BREACH_EXPLICIT.search(s) for s in statements(txt))
    wish_instead_of_destroy = wish_done(txt, narration_text)
    for sf in existing_facts:
        if sf["kind"] != "promise" or sf["status"] != "active" or sf["actor_name"] != actor_name:
            continue
        sf_low = sf["summary"].lower()
        is_altar_oath = "autel" in sf_low and any(w in sf_low for w in ("détrui", "detrui", "brise", "bris"))
        broken_here = False
        said_kw = _keywords(_said(sf["summary"]))
        if explicit_breach and (txt_kw & said_kw or not said_kw):
            broken_here = True
        elif proposed.get("rupture") and proposed["rupture"] == sf["target_npc_id"] and txt_kw & said_kw:
            broken_here = True
        elif wish_instead_of_destroy and is_altar_oath:
            broken_here = True
        if broken_here:
            db.update_social_fact_status(sf["id"], "broken")
            # Les témoins présents constatent la rupture ; les absents ne le savent pas encore
            if present_ids:
                db.add_social_fact(
                    campaign_id,
                    {
                        "kind": "act",
                        "actor_name": actor_name,
                        "target_npc_id": sf["target_npc_id"],
                        "summary": f"{actor_name} a rompu son engagement ({sf['summary'][:120]}).",
                        "status": "broken",
                        "location_id": loc_id,
                        "witness_npc_ids": present_ids,
                    },
                )
            # Si le destinataire est présent, baisse immédiate de relation
            if sf["target_npc_id"] in present_ids:
                t_npc = db.get_npc(sf["target_npc_id"])
                if t_npc and t_npc["is_alive"]:
                    new_rel = max(-100, int(t_npc["relation"]) - 20)
                    db.update_npc(t_npc["id"], {"relation": new_rel, "mood": "Trahi et furieux"})
            facts_log.append(f"💔 Engagement rompu par {actor_name}.")

    # 4. Acte hostile / vol / menace devant témoins présents (jamais propagé aux absents)
    acted = any(_RE_HOSTILE_ACT.search(c) for c in affirmed_clauses(txt, _RE_NOT_DONE)) or "hostile" in proposed
    fighting = action_type == "combat_attack" or bool((snapshot.get("combat") or {}).get("active"))
    if not weighed and (action_type == "combat_attack" or acted) and present_ids:
        target_id = _target(present_npcs, txt, interlocutor) or proposed.get("hostile", "")
        # Se battre contre des monstres devant des villageois n'est pas une agression, et une même
        # bagarre ne compte qu'une fois : sinon chaque coup porté ferait chuter toutes les relations.
        last = existing_facts[-1] if existing_facts else {}
        repeated = (last.get("kind") == "act" and last.get("actor_name") == actor_name
                    and last.get("target_npc_id") == target_id and "acte hostile" in last.get("summary", ""))
        if (fighting and not target_id) or repeated:
            return facts_log
        db.add_social_fact(
            campaign_id,
            {
                "kind": "act",
                "actor_name": actor_name,
                "target_npc_id": target_id,
                "summary": f"{actor_name} a commis un acte hostile : « {txt[:200]} »",
                "status": "active",
                "location_id": loc_id,
                "witness_npc_ids": present_ids,
            },
        )
        for n in present_npcs:
            if not target_id:
                break
            if n["id"] == target_id:
                new_rel = max(-100, int(n["relation"]) - 15)
                db.update_npc(n["id"], {"relation": new_rel})
            elif int(n["relation"]) > -50:
                new_rel = max(-100, int(n["relation"]) - 6)
                db.update_npc(n["id"], {"relation": new_rel})

    return facts_log


def format_npc_social_knowledge(db: Database, campaign_id: str, npc: dict[str, Any]) -> dict[str, list[str]]:
    """Retourne UNIQUEMENT ce que ce PNJ a vu de ses yeux ou entendu avec sa source."""
    npc_id = npc["id"]
    known = db.list_social_facts(campaign_id, npc_id=npc_id)
    direct: list[str] = []
    rumors: list[str] = []
    broken: list[str] = []

    for sf in known[-10:]:
        is_direct = (sf["target_npc_id"] == npc_id) or (npc_id in sf["witness_npc_ids"])
        if sf["status"] == "broken":
            if is_direct:
                broken.append(f"Témoin direct — PROMESSE ROMPUE : {sf['summary']}")
            elif npc_id in sf["heard_by"]:
                src = sf["heard_by"][npc_id].get("source", "un inconnu")
                broken.append(f"Rapporté par {src} — PROMESSE ROMPUE : {sf['summary']}")
        elif is_direct:
            direct.append(sf["summary"])
        elif npc_id in sf["heard_by"]:
            src = sf["heard_by"][npc_id].get("source", "un inconnu")
            rumors.append(f"Selon {src} : {sf['summary']}")

    return {"direct": direct, "rumors": rumors, "broken": broken}
