"""Argent, portes et objets : le récit ne peut pas dire autre chose que ce que le jeu sait."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_freedom import Room  # noqa: E402

from backend import props  # noqa: E402


class Told(Room):
    def setUp(self) -> None:
        super().setUp()
        self.boss = self.npc("Gaspar", role="Marchand", gold=12, knows="Il paie dix pièces d'or par tête.")
        self.other = self.npc("Marthe", role="Aubergiste")

    def ledger(self, facts=(), heard: str = "") -> props.Ledger:
        return props.Ledger(self.engine.get_snapshot(self.cid), list(facts), heard)

    def purse(self) -> tuple[int, int]:
        return self.db.get_player(self.hero["id"])["gold"], self.db.get_npc(self.boss["id"])["gold"]

    async def tell(self, text: str, story: str) -> str:
        result = await self.says(text, "[NARRATEUR] " + story)
        return " ".join(m["text"] for m in result["messages"])


class Money(Told):
    def test_a_wrong_sum_is_corrected_in_the_voice(self) -> None:
        book, boss = self.ledger(), self.boss["id"]
        self.assertEqual(book.fix("Je vous paie cinquante pièces d'or par tête.", boss), "Je vous paie dix pièces d'or par tête.")
        self.assertEqual(book.fix("J'ai cent écus sur moi.", boss), "J'ai douze écus sur moi.")
        for said in ("Je vous paie dix pièces par tête.", "La chambre coûte deux pièces.", "J'ai vu trois hommes.", "Pas une pièce de plus."):
            self.assertEqual(book.fix(said, boss), said)
        self.assertEqual(book.fix("Je vous fais la soupe pour deux pièces.", self.other["id"]), "Je vous fais la soupe pour deux pièces.")
        refused = "Vous rêvez, cinquante pièces d'or !"
        self.assertEqual(self.ledger(heard="Nous voulons cinquante pièces d'or.").fix(refused, boss), refused)

    async def test_coins_told_are_coins_paid(self) -> None:
        hero, boss = self.purse()
        await self.tell("Je tends la main.", f"Gaspar donne cinq pièces d'or à {self.hero['name']}.")
        self.assertEqual(self.purse(), (hero + 5, boss - 5))
        said = await self.tell("Je tends encore la main.", f"Gaspar donne trente pièces d'or à {self.hero['name']}.")
        self.assertIn("sept pièces", said)
        self.assertEqual(self.purse(), (hero + 12, 0))
        said = await self.tell("Je tends toujours la main.", f"La pluie tombe. Gaspar donne vingt pièces d'or à {self.hero['name']}.")
        self.assertNotIn("vingt", said)
        self.assertEqual(self.purse(), (hero + 12, 0))


    async def test_coins_offered_aloud_are_paid(self) -> None:
        hero, boss = self.purse()
        await self.says("Je tends la main.", "[PNJ: Gaspar] Prenez dix pour la route, le reste viendra après.")
        self.assertEqual(self.purse(), (hero + 10, boss - 10))
        await self.says("Combien sont-ils ?", "[PNJ: Gaspar] Voilà dix jours que je les attends.")
        self.assertEqual(self.purse(), (hero + 10, boss - 10))


class Doors(Told):
    async def test_a_shut_door_does_not_slam_again(self) -> None:
        await self.tell("Je ferme la porte.", "La porte claque dans le noir.")
        said = await self.tell("Je regarde Gaspar.", "La porte claque derrière lui, et la lampe éclaire un visage pâle. Le vent souffle.")
        self.assertNotIn("claque", said)
        self.assertIn("La lampe éclaire", said)
        self.assertIn("la porte est fermée", self.prompts[-1])
        await self.tell("J'attends.", "Marthe ouvre la porte.")
        said = await self.tell("J'attends encore.", "Gaspar ferme la porte d'un coup de pied.")
        self.assertIn("ferme la porte", said)


class Things(Told):
    def test_reading_the_story(self) -> None:
        book = self.ledger()
        for said in ("Gaspar secoue la tête, la clé toujours entre ses doigts.", "Marthe regarde la carte posée sur le comptoir."):
            book.hear(said)
        self.assertEqual([(t["noun"], t["who"] or t["where"]) for t in book.things], [("clé", "Gaspar"), ("carte", "sur le comptoir")])
        book.door = "fermée"
        self.assertEqual(book.fix("Gaspar recule, la porte se refermant derrière lui, et son pouce cherche la serrure."),
                         "Gaspar recule, et son pouce cherche la serrure.")

    async def test_objects_stay_where_they_were_put(self) -> None:
        await self.tell("J'écoute.", "Gaspar sort un registre de sa veste. Marthe pose la lampe sur le comptoir.")
        await self.tell("J'attends.", "Le vent souffle.")
        self.assertIn("registre : dans les mains de Gaspar", self.prompts[-1])
        self.assertIn("lampe : sur le comptoir", self.prompts[-1])
        self.assertTrue(self.ledger().fault("Marthe range le registre dans un tiroir.") == "")
        self.assertIn("Gaspar", self.ledger().fault("Marthe tient le registre contre elle."))
        self.assertEqual(self.ledger().fault("Gaspar tend le registre à Marthe."), "")
        self.assertEqual(self.ledger(heard="Je donne le registre à Marthe.").fault("Marthe tient le registre."), "")

    def test_nobody_takes_what_a_hero_carries(self) -> None:
        bag = [*self.db.get_player(self.hero["id"])["inventory"], {"id": "i1", "name": "Lettre déchirée", "kind": "misc", "quantity": 1}]
        self.db.update_player(self.hero["id"], {"inventory": bag})
        self.assertIn("Lettre déchirée", self.ledger().fault("Gaspar récupère la lettre et la glisse dans sa manche."))
        self.assertEqual(self.ledger(heard="Je lui rends la lettre.").fault("Gaspar récupère la lettre."), "")
        self.assertEqual(self.ledger().fault("Gaspar tente de reprendre la lettre."), "")

    def test_reading_what_was_found(self) -> None:
        self.assertEqual(props.found("Elle a trouvé dans sa chambre une lettre déchirée et l'a remise en place."), "Lettre déchirée")
        self.assertEqual(props.found("Il a caché sous le lit un petit coffre de fer."), "Petit coffre de fer")
        self.assertEqual(props.found("Il ne sait rien."), "")

    async def test_a_find_goes_into_the_bag(self) -> None:
        self.db.update_npc(self.other["id"], {"secrets": "Elle a trouvé dans sa chambre une lettre déchirée."})
        await self.says("Gaspar, allons voir ta chambre.")
        self.dice(20)
        await self.says("Je fouille la pièce.")
        self.assertIn("Lettre déchirée", [i["name"] for i in self.db.get_player(self.hero["id"])["inventory"]])


if __name__ == "__main__":
    unittest.main()
