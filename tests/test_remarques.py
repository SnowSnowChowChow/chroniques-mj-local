"""Remarques de la partie du 28 décembre : tours refusés, marchandage, pièces à part, façons de parler."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_freedom import Room  # noqa: E402

from backend import attempts, blows, manner, rooms  # noqa: E402


class RefusedTurn(Room):
    async def test_a_blow_out_of_turn_is_neither_told_nor_paid(self) -> None:
        foe = self.npc("Gaspar", role="Docker", hp=40, hp_max=40)
        await self.says("Je frappe Gaspar.")
        combat = self.db.get_campaign(self.cid)["combat"]
        self.assertTrue(combat["active"])
        # C'est à l'autre héros, et l'adversaire joue entre les deux.
        side = {c["id"]: c for c in combat["combatants"]}
        friend = next(c for c in combat["combatants"] if c["kind"] == "player" and c["id"] != self.hero["id"])
        combat.update(combatants=[friend, side[foe["id"]], side[self.hero["id"]]], turn_index=0)
        combat.pop("moved", None)
        self.db.update_campaign(self.cid, {"combat": combat})
        before, said, told = self.db.get_npc(foe["id"]), self.db.count_messages(self.cid), len(self.prompts)
        result = await self.says("Je donne un nouveau coup à Gaspar.")
        self.assertEqual(result["messages"], [])
        self.assertIn(friend["name"], result["assistant"]["text"])
        after = self.db.get_npc(foe["id"])
        self.assertEqual((after["hp"], after["relation"]), (before["hp"], before["relation"]))
        self.assertEqual((self.db.count_messages(self.cid), len(self.prompts)), (said, told))

    def test_a_forgotten_counter_attack_is_added(self) -> None:
        facts = ["💨 Gaspar attaque Robert de la Tour Noire (jet 4 vs CA 13) mais manque son coup !"]
        self.assertEqual(blows.untold(facts, "La lame entre dans le bras de Gaspar."), "Gaspar riposte, mais son coup manque Robert.")
        self.assertEqual(blows.untold(facts, "Gaspar riposte dans le vide."), "")
        pair = ["⚔️ Robert touche Gaspar avec Épée (jet 15 vs CA 12) et inflige 5 dégâts", "💨 Gaspar attaque Lise (jet 6 vs CA 14) mais manque son coup !"]
        self.assertEqual(blows.untold(pair, "Robert attaque Gaspar et le blesse."), "Gaspar riposte, mais son coup manque Lise.")
        self.assertEqual(blows.untold(pair, "Robert blesse Gaspar, dont la lame passe à côté de Lise."), "")
        missed = ["🛡️ Robert attaque Gaspar avec Épée (jet 6 vs CA 14)"]
        self.assertEqual(blows.untold(missed, "Dehors, la pluie faiblit."), "Le coup de Robert manque Gaspar.")


class Bargain(Room):
    def setUp(self) -> None:
        super().setUp()
        self.seller = self.npc("Gaspar", role="Marchand", gold=12, knows="Il paie dix pièces d'or par tête.")

    def gold(self) -> tuple[int, int]:
        return self.db.get_player(self.hero["id"])["gold"], self.db.get_npc(self.seller["id"])["gold"]

    def test_what_counts_as_bargaining(self) -> None:
        for said in ("Dix écus par personne ce n'est pas assez. Nous voulons cinquante par personne.", "Exiger l'avance en or",
                     "Et si je vous propose un deal à 20 pièces d'or par personne ?", "C'est trop cher, baissez votre prix.",
                     "Gaspar, donne-nous une avance de dix pièces."):
            self.assertTrue(attempts.haggles(said), said)
        for said in ("Je veux une chambre pour la nuit.", "Combien de pièces d'or proposez-vous ?", "On avance vers la porte.",
                     "Je demande où est le port.", "J'accepte les dix pièces."):
            self.assertFalse(attempts.haggles(said), said)

    async def test_a_price_is_rolled_and_kept(self) -> None:
        self.dice(20)
        result = await self.says("Dix pièces ce n'est pas assez, nous voulons vingt pièces d'or par personne.")
        self.assertTrue(any(r.get("skill") == "Persuasion" for r in result["rolls"]), result["facts"])
        self.assertIn("🤝 Marché conclu avec Gaspar : 20 pièces d'or par personne.", result["facts"])
        await self.says("Je regarde la pluie.")
        self.assertIn("PRIX CONVENU : Gaspar : 20 pièces d'or par personne", self.prompts[-1])

    async def test_a_lost_roll_keeps_the_first_offer(self) -> None:
        self.dice(1)
        before = self.gold()
        result = await self.says("Nous voulons cinquante pièces d'or par personne.")
        self.assertTrue(any("ne cède pas" in f and "10 pièces" in f for f in result["facts"]), result["facts"])
        self.assertEqual(self.gold(), before)

    async def test_an_advance_really_changes_hands_once(self) -> None:
        self.dice(20)
        hero, npc = self.gold()
        await self.says("Exiger l'avance en or")
        self.assertEqual(self.gold(), (hero + 5, npc - 5))
        await self.says("Je demande encore une avance.")
        self.assertEqual(self.gold(), (hero + 5, npc - 5))


class Apart(Room):
    def setUp(self) -> None:
        super().setUp()
        self.inn = self.db.get_campaign(self.cid)["current_location_id"]
        self.guest = self.npc("Gaspar", role="Docker")
        self.other = self.npc("Marthe", role="Aubergiste")

    def where(self, npc) -> str:
        return self.db.get_npc(npc["id"])["location_id"]

    async def test_only_the_guest_comes_and_only_he_sees(self) -> None:
        await self.says("Gaspar, allons voir ta chambre.")
        room = self.db.get_campaign(self.cid)["current_location_id"]
        self.assertNotEqual(room, self.inn)
        self.assertEqual(self.db.get_location(room)["name"], "La chambre de Gaspar")
        self.assertEqual((self.where(self.guest), self.where(self.other)), (room, self.inn))
        self.assertIn("À L'ÉCART", self.prompts[-1])
        calm = self.db.get_npc(self.other["id"])["relation"]
        result = await self.says("Je menace Gaspar avec mon arme.")
        self.assertFalse(any("Marthe" in f for f in result["facts"]), result["facts"])
        self.assertEqual(self.db.get_npc(self.other["id"])["relation"], calm)
        self.db.update_campaign(self.cid, {"combat": {"active": False}})
        await self.says("On redescend dans la salle.")
        self.assertEqual(self.db.get_campaign(self.cid)["current_location_id"], self.inn)
        self.assertEqual(self.where(self.guest), self.inn)

    def test_reading(self) -> None:
        def go(text, facing=None):
            return rooms.wanted(self.engine.get_snapshot(self.cid), text, facing)

        self.assertEqual([n["name"] for n in go("On s'isole avec Marthe").guests], ["Marthe"])
        self.assertEqual(go("Je monte dans la chambre de Gaspar").guests, [])
        self.assertEqual([n["name"] for n in go("J'emmène Gaspar dans la cave").guests], ["Gaspar"])
        self.assertEqual([n["name"] for n in go("Suis-moi dans la cour", self.guest).guests], ["Gaspar"])
        for said in ("Je veux louer une chambre.", "Où est ta chambre ?", "Je ne monte pas dans la chambre.",
                     "Je lui pose une question sur sa chambre.", "À part ça, on va bien.", "Je sors mon épée."):
            self.assertIsNone(go(said, self.guest), said)

    async def test_a_search_shows_what_the_scenario_put_there(self) -> None:
        self.db.update_npc(self.other["id"], {"secrets": "Elle a trouvé dans sa chambre une lettre déchirée."})
        await self.says("Gaspar, allons voir ta chambre.")
        self.assertNotIn("lettre déchirée. »", self.prompts[-1])
        self.dice(20)
        await self.says("Je tente un jet de perception pour voir si quelque chose se cache dans la pièce.")
        self.assertIn("lettre déchirée", self.prompts[-1])
        await self.says("Je fouille encore la pièce.")
        self.assertNotIn("note du scénario", self.prompts[-1])

    async def test_leaving_the_room_stops_the_brawl(self) -> None:
        self.db.update_npc(self.guest["id"], {"hp": 60, "hp_max": 60})
        await self.says("Gaspar, allons voir ta chambre.")
        await self.says("Je frappe Gaspar.")
        self.assertTrue(self.combat()["active"])
        self.dice(20)
        await self.says("Je redescends dans la salle.")
        self.assertFalse(self.combat()["active"])
        self.assertEqual(self.db.get_campaign(self.cid)["current_location_id"], self.inn)

    async def test_scenario_clues_stay_reachable_from_the_room(self) -> None:
        nodes = {n["id"]: n["status"] for n in self.db.list_story_nodes(self.cid)}
        await self.says("On s'isole avec Gaspar.")
        self.assertEqual({n["id"]: n["status"] for n in self.db.list_story_nodes(self.cid)}, nodes)


class Speech(unittest.TestCase):
    def test_everyone_has_their_own_way(self) -> None:
        ways = {r: manner.of({"role": r}) for r in ("Servante de l'auberge", "Vieux marin", "Capitaine de la garde", "Marchand de draps",
                                                    "Jeune livreur du marché", "Apothicaire", "Aubergiste", "Vieille mendiante")}
        self.assertEqual(len(set(ways.values())), len(ways), ways)
        self.assertEqual(manner.of({"role": "Garde", "personality": "Bon vivant. Parle : en riant."}), "en riant")


if __name__ == "__main__":
    unittest.main()
