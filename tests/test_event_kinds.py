"""History through migration 195. Rendered bodies captured from release 45d1c8b."""
import ast
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from cocbot import event_kinds as ek
from cocbot.campaigns.records import Event
from cocbot.event_kinds import PULP_HEAL, PULP_LUCK
from cocbot.campaigns.service import CampaignService
from engine.storage.connection import connect
from engine.storage.migrate import discover, migrate
from cocbot.ui.keeper_text import event_line
from tests.helpers import fresh_db

# 194 kind, 195 kind, field, old, new, English and Chinese History.
CASES = (
    ("b3_sheet_skill", "sheet_skill", "brawl", "40", "50",
     "sheet edit: Brawl 40 → 50",
     "角色卡修改：Brawl 40 → 50"),
    ("b3_sheet_char", "sheet_characteristic", "CON", "45", "50",
     "sheet edit: CON 45 → 50",
     "角色卡修改：CON 45 → 50"),
    ("b3_develop", "development_skill", "brawl", "50", "52",
     "development: Brawl 50 → 52",
     "成长：Brawl 50 → 52"),
    ("sw_k_keeper_skill", "keeper_skill", "brawl", "40", "50",
     "Keeper change: Brawl 40 → 50",
     "守秘人修改：Brawl 40 → 50"),
    ("sw_k_keeper_char", "keeper_characteristic", "CON", "45", "50",
     "Keeper change: CON 45 → 50",
     "守秘人修改：CON 45 → 50"),
    ("b14m_carried", "marks_carried", "condition", None, "Dying",
     "marks taken out with the investigator: Dying",
     "随调查员带走的标记：Dying"),
    ("fx13k_closed", "membership_closed_by_end", "status", "invited", "123",
     "closed a pending request or invitation (the campaign ended)",
     "关闭了一个待处理的申请或邀请（团已结束）"),
    ("fx13k_san", "san_outside_day", "san", "45", "40",
     "SAN 45 → 40 (outside any game day)",
     "理智 45 → 40（不计入任何游戏日）"),
    ("fx18z_talent", "keeper_talent", "talent", None, "Brave",
     "talent added: Brave",
     "添加天赋：Brave"),
    ("fx18z_story", "sheet_story", "people", "Sam", "Lee",
     "Backstory · Significant people · Sam → Lee",
     "背景故事 · 重要之人 · Sam → Lee"),
    ("fx18z_key", "sheet_key_connection", "key_connection", "description", "people",
     "Key connection · Personal description → Significant people",
     "关键羁绊 · 个人描述 → 重要之人"),
    ("fx18w_understanding", "understanding_used", "talent", "insane_understanding", None,
     "Insane understanding used and removed after the Keeper’s answer.",
     "守秘人已回答，疯狂理解已消耗并移除。"),
    ("fx18v_pow", "luck_pow_gain", "pow", "45", "47",
     "Luck #23 · POW 45 → 47",
     "幸运 #23 · 意志 45 → 47"),
    ("fx18q_treated", "psychoanalysis_luck", None, None, "23",
     "Applied the benefit of Psychoanalysis #23 after Luck.",
     "已结算花费幸运后精神分析 #23 的疗效。"),
    ("fx17c2_died", "first_aid_died", "first_aid", None, "Ada",
     "💀 The Keeper ruled that **Ada** died after the failed pushed treatment.",
     "💀 守秘人裁定 **Ada** 在孤注一掷治疗失败后死亡。"),
    ("fx17c2_spared", "first_aid_spared", "first_aid", None, "Ada",
     "The Keeper chose a different consequence for **Ada**. The bot left the patient unchanged.",
     "守秘人为 **Ada** 另作裁定。机器人未改变患者状态。"),
    ("sw_k_rename", "campaign_renamed", "name", "A", "B",
     "renamed the campaign A → B",
     "将团重命名：A → B"),
    ("sw_k_end", "campaign_ended", "status", "active", "archived",
     "ended the campaign (archived)",
     "结束了该团（已归档）"),
    ("sw_k_self_help", "self_help_succeeded", "san", "24", None,
     "self-help Sanity roll 24: success",
     "自我疗愈理智检定 24：成功"),
    ("sw_k_self_help_fail", "self_help_failed", "san", "75", None,
     "self-help Sanity roll 75: failure",
     "自我疗愈理智检定 75：失败"),
    ("sw_k_self_help_skip", "self_help_skipped", None, None, None,
     "skipped self-help",
     "跳过了自我疗愈"),
    ("sw_p_low_hp", "low_hp_changed", "hp_max", "24", "12",
     "Low-pulp hit points: maximum HP 24 → 12",
     "低 Pulp 等级的生命值：最大生命值 24 → 12"),
)
MIGRATION = "195_event_kinds.py"


def test_every_history_kind_has_english_and_chinese_text():
    # Some kinds share a template or use the kind itself as the key. Exercise History's lookup.
    kinds = {value for name, value in vars(ek).items()
             if name.isupper() and isinstance(value, str) and name != "PULP_PREFIX"}
    samples = {kind: (field, old, new) for _, kind, field, old, new, *_ in CASES}
    events = []
    for kind in sorted(kinds):
        field, old, new = samples.get(kind, ("san", "45", "44"))
        event = Event(1, 1, 1, "7", kind, field, old, new, None, 23, None, None, "")
        events.append(event)
        if kind == ek.SANITY_INT_AFTER:
            events.append(replace(event, int_attempt="pushed"))
        elif kind == ek.PULP_AUGMENT_SAN:
            events.append(replace(event, old_value=None, new_value="insane"))
    missing = []
    for event in events:
        for lang in ("en", "zh"):
            body = event_line(event, lang, time_style=None).split(" · ", 2)[2]
            if body.strip() in ("", event.kind):
                missing.append((event.kind, lang))
    assert not missing, f"Missing History text among {len(kinds)} kinds: {missing}"


# File under cocbot, enclosing function, call, kind expression. One entry per call.
LUCK_EXEMPTIONS = {
    ("pulp/service.py", "PulpService._run", "self._apply", "kind"),  # Forwards checked action
    ("pulp/service.py", "PulpService._apply", "self.campaigns.pulp_change_in_tx", "kind"),  # Logs checked action
}


class LuckCalls(ast.NodeVisitor):
    """Check every call by method name, including unrelated receivers."""
    def __init__(self, path):
        self.path = path
        self.scope = []
        self.exemptions = LUCK_EXEMPTIONS.copy()
        self.actions = set()

    def visit_FunctionDef(self, node):
        self.scope.append(getattr(node, "name", "<lambda>"))
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_ClassDef = visit_Lambda = visit_FunctionDef

    def visit_Call(self, call):
        self.generic_visit(call)
        func, args = call.func, call.args
        # A partial can supply the kind before the eventual call.
        if args and (isinstance(func, ast.Name) and func.id == "partial"
                     or isinstance(func, ast.Attribute) and func.attr == "partial"):
            func, args = args[0], args[1:]
        if isinstance(func, ast.Attribute):
            method = func.attr
        elif isinstance(func, ast.Name) and func.id == "pulp_change_in_tx":
            method = func.id
        else:
            return
        if method not in ("_apply", "_run", "pulp_change_in_tx"):
            return
        pos = 2 if method == "_apply" else 3
        kinds = args[pos:pos + 1] + [kw.value for kw in call.keywords if kw.arg == "kind"]
        arg = kinds[0] if len(kinds) == 1 else None
        site = (self.path, ".".join(self.scope), ast.unparse(call.func))
        key = (*site, ast.unparse(arg) if arg else None)
        if key in self.exemptions:
            self.exemptions.remove(key)
            return
        problem = "expected literal kind"
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            action = arg.value
            # Healing changes HP only and writes its own History event.
            healing = site == ("pulp/service.py", "PulpService.heal", "self._run") and action == "heal"
            history = PULP_HEAL if healing else PULP_LUCK.get(action)
            if history == "pulp_" + action:
                self.actions.add(action)
                return
            problem = action
        raise AssertionError(
            f"{self.path}:{call.lineno} {method}: {problem}. "
            "Rename the method if it has nothing to do with Luck, or add the call to "
            "LUCK_EXEMPTIONS in tests/test_event_kinds.py."
        )


def test_luck_actions_have_history_kinds():
    root = Path(__file__).resolve().parents[1]
    seen = set()
    for path in sorted(p for folder in ("cocbot", "engine") for p in (root / folder).rglob("*.py")):
        source = path.read_bytes()
        if not any(name in source for name in (b"_apply", b"_run", b"pulp_change_in_tx")):
            continue
        calls = LuckCalls(path.relative_to(root).as_posix().removeprefix("cocbot/"))
        calls.visit(ast.parse(source, filename=str(path)))
        seen |= calls.actions
    # Every file is scanned, so a call site added anywhere is checked; the known ones must be found.
    assert {"scratch", "recover_luck", "talent_spend", "hh_back"} <= seen, seen


@contextmanager
def upgrade_writes(conn, *kinds):
    """Let the real writers create their receipts, substituting only the pre-195 History names."""
    previous = {new: old for old, new, *_ in CASES if new in kinds}
    log = CampaignService._log
    written = []

    def old_log(service, campaign_id, actor_id, kind, *args, **kwargs):
        event = log(service, campaign_id, actor_id, previous.get(kind, kind), *args, **kwargs)
        if kind in previous:
            written.append(event)
        return event

    # 195 changes no schema. A fresh_db fixture can use the same tables.
    with conn:
        conn.execute("DELETE FROM schema_migrations WHERE version=195")
    with patch.object(CampaignService, "_log", old_log):
        yield
    lookup = "SELECT kind FROM campaign_events WHERE event_id=?"
    assert [conn.execute(lookup, (event,)).fetchone()[0] for event in written] == [previous[k] for k in kinds]
    applied = migrate(conn)
    assert applied == [MIGRATION]


def upgrade_event(conn, campaign, investigator, kind, **values):
    with upgrade_writes(conn, kind), conn:
        return CampaignService(conn)._log(campaign, 7, kind, investigator, **values)


def tables(conn):
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {name: [dict(r) for r in conn.execute(f'SELECT * FROM "{name}" NOT INDEXED')] for name in names}


def guards(conn):
    return dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='campaign_events'"))


class HistoryUpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with closing(connect(":memory:")) as db:
            with patch("engine.storage.migrate.discover", return_value=[m for m in discover() if m.version <= 194]):
                migrate(db)
            db.execute("INSERT INTO campaigns(name,created_by) VALUES ('Masks','7')")
            db.commit()
            cls.previous = db.serialize()

    def setUp(self):
        # A future migration must not run between 195 and the row comparison.
        self.enterContext(patch("engine.storage.migrate.discover", return_value=[m for m in discover() if m.version <= 195]))

    def previous_db(self):
        db = self.enterContext(closing(connect(":memory:")))
        db.deserialize(self.previous)
        return db

    def check_guards(self, db):
        for sql in ("UPDATE campaign_events SET kind='other'", "DELETE FROM campaign_events"):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"), db:
                db.execute(sql)

    def test_history_and_only_its_kind_column(self):
        db = self.previous_db()
        for old, _, field, a, b, *_ in CASES:
            db.execute("INSERT INTO campaign_events(campaign_id,actor_user_id,kind,field,old_value,new_value,"
                       "ref_id,created_at) VALUES (1,'7',?,?,?,?,23,'2026-01-15T12:00:00Z')", (old, field, a, b))
        db.execute("""INSERT INTO keeper_talent_changes VALUES (9,'brave','pulp','award',NULL,'{"SAN":[60,50]}')""")
        svc = CampaignService(db)
        ev = svc._log(1, 7, "fx13k_san", field="san", old=45, new=40, reason="fx18z_story")
        back = svc._log(1, 7, "revert", field="san", old=40, new=45, reverts=ev)
        db.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id=?", (back, ev))
        svc._log(1, 7, "sheet_skill", new="fx17c2_died")
        svc._log(1, 7, "game_day", new=1)
        svc._log(1, 7, "concealed_roll", new='[{"msg":"ks_history","text":"fx18z_key"}]')
        db.execute("""INSERT INTO bug_reports(reporter_id,text,version,ruleset,language,context_json)
                      VALUES ('7','fx18z_key','194','pulp','en','{"kind":"fx18z_story"}')""")
        db.execute("INSERT INTO bug_report_shares VALUES (1,'fx18z_story')")
        db.commit()
        expected, original = tables(db), guards(db)
        renamed = {old: new for old, new, *_ in CASES}
        for row in expected["campaign_events"]:
            row["kind"] = renamed.get(row["kind"], row["kind"])

        self.assertEqual(migrate(db), [MIGRATION])
        actual = tables(db)
        ledger = actual["schema_migrations"].pop()
        self.assertEqual((ledger["version"], ledger["name"]), (195, MIGRATION))
        self.assertTrue(ledger["applied_at"])
        self.assertEqual(actual, expected)
        self.assertEqual(guards(db), original)
        self.check_guards(db)
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        score = db.execute("SELECT kind,old_value,new_value FROM campaign_score_history WHERE event_id=9 AND field='san'")
        self.assertEqual(tuple(score.fetchone()), ("keeper_talent", "60", "50"))
        for i, (*_, en, zh) in enumerate(CASES, 1):
            for lang, body in (("en", en), ("zh", zh)):
                self.assertEqual(event_line(svc._event(1, i), lang), f"#{i} · <t:1768478400:f> · <@7> · {body}")
        self.assertEqual(migrate(db), [])

    def test_failure_after_first_update_rolls_back_guard_and_rows(self):
        self.check_failed_upgrade("""BEFORE UPDATE ON campaign_events
            WHEN OLD.kind='b3_sheet_char' AND EXISTS
              (SELECT 1 FROM campaign_events WHERE kind='sheet_skill')""")

    def test_failure_in_ledger_insert_rolls_back_finished_upgrade(self):
        self.check_failed_upgrade("BEFORE INSERT ON schema_migrations WHEN NEW.version=195")

    def check_failed_upgrade(self, interrupt):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "upgrade.sqlite"
        with closing(connect(path)) as db:
            self.previous_db().backup(db)
            svc = CampaignService(db)
            svc._log(1, 7, "b3_sheet_skill")
            svc._log(1, 7, "b3_sheet_char")
            db.execute(f"""CREATE TRIGGER interrupt {interrupt}
                          BEGIN SELECT RAISE(ABORT, 'partial upgrade'); END""")
            db.commit()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "partial upgrade"):
                migrate(db)
        with closing(connect(path)) as db:
            def kinds():
                return [r[0] for r in db.execute("SELECT kind FROM campaign_events ORDER BY event_id")]

            self.assertEqual(kinds(), ["b3_sheet_skill", "b3_sheet_char"])
            self.assertFalse(db.execute("SELECT 1 FROM schema_migrations WHERE version=195").fetchone())
            self.check_guards(db)
            db.execute("DROP TRIGGER interrupt")
            self.assertEqual(migrate(db), [MIGRATION])
            self.assertEqual(db.execute("SELECT name FROM schema_migrations WHERE version=195").fetchone()[0], MIGRATION)
            self.assertEqual(kinds(), ["sheet_skill", "sheet_characteristic"])
            self.check_guards(db)

    def test_empty_and_already_new_leave_guard_installed(self):
        with closing(fresh_db()) as fresh:
            self.assertIn((195, MIGRATION), map(tuple, fresh.execute("SELECT version,name FROM schema_migrations")))
        for populated in (False, True):
            db = self.previous_db()
            if populated:
                CampaignService(db)._log(1, 7, "sheet_skill")
            db.set_authorizer(lambda op, *_: sqlite3.SQLITE_DENY if op == sqlite3.SQLITE_DROP_TRIGGER else sqlite3.SQLITE_OK)
            before = tables(db)["campaign_events"]
            self.assertEqual(migrate(db), [MIGRATION])
            self.assertEqual(tables(db)["campaign_events"], before)

    def test_unknown_guard_refused_even_on_empty_history(self):
        db = self.previous_db()
        db.execute("DROP TRIGGER trg_campaign_events_no_edit")
        db.execute("CREATE TRIGGER trg_campaign_events_no_edit BEFORE UPDATE ON campaign_events BEGIN SELECT 1; END")
        before = guards(db)
        with self.assertRaisesRegex(RuntimeError, "trg_campaign_events_no_edit"):
            migrate(db)
        self.assertEqual(guards(db), before)
        self.assertFalse(db.execute("SELECT 1 FROM schema_migrations WHERE version=195").fetchone())
