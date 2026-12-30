"""Acheter : l'or part, l'objet arrive, ou rien ne bouge."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_freedom import Room  # noqa: E402

from backend import trade  # noqa: E402


class Purchase(Room):
    def setUp(self) -> None:
        super().setUp()
        self.db.update_player(self.hero["id"], {"gold": 30})
        self.seller = self.npc("Gaspar", role="Marchand", gold=5, inventory=[
            {"id": "k", "name": "Clé de fer", "kind": "misc", "quantity": 1}, {"id": "t", "name": "Torche", "kind": "misc", "quantity": 3}])

    def gold(self) -> tuple[int, int]:
        return self.db.get_player(self.hero["id"])["gold"], self.db.get_npc(self.seller["id"])["gold"]

    def shelf(self) -> list[str]:
        return [i["name"] for i in self.db.get_npc(self.seller["id"])["inventory"]]

    def answers(self, text: str) -> None:
        self.db.add_message(self.cid, {"role": "npc", "text": text, "speaker_id": self.seller["id"], "speaker_name": "Gaspar", "location_id": self.here})

    def reads(self, text: str):
        return trade.read(self.engine.get_snapshot(self.cid), text, self.db.get_npc(self.seller["id"]))

    async def bought(self, said: str) -> None:
        self.dice(20)
        result = await self.says(said)
        self.assertEqual(self.gold(), (20, 15), result["facts"])
        self.assertIn("Clé de fer", self.bag())
        self.assertNotIn("Clé de fer", self.shelf())

    async def test_gold_leaves_and_the_thing_arrives(self) -> None:
        await self.bought("Gaspar, donne-moi ta clé contre dix pièces d'or.")

    async def test_buying_without_calling_the_seller(self) -> None:
        await self.bought("J'achète la clé de Gaspar pour dix pièces d'or.")

    async def test_a_refusal_moves_nothing_then_his_price_is_enough(self) -> None:
        self.dice(1)
        result = await self.says("Gaspar, donne-moi ta clé contre dix pièces d'or.")
        self.assertEqual(self.gold(), (30, 5))
        self.assertNotIn("Clé de fer", self.bag())
        self.assertTrue(any("Il en veut 20" in f for f in result["facts"]), result["facts"])
        result = await self.says("Gaspar, d'accord, voilà vingt pièces d'or.")
        self.assertEqual((self.gold(), result["rolls"]), ((10, 25), []), result["facts"])
        self.assertIn("Clé de fer", self.bag())

    async def test_a_short_purse_buys_nothing(self) -> None:
        self.dice(20)
        result = await self.says("Gaspar, j'achète ta clé pour cinquante pièces d'or.")
        self.assertTrue(any("Achat refusé" in f for f in result["facts"]), result["facts"])
        self.assertEqual(self.gold(), (30, 5))
        self.assertNotIn("Clé de fer", self.bag())

    async def test_the_price_he_named_needs_no_dice(self) -> None:
        self.answers("Une corde ? Elle coûte trois pièces d'or.")
        result = await self.says("Gaspar, j'achète la corde.")
        self.assertEqual((self.gold(), result["rolls"]), ((27, 8), []), result["facts"])
        self.assertIn("Corde", self.bag())

    async def test_one_torch_out_of_three(self) -> None:
        self.answers("La torche, c'est deux pièces d'or, à prendre ou à laisser. Pour le prix, elle dure.")
        await self.says("Gaspar, je te prends une torche, voilà deux pièces d'or.")
        self.assertEqual(self.gold(), (28, 7))
        left = next(i for i in self.db.get_npc(self.seller["id"])["inventory"] if i["name"] == "Torche")
        self.assertEqual(left["quantity"], 2)

    async def test_a_meal_is_paid_but_not_carried(self) -> None:
        bag = self.bag()
        await self.says("Gaspar, je paie deux pièces d'or pour la soupe.")
        self.assertEqual((self.gold(), self.bag()), ((28, 7), bag))

    async def test_nobody_sells_what_another_holds(self) -> None:
        self.npc("Marthe", inventory=[{"id": "m", "name": "Médaillon bleu", "kind": "misc", "quantity": 1}])
        self.dice(20)
        await self.says("Gaspar, je t'achète le médaillon pour dix pièces d'or.")
        self.assertEqual(self.gold(), (30, 5))
        self.assertNotIn("Médaillon bleu", self.bag())

    async def test_asking_the_price_is_not_haggling(self) -> None:
        self.dice(1)
        result = await self.says("Gaspar, on a faim. Combien pour trois soupes ?")
        self.assertEqual(result["rolls"], [], result["facts"])

    async def test_selling_a_key_is_not_confessing(self) -> None:
        self.db.update_npc(self.seller["id"], {"secrets": "Il a noyé le meunier dans la rivière.", "crack_condition": "Lui montrer la corde."})
        self.db.upsert_story_node(self.cid, {"node_key": "k", "title": "K", "node_type": "clue", "status": "available", "location_id": self.here,
                                             "clues": [{"id": "c1", "text": "Une clé de fer ouvre la grange.", "item": "Clé de fer"}]})
        self.dice(20)
        result = await self.says("Gaspar, donne-moi ta clé contre dix pièces d'or.")
        self.assertIn("Clé de fer", self.bag())
        self.assertFalse(any("Secret percé" in f for f in result["facts"]), result["facts"])
        self.assertFalse(self.db.get_npc(self.seller["id"])["secret_revealed"])
        self.assertNotIn("meunier", self.prompts[-1])
        result = await self.says("Gaspar, je t'achète ta clé pour quinze pièces d'or.")
        self.assertEqual(self.gold(), (20, 15), result["facts"])

    def test_what_is_not_a_purchase(self) -> None:
        self.answers("Je vous donne dix pièces d'or de récompense chacun pour la clé.")
        for said in ("Combien pour ta clé ?", "Tu vends des cordes ?", "Dix pièces ce n'est pas assez, nous voulons vingt pièces d'or par personne.",
                     "Donne-nous une avance de dix pièces.", "J'accepte les dix pièces.", "D'accord, on y va.", "Je vole la clé.",
                     "Donne-moi dix pièces d'or.", "Je n'achète pas ta clé.", "Où est la clé ?", "Je te vends ma torche pour deux pièces d'or."):
            self.assertIsNone(self.reads(said), said)


class AfterTheVoiceTrial(Room):
    async def test_the_key_in_the_bag_opens_without_dice(self) -> None:
        self.dice(1)
        await self.says("Je crochète la grille.")
        self.assertFalse((self.meta().get("opened") or {}).get(self.here))
        self.db.update_player(self.hero["id"], {"inventory": [{"id": "k", "name": "Clé de la grille", "kind": "misc", "quantity": 1}]})
        for said in ("J'ouvre la grille.", "Je crochète la grille."):
            result = await self.says(said)
            self.assertEqual(result["rolls"], [], result["facts"])
            self.assertTrue(any(f.startswith("🔓") for f in result["facts"]), result["facts"])
        result = await self.says("J'ouvre le coffre.")
        self.assertFalse(any(f.startswith("🔓") for f in result["facts"]), result["facts"])

    async def test_who_was_talked_out_of_it_does_not_fight(self) -> None:
        chief = self.npc("Gaspar", role="Bandit", hp=40, hp_max=40)
        mate = self.npc("Ulric", role="Bandit", hp=40, hp_max=40)
        self.dice(20)
        result = await self.says("Je convaincs Ulric : laisse tomber et pars, on ne te suivra pas.")
        self.assertIn("🕊️ Ulric ne se battra pas.", result["facts"])
        foes = [{"name": n["name"], "npc_id": n["id"]} for n in (chief, mate)]
        combat, _, _ = self.engine.start_combat(self.cid, foes, reason="Lyana attaque Gaspar")
        self.assertEqual([c["name"] for c in combat["combatants"] if c["kind"] == "enemy"], ["Gaspar"])
        self.engine.enlist(self.cid, foes[1:], "Riposte")
        self.assertNotIn("Ulric", [c["name"] for c in self.db.get_campaign(self.cid)["combat"]["combatants"]])
        self.engine.enlist(self.cid, foes[1:], "Lyana attaque Ulric")
        self.assertIn("Ulric", [c["name"] for c in self.db.get_campaign(self.cid)["combat"]["combatants"]])

    def test_copied_dice_are_never_read_aloud(self) -> None:
        from backend.gm_orchestrator import _clean_spoken_chunk
        self.assertEqual(_clean_spoken_chunk("Le coup passe. Dés: Attaque (Dague) — Robert → Gaspar=21, Dégâts (Dague)=4"), "Le coup passe.")
        self.assertEqual(_clean_spoken_chunk("Il lance les dés : un six."), "Il lance les dés : un six.")


if __name__ == "__main__":
    unittest.main()
