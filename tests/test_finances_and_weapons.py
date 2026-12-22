"""The rest of the sheet. Two guards only: money follows Credit Rating until the player types over it, and a
weapon added shows on the sheet with its skill's value, half and fifth."""
import asyncio
import os
import tempfile
import unittest

from cocbot.characters import sheet_edit, sheet_values
from cocbot.characters.service import InvestigatorService
from engine.storage.connection import get_conn
from tests.helpers import fresh_db

ALICE, GUILD = 111, 900
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class RestOfSheetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        fresh_db(self.db).close()
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(ALICE, "Ada")
            svc.set_characteristics(ALICE, inv.id, FULL)
            self.inv = svc.finalize(ALICE, inv.id)

    def tearDown(self):
        self.tmp.cleanup()

    def sheet(self):
        """The sheet's fields as the editor draws them (discord.ui needs a running loop)."""
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor_views import render_panel

        async def draw():
            return render_panel(Ctx(self.db, ALICE, GUILD, "en"), self.inv.id)[0]
        loop = asyncio.new_event_loop()
        try:
            embed = loop.run_until_complete(draw())
        finally:
            loop.close()
        return {f.name: f.value for f in embed.fields}

    def set_cr(self, value):
        with get_conn(self.db) as conn:
            InvestigatorService(conn).set_skill(ALICE, self.inv.id, "Credit Rating", value)

    def test_money_follows_credit_rating_until_typed_over(self):
        self.assertEqual([sheet_values.money_for(cr) for cr in (0, 5, 30, 60, 95, 99)], [
            sheet_values.Money("$0.50", "$0.50", None), sheet_values.Money("$2", "$5", "$50"), sheet_values.Money("$10", "$60", "$1,500"),
            sheet_values.Money("$50", "$300", "$30,000"), sheet_values.Money("$250", "$1,900", "$190,000"),
            sheet_values.Money("$5,000", "$50,000", "$5,000,000+")])
        self.set_cr(30)
        self.assertEqual(self.sheet()["Money (Credit Rating 30)"],
                         "Spending level: $10\nCash: $60 (from Credit Rating)\nAssets: $1,500 (from Credit Rating)")
        with get_conn(self.db) as conn:
            sheet_edit.SheetRestService(conn).set_money(ALICE, self.inv.id, "$45", "")
        self.set_cr(60)                      # the typed cash stays; assets and spending follow the new rating
        self.assertEqual(self.sheet()["Money (Credit Rating 60)"],
                         "Spending level: $50\nCash: $45\nAssets: $30,000 (from Credit Rating)")

    def test_weapon_shows_its_skill_value_half_and_fifth(self):
        with get_conn(self.db) as conn:
            InvestigatorService(conn).set_skill(ALICE, self.inv.id, "Handgun", 55)
            sheet_edit.SheetRestService(conn).add_weapon(ALICE, self.inv.id, name=".38 revolver", skill="Handgun",
                                                 damage="1D10", weapon_range="15 yards", attacks="1(3)", ammo="6",
                                                 malfunction="100")
            sheet_edit.SheetRestService(conn).add_weapon(ALICE, self.inv.id, name="Knife", skill="Brawl", damage="1D4+DB")
        self.assertEqual(self.sheet()["Weapons (2)"],
                         "**.38 revolver** · Handgun 55 (27/11) · Damage 1D10 · Range 15 yards · Attacks 1(3) · "
                         "Ammo 6 · Malf. 100\n**Knife** · Brawl 25 (12/5) · Damage 1D4+DB")


if __name__ == "__main__":
    unittest.main()
