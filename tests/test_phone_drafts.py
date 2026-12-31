"""Player outcomes when selection is empty and a long story crosses a Discord card."""
from cocbot.characters import sheet_values
from cocbot.characters.sheet_edit import SheetRestService
from cocbot.export import sheet_pdf
from engine.discord import sheets
from tests import test_weapon_selection_ammunition as weapons
from tests.test_keeper_adjust import ALICE, KEEPER


class LongStory(weapons.SheetControlsBase):
    def test_every_box_and_the_last_story_line_survive_read_edit_and_export(self):
        boxes = {key: str(i) * 500 for i, key in enumerate(sheet_values.BACKSTORY_KEYS)}
        story = "x" * 1488 + "END-OF-STORY"
        service = SheetRestService(self.reader)
        service.set_backstory(ALICE, self.ada_id, boxes)
        inv = service.set_story(ALICE, self.ada_id, story)
        for who, mode, campaign in ((ALICE, "page", None), (ALICE, "edit", None), (KEEPER, "page", self.cid)):
            with self.subTest(who=who, mode=mode):
                first = sheets.draw(self.it(who), self.ada_id, mode, 1, campaign=campaign)[1]
                self.assertIn("My story", [f.name for f in first.card.fields])
                tab = self.labelled(first, "Backstory 2")
                self.assertTrue(tab and not tab.disabled)
                it = self.it(who)
                self.arun(tab.callback(it))
                second = self.said(it)[1]
                fields = [f for card in (first.card, second.card) for f in card.fields]
                self.assertTrue(all(value in [f.value for f in fields] for value in boxes.values()))
                self.assertEqual("".join(f.value for f in second.card.fields if f.name == "My story"), story)
        pdf = sheet_pdf.sheet_values(self.reader, inv)
        self.assertTrue(all(value in pdf.text.values() for value in boxes.values()))
        self.assertTrue(any(text.endswith(story) and fields == sheet_pdf.STORY_FIELDS for text, fields in pdf.flows))
