import unittest

from backend import recall

HERE, THERE = "l1", "l2"
ANNA, PAUL = {"id": "n1", "name": "Anna"}, {"id": "n2", "name": "Paul"}


def _talk(rows):
    out = []
    for i, (loc, who, text) in enumerate(rows):
        role = {"Anna": "npc", "Paul": "npc", "MJ": "narrator"}.get(who, "player")
        sid = {"Anna": "n1", "Paul": "n2"}.get(who, who)
        out.append({"id": f"m{i}", "role": role, "speaker_id": sid, "speaker_name": who, "text": text, "location_id": loc})
    return out


FILLER = [(HERE, w, t) for k in range(12) for w, t in (("Lia", f"Je regarde la fenêtre numéro {k}."), ("Anna", f"Elle donne sur la cour {k}."))]
STORY = _talk([(HERE, "Lia", "Anna, je te promets de rapporter ton violon."), (HERE, "Anna", "Un violon rouge, avec une étoile."), *FILLER,
               (THERE, "Lia", "Je lis la plaque."), (THERE, "MJ", "La plaque dit : tournez trois fois."),
               (THERE, "Lia", "Bonjour Paul."), (THERE, "Paul", "Bonjour.")])
SNAP = {"locations": [{"id": HERE, "name": "Cour"}, {"id": THERE, "name": "Tour"}]}


class RecallTests(unittest.TestCase):
    def test_a_person_remembers_an_old_promise(self):
        self.assertIn("violon rouge", " ".join(recall.with_npc(STORY, ANNA, "Tu te souviens de ce que je t'ai promis ?")))

    def test_a_person_never_gets_a_talk_they_missed(self):
        self.assertNotIn("violon", " ".join(recall.with_npc(STORY, PAUL, "Qu'est-ce que j'ai promis à Anna ?")))

    def test_asking_someone_does_not_whisper_the_answer(self):
        self.assertNotIn("violon", recall.past(STORY, "Je demande à Paul ce que j'ai promis à Anna.", {**SNAP, "present_npcs": [PAUL]}, skip=set()))

    def test_a_hero_remembers_alone_or_when_telling(self):
        self.assertIn("trois fois", recall.past(STORY, "J'essaie de me rappeler la plaque.", {**SNAP, "present_npcs": [PAUL]}, skip=set()))
        self.assertIn("trois fois", recall.past(STORY, "Je dis à Paul ce qui est écrit sur la plaque.", {**SNAP, "present_npcs": [PAUL]}, skip=set()))

    def test_what_is_already_read_is_not_repeated(self):
        self.assertEqual("", recall.past(STORY, "J'essaie de me rappeler la plaque.", {**SNAP, "present_npcs": []}, skip={m["id"] for m in STORY}))

    def test_the_sentence_of_the_turn_is_not_a_memory(self):
        now = STORY + _talk([(HERE, "Lia", "Je danse la gigue écossaise.")])
        self.assertNotIn("gigue", recall.past(now, "Je danse la gigue écossaise.", {**SNAP, "present_npcs": []}, skip=set()))


if __name__ == "__main__":
    unittest.main()
