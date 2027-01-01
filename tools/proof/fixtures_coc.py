"""Recorded changes to the invented CoC fixtures between interactions."""
import importlib


class Setup:
    """Intercept the three direct fixture writes in the reference scripts."""
    def __init__(self, game, db):
        self.game, self.db = game, db

    def __getattr__(self, key):
        return getattr(self.db, key)

    def execute(self, sql, args=()):
        if sql.startswith(("UPDATE investigators SET hp_current=?", "UPDATE coc_sheets SET hp_current=?")):
            self.game.setup.append(["hp", args[0]])
        elif sql.startswith("INSERT INTO investigator_talents(") and "'psychic_power'" in sql:
            self.game.setup.append(["power", sql.split("'")[-2]])
        elif sql.startswith("INSERT INTO investigator_weapons "):
            if "Empty" not in args:  # empty_gun records its own owner and capacity
                self.game.setup.append(["weapon", "Heavy pistol", "Handgun", "3D10"])
        return self.db.execute(sql, args)


def prepare(g, instructions):
    if instructions and instructions[0][0] == "housekeeping":
        from cases._housekeeping import prepare
        return prepare(g, instructions[0][1])
    r = g.r
    # A named fixture is already on the tape. Its internal writes must
    # not also become legacy HP and weapon instructions for the main cast.
    db = g.db.db if isinstance(g.db, Setup) else g.db
    for op, *args in instructions:
        if op == "hp":
            r.fixture_hp(g.db, args[0], g.iid[r.P])
            g.db.commit()
        elif op == "power":
            g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                         "VALUES (?, 'psychic_power','pulp','award',?)", (g.iid[r.P], args[0]))
            g.db.commit()
        elif op == "other_keeper":
            # Only the primary Keeper may save. Hand the table to the assistant
            # for one edit, then restore both roles before the original press.
            svc = r.CampaignService(db)
            old, new = (r.K, r.A) if args[0] else (r.A, r.K)
            svc._set_member(g.cid, old, "assistant", "active")
            svc._set_member(g.cid, new, "keeper", "active")
            db.commit()
        elif op == "campaign_draft":
            service = r.InvestigatorService(g.db)
            hero = service.create(g.uid(r.P), args[0], ruleset="pulp", creation_campaign_id=g.cid)
            service.set_characteristics(g.uid(r.P), hero.id, dict(r.play.FULL, CON=55, SIZ=65))
        elif op == "creation_talent":
            g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source) "
                         "VALUES (?, ?, 'pulp', 'creation')", (g.iid[r.P], args[0]))
            g.db.commit()
        elif op == "empty_gun":
            r.SheetRestService(g.db).add_weapon(g.uid(r.P), g.iid[r.P], name="Empty", skill="Handgun",
                                                damage="1D10", ammo="0", ammo_capacity=args[0])
        elif op == "weapon":
            r.SheetRestService(g.db).add_weapon(g.uid(r.E), g.iid[r.E], name=args[0], skill=args[1], damage=args[2])
        elif op in ("talent", "skill"):
            getattr(r.Game, op)(g, *args)
        elif op == "recipient_language":
            from engine.text.preferences import set_language
            set_language(db, *args)
            db.commit()
        elif op == "reserves":
            inv = r.InvestigatorService(db)
            for seat in ("hero", "peer", "third"):
                uid = g.uid(seat)
                inv.create(uid, "Spare " + g.name[seat], ruleset="coc7e" if g.standard else "pulp")
        elif op == "unfinished_talent":
            from cocbot.pulp.service import PulpService
            actor = g.uid(r.P)
            inv = r.InvestigatorService(db).find(actor, r.HERO)
            PulpService(db).set_creation_talents(actor, inv.id, ["keen_vision", args[0]])
        elif op == "second_patient":
            r.fixture_hp(db, 8, g.iid["third"])
            db.commit()
        elif op == "crowded_cast":
            # Same ready, invited characters as the 7e fixture, enough for page two.
            inv, svc = r.InvestigatorService(db), r.CampaignService(db)
            names = args[0] if args else [f"Guest {n}" for n in range(24)]
            for n, name in enumerate(names):
                user = 919191910000000000 + n
                iid = inv.create(user, name, ruleset="coc7e").id
                inv.set_characteristics(user, iid, r.play.FULL)
                inv.finalize(user, iid)
                svc.invite(r.K, g.cid, user)
                svc.join(user, g.cid, iid)
        elif op == "long_roll_numbers":
            # Bilingual recovery instructions wrap at 80 characters. Exercise
            # the wrapped layout with distinct long IDs in both replay modes.
            if not g.db.execute("UPDATE sqlite_sequence SET seq=seq+10000 WHERE name='tests'").rowcount:
                g.db.execute("INSERT INTO sqlite_sequence VALUES('tests',10000)")
            g.db.commit()
        elif op == "drop_unused":
            importlib.import_module("cocbot.specializations").drop_unused(g.db)
            g.db.commit()
        elif op == "modern_game":
            r.CampaignService(g.db).set_rules(r.K, g.cid, modern_game=args[0])
        elif op == "failure_ticks":
            r.CampaignService(g.db).set_rules(r.K, g.cid, improvement_on="failure")
        elif op == "old_roll_question":
            version, number = g.db.execute("SELECT state_version,roll_id FROM rolls ORDER BY roll_id DESC LIMIT 1").fetchone()
            snapshot = dict(data=dict(version=version), prompt=None, premises=None, sets=None, amounts=None)
            r.questions_store.ask(g.db, args[0], snapshot, "opener", user=g.uid(r.P), campaign=g.cid,
                                  investigator=g.iid[r.P], roll=number)
            g.db.commit()
        elif op == "relink":
            svc = r.CampaignService(g.db)
            svc.unlink_channel(r.K, g.cid, args[0])
            svc.create(r.K, "Other", args[0], r.play.GUILD)
        elif op == "end_payment":
            tg = importlib.import_module("cocbot.pulp.tough_guy")
            iid = g.iid[r.P]
            tg.end(db, g.uid(r.P), g.cid, iid, tg.open_payment(db, g.cid, iid).event)
        elif op == "age_questions":
            g.db.execute("UPDATE question_records SET asked_at='2025-01-01T00:00:00.000Z' WHERE status='open'")
            g.db.commit()
        else:
            raise ValueError(f"unknown fixture {op}")
