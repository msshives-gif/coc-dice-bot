"""Typed, scenario-local names. Only rewrite numbers in known identifier contexts."""
import json
import re

LINKS = dict(investigator_id="hero", pending_investigator_id="hero", applied_to="hero",
             campaign_id="campaign", from_campaign_id="campaign", creation_campaign_id="campaign",
             event_id="history", history_id="history", hp_event_id="history", previous_event="history",
             reverts_event_id="history", reverted_by_event_id="history", belief_source="history",
             ruling="history", removal="history", death="history", temporary_hp="history",
             roll_id="roll", parent_roll_id="roll", opposed_of="roll", replaces_roll_id="roll",
             applied_roll_id="roll", first_roll_id="roll", last_roll_id="roll", end_roll="roll",
             damage_id="damage", condition_id="condition", question_id="decision",
             bout_id="history", state_source="history", hit_of="history",
             mark_id="carried", weapon_id="weapon", run_id="run", occupation_id="occupation",
             pulp_event_id="payment", skill_id="definition", report_id="report",
             magic_after="history", death_mark="carried")
SPECIAL = {("build", "character_id"): "hero", ("buildPress", "character_id"): "hero",
           ("payment", "event_id"): "payment", ("spend", "event_id"): "spend",
           ("notice", "id"): "notice", ("influence", "row_id"): "influence",
           ("runRoll", "row_id"): "runRoll", ("soak", "use_id"): "soak",
           ("understanding", "use_id"): "understanding"}
PREFIX = {"hero": "h", "campaign": "c", "history": "e", "roll": "r", "decision": "q", "damage": "d"}
# Only these lists use a trailing parenthesized number for a shown roll.
HELD = re.compile(r"(?:Held until [^\n]+ returns|以下事项保留至 [^\n]+ 归队|These consequences will not be applied|"
                  r"以下后果不会结算|resolve them by hand\.|请守秘人手动结算。)(?:\n- [^\n]+)+")
HELD_NUMBER = re.compile(r"([（(]#)(\d+)(?=[)）](?:\n|$))")
TEXT = [
    # Waiting options, submitted choices and their receipts share the caption.
    # Only the hash-prefixed field is a roll. The leading list position stays literal.
    ("roll", r"(?:^\d+ · |Dismissed from your list: |Back on your list: |已从你的列表移除：|已放回你的列表：)"
             r"(?:[^\n]{1,40}? · )?#(?=\d+ · )"),
    ("roll", r"#(?=\d+ · [^\n]+ · (?:Already dismissed from your list|已从你的列表移除，该项仍待处理))"),
    ("hero", r"(?:Shared draft|共享草稿) #"),
    ("roll", r"(?:Dodge succeeds|Dodge fails|End of fight|闪避成功|闪避失败|战斗结束) · #(?=\d+ )"),
    ("decision", r"(?:Question|问题|confirmation|检定确认|确认问题|attack choice|攻击选择) #"),
    ("run", r"(?:Talent run|持续天赋) #"),
    # A first-game contest uses its opening roll's ID.
    ("roll", r"(?:finish contest|完成对抗|Damage for hit|命中|Unpaid psychic cost for|Psychic cost on|"
             r"Talent choice on|Roll choice on|Luck on|Push on|Heal on|Tick on|Optional psychic cost on|"
             r"Unrolled damage on) #|#(?=\d+ 的(?:灵能消耗|天赋选择))"),
    ("roll", r"(?:concealed check(?: posted)?: #|暗中检定(?:已公开)?：#)"),
    ("hero", r"(?:Wakes up \(Keeper\)|醒来（守秘人）) · #"),
    ("roll", r"#(?=\d+ · (?:CON|体质|Improvement check|成长检定)\b)"),
    ("campaign", r"(?:\*\* created \(#|已创建 \*\*[^\n]+?\*\*（#|campaign:|(?:\bcampaign|战役) #(?=[1-9]\d*\b))"),
    # Channel notices name a campaign before the generic bold roll reference below.
    ("campaign", r"(?:The Keeper linked this channel to|This channel is no longer linked to|The direct link to|"
                 r"守秘人已将本频道关联到|本频道已取消关联|本频道与) \*\*[^\n]+?\*\*(?: \(#|（#)"),
    ("history", r"(?:Mythos believer \(#|神话信徒 [（(]#|Also reverted conversion #|同时撤销了转换 #)"),
    ("damage", r"(?:Damage post #|伤害记录 #)"),
    ("history", r"(?:history #|记录 #|revert (?:HP|MP|SAN|Luck) #|撤销 (?:HP|MP|理智|幸运) #)"),
    ("roll", r"(?:\*\* \(#(?=\d+\))|roll:|Sanity roll, #|(?:理智|智力)检定（#)"),
    ("hero", r"(?:\*\*[^*\n]+\*\*[^\n]*?  \x60#(?=\d+\x60 · )|investigator:)"),
    ("history", r"#(?=\d+ · (?:<t:|<@))"),
    ("condition", r"(?:End insanity #|解除疯狂 #|• #(?=\d+ \*\*))"),
    ("roll", r"#(?=\d+ \u00b7 [^\n]+? \u00b7 (?:\U0001f916|\u270b) )"),
    ("roll", r"(?:Roll against #|comparison with #|结果见与 #|answered by #|opposes #|由 #|对抗 #|INT #|智力 #|"
             r"Psychoanalysis #|精神分析 #|Luck #|幸运 #|reconsider treatment #|(?:treatment|First Aid|roll|injury|today) \(#|治疗（#|"
             r"(?:Auto|Manual|自动|手动) · #|#(?=\d+ (?:\[|\*\*\d))|> · #(?=\d+(?:\n|$)))"),
    ("roll", r"(?:pushed as #|pushed from #|孤注一掷为 #|孤注一掷自 #)"),
    ("roll", r"(?:The roller must settle [^\n]+? on|请投掷者先处理) #"),
    ("hero", r"(?:Offer for|<@\d+> 将) #"),
    ("roll", r"(?i)(?:rolls? #|/rolls roll:|检定 #|对掷骰 #|CON #|体质 #|SAN loss #|理智损失 #|push #|孤注一掷 #|"
             r"replaced by #|replaces #|取代 #|第 #|(?:^|\s)\x60#(?=\d+\x60)|第 (?=\d+ (?:号掷骰|次检定(?:正在等待守秘人裁定|判为|未命中，疯狂精准结束))))"),
    ("hero", r"(?:offers you|Confirm to move|Moved|accepted|Last offer ·|邀请你接收|确认将|已将|接收了|最近的转让 ·) #"),
    ("hero", r"(?i)(?:hero #|investigator #|英雄 #|调查员 #|#(?=\d+ <@))"),
    ("history", r"(?i)(?:reverted #|已撤销 #|撤销了 #|(?:^|\n)[* ]*#(?=\d+ (?:·|<t:)))"),
    ("report", r"(?i)(?:report #|报告 #|report-(?=\d+\.txt))"),
]
PATTERNS = [(group, re.compile("(" + expr.replace("(?i)", "") + r")(\d+)", re.I)) for group, expr in TEXT]
JSON_LINKS = {**LINKS, "roll": "roll", "iid": "hero", "cid": "campaign", "round_question": "decision",
              "con_roll": "roll", "con_roll_id": "roll", "power_roll": "roll", "roll_no": "roll",
              "question": "decision", "damage_id": "damage", "loss_event": "history", "hp_event": "history",
              "event": "history", "condition": "condition", "investigator": "hero", "campaign": "campaign",
              "run": "run", "group_roll": "roll", "root_roll": "roll", "source_roll": "roll",
              "target_roll": "roll", "hp_change": "notice", "loss_event_id": "history",
              "start_event": "history", "insanity": "history", "reducible": "history", "since": "history",
              "phase": "history", "period": "history", "request_event": "history", "extra_for": "condition",
              "patient": "hero", "parent": "decision", "group": "decision",
              "payment": "payment", "event_ids": "payment", "talent_roll": "roll", "hh_back_of": "payment",
              "hh_back_roll": "roll", "replaced_by": "roll", "replaces": "roll"}


class Handles:
    def __init__(self):
        self.numbers = {}
        self.raw = {}

    def get(self, group, value):
        if not group or value is None or (group != "shown" and (not str(value).isdecimal() or not int(value))):
            return value
        numbers = self.numbers.setdefault(group, {})
        number = str(value) if group == "shown" else int(value)
        if number not in numbers:
            handle = PREFIX.get(group, group + "-") + str(len(numbers) + 1)
            if handle in self.raw:
                raise ValueError(f"ambiguous handle {handle}")
            self.raw[handle] = number
            numbers[number] = handle
        return numbers[number]

    def visible(self, group, value):
        if group == "roll" and (handle := self.numbers.get("shown", {}).get(value)):
            return handle
        return self.get(group, value)

    def text(self, value):
        if isinstance(value, dict):
            return {k: self.text(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.text(x) for x in value]
        if isinstance(value, str) and ("#" in value or "code:" in value or "roll:" in value or "campaign:" in value
                                      or "号掷骰" in value or "次检定" in value
                                      or "report-" in value or "investigator:" in value):
            if codes := self.numbers.get("shown"):
                value = re.sub(r"(#|/rolls code:)([a-f0-9]{6})(?![a-f0-9])",
                               lambda m: m[1] + "⟨" + codes[m[2]] + "⟩" if m[2] in codes and not m[2].isdecimal()
                               else m[0], value)
            if "\n- " in value:
                def held(match):
                    return HELD_NUMBER.sub(lambda m: m[1] + "⟨" + self.visible("roll", m[2]) + "⟩", match[0])
                value = HELD.sub(held, value)
            for group, pattern in PATTERNS:
                value = pattern.sub(lambda m: m[1] + "⟨" + self.visible(group, m[2]) + "⟩", value)
        return value

    def report(self, body):
        """The report has a separate numbering context in each section."""
        groups = {"[rolls]": "roll", "[history]": "history", "[questions]": "decision"}
        group = None
        result = []
        for line in body.splitlines(keepends=True):
            if line.startswith("["):
                group = groups.get(line.strip())
            elif group:
                def link(match):
                    kind = {"roll": "roll", "event": "history", "damage": "damage", "→": "roll"}
                    return match[1] + "⟨" + self.visible(kind.get(match[2], group), match[3]) + "⟩"
                line = re.sub(r"((roll|event|damage|→)? ?#)([0-9a-f]{6}\b|\d+)", link, line)
            result.append(line)
        return self.text("".join(result))

    def request(self, value):
        """Composite action identifiers have typed components and a literal prefix."""
        if not isinstance(value, str):
            return value
        tough = re.fullmatch(r"b15t:([td])(\d+):(\d+):(\d+)", value)
        if tough:
            tag, source, hero, last = tough.groups()
            group = "history" if tag == "t" else "damage"
            return f"b15t:{tag}{self.get(group, source)}:{self.get('hero', hero)}:{self.get('payment', last)}"
        for prefix, group in ((r"hh_back:", "payment"), (r"\d+#", "hero"),
                              (r"nb_conscious:nt:", "history"), (r"s1_avoid:rv:", "history"),
                              (r"nb_conscious:(?:ps|b16s):|nb_fumble:|nb_heal:|rs3-sanity-", "roll")):
            match = re.fullmatch(f"({prefix})([0-9]+)", value)
            if match:
                return match[1] + str(self.get(group, match[2]))
        return value

    def answer(self, kind, value):
        if value.startswith("next:"):
            return "next:" + str(self.get("decision", value[5:]))
        if kind == "join.offer":
            return self.get("campaign", value)
        if kind in ("heal", "heal.again", "therapy.recorded", "fatal.pick", "fatal.rule") and value.isdecimal():
            return self.get("hero", value)
        if kind.startswith(("damage.", "fatal.", "therapy")):
            return re.sub(r"^\((\d+),", lambda m: f"({self.get('hero', m[1])},", value)
        if kind == "self_help":
            return re.sub(r", (\d+)\)$", lambda m: f", {self.get('condition', m[1])})", value)
        return self.text(value)

    def snapshot(self, obj, row):
        kind, data = row["kind"], obj.get("data")
        if kind in ("confirm", "attack.action", "attack.option") and "characters" in obj:
            obj["characters"] = [self.get("hero", n) for n in obj["characters"]]
        if kind == "confirm":
            # Only the opaque confirmation fingerprint varies with the file's numbering.
            from engine.table.confirmation import Button
            button = Button.decode(obj["button"])
            terms = obj["terms"]
            if ((obj["asker"], terms["do"], button.kind) not in (
                    ("editor", "editor", "editor"), ("sheet", "delete", "delete"), ("sheet", "change", "remove"), ("section_remove", "change", "remove"))
                    or button.offer or button.number is not None or button.target != terms["character"]
                    or button.actor != row["user_id"] or button.channel != row["channel_id"]
                    or button.until != obj["until"] or button.encode() != obj["button"]):
                raise ValueError("unexpected sheet confirmation")
            obj["button"] = button.kind
            terms["character"] = self.get("hero", button.target)
            if terms["do"] == "editor" and (terms["key"] not in ("roll", "archive", "finish")
                                              or terms["token"] != "editor_revision" or type(terms["revision"]) is not int):
                raise ValueError("unexpected editor question")
            if terms["do"] == "change":
                change, screen = terms["change"], terms["screen"]
                data = change["data"]
                if (change["kind"] != "remove" or change["character"] != button.target
                        or data["section"] != screen["section"] or data["row"] != screen["row"]):
                    raise ValueError("confirmation for a different section row")
                change["character"] = terms["character"]
                if screen["section"] == "weapons":
                    screen["row"] = data["row"] = self.get("weapon", data["row"])
            if "listing" in terms:
                if terms["listing"]["entry"] != str(button.target):
                    raise ValueError("confirmation for a different card")
                terms["listing"]["entry"] = terms["character"]
            return obj
        if kind == "campaign.end":
            for entry in obj.get("terms", {}).get("consequences", ()):
                questions, hero, name, subject, shown, roll = entry
                entry[:] = [[self.get("decision", q) for q in questions], self.get("hero", hero), name, subject,
                            self.visible("roll", str(shown)) if shown is not None else None, self.get("roll", roll)]
        if kind == "creation.arrange":
            # Only the campaign is a database reference. Channel and guild are Discord IDs.
            link = obj["link"]
            if not isinstance(link, list) or len(link) != 3 or type(link[0]) is not int:
                raise ValueError("invalid arrangement link")
            link[0] = self.get("campaign", link[0])
        if "roster" in obj:
            obj["roster"] = [[x[0], self.get("history", x[1])] if x[0] in ("request", "membership")
                             else [self.get("hero", x[0]), *x[1:]] for x in obj["roster"]]
        if isinstance(data, dict):
            if kind == "console" and "reopened" in data:
                data["reopened"] = [self.get("decision", key) for key in data["reopened"]]
            if kind == "psychic.hit" and "offer" in data:
                # The opaque fingerprint binds the actual test number. Decode its address,
                # just as for a confirmation, and exercise it after restart on both numberings.
                from engine.table.confirmation import OfferButton
                button = OfferButton.decode(data["offer"])
                if (not data["retry"] or button.key != "push" or button.about.kind != "test"
                        or button.about.id != row["roll_id"] or button.version != 1):
                    raise ValueError("resistance on a different check")
                data["offer"] = [button.key, self.get("roll", button.about.id), button.version]
            if kind in ("heal", "heal.again"):
                obj["data"] = {self.get("hero", k): v for k, v in data.items()}
            if kind == "receipt":
                data["event_id"] = self.get("payment", data["event_id"])
            if kind == "party" and "result" in data:
                data["result"] = self.get("history" if data.get("award") is not None else "roll", data["result"])
            if kind == "talent" and data.get("appearance"):
                data["appearance"] = self.get("roll", data["appearance"])
            if kind == "tie":
                data["side"] = self.get("roll", data["side"])
            if kind == "table" and data.get("action") == "pick":
                # The paired button owns the question that adds the condition.
                data["condition"] = self.get("decision", data["condition"])
            injury = data.get("stamp" if kind == "table.hit" else "seen")
            if kind in ("personal", "undo", "table.hit") and not row["campaign_id"] and injury:
                for mark in injury["marks"]:
                    mark[1] = self.get("carried", mark[1])
            if kind in ("con.major", "con.standard", "con.dying", "con.hourly") and "key" in data:
                key = data["key"]
                if kind == "con.major":
                    data["key"] = self.get("history", key)
                elif isinstance(key, str) and re.fullmatch(r"rejoin:\d+", key):
                    data["key"] = "rejoin:" + self.get("decision", key.partition(":")[2])
                elif isinstance(key, str) and re.fullmatch(r"(?:heal|fatal|dying|chk|sw_w|\d+)(?::\d+)+", key):
                    data["key"] = re.sub(r":(\d+)", lambda m: ":" + str(self.get("roll", m[1])), key)
            if kind.startswith("therapy"):
                for option in data.get("options", ()):
                    option[1] = self.get("hero", option[1])
            if isinstance(data.get("therapy"), dict):
                for option in data["therapy"].get("options", ()):
                    option[1] = self.get("hero", option[1])
            source = data.get("source")
            if isinstance(source, int):
                data["source"] = self.get("history", source)
            elif kind == "spend" and isinstance(source, dict) and "about" in source:
                # Tough Guy saves the previous pulp payment from the b15t request, or zero.
                source["last"] = self.get("payment", source["last"])
        return self.nested(obj)

    def nested(self, obj, key=""):
        if isinstance(obj, dict):
            if "source" in obj and "condition_id" in obj:
                obj["source"] = self.get("history", obj["source"])
            if key == "mark" and "id" in obj:
                obj["id"] = self.get("condition", obj["id"])
            if key == "run" and "first" in obj:
                obj["first"] = self.get("roll", obj["first"])
            # A report's operator snapshot nests serialized History values one level deeper.
            if obj.get("kind") == "concealed_roll" and str(obj.get("new")).startswith("["):
                obj["new"] = json.loads(obj["new"])
            if obj.get("kind") == "concealed_post" and isinstance(obj.get("new"), str):
                obj["new"] = self.roll_text(obj["new"])
            if obj.get("msg") == "ks_history":
                obj["params"]["id"] = self.visible("roll", str(obj["params"]["id"]))
                obj["text"] = self.roll_text(obj["text"])
            # An imported sheet's ambiguous occupation note keeps the entry it chose (import_draft, sheet_import).
            if obj.get("msg") in ("fx17a3_lists", "fx17a3_group") and "selected" in obj.get("params", {}):
                obj["params"]["selected"] = self.get("occupation", obj["params"]["selected"])
            if key in ("names", "amounts", "people") and obj and all(k.isdecimal() for k in obj):
                return {self.get("hero", k): self.nested(v) for k, v in obj.items()}
            return {k: self.nested(v, k) for k, v in obj.items()}
        if isinstance(obj, list):
            if key == "hit" and len(obj) == 3:
                return [self.get(k, v) for k, v in zip(("campaign", "hero", "history"), obj)]
            if key == "lift" and len(obj) == 4:
                return [self.get("history", obj[0]), self.get("condition", obj[1]), *obj[2:]]
            if key == "people":
                return [[self.get("hero", x[0]), *self.nested(x[1:])] for x in obj]
            if key == "about" and len(obj) == 2 and isinstance(obj[1], str):
                return [self.get("hero", obj[0]), obj[1]]
            if key == "marks" and all(isinstance(x, list) and len(x) == 2 for x in obj):
                return [[name, self.get("condition", id_)] for name, id_ in obj]
            return [self.nested(v, key) for v in obj]
        if isinstance(obj, str):
            if key in ("request", "key"):
                obj = self.request(obj)
            obj = self.text(obj)
        if key in ("hit", "mark"):
            return self.get("history" if key == "hit" else "condition", obj)
        return self.get(JSON_LINKS.get(key), obj)

    def roll_text(self, value):
        return re.sub(r"#([a-f0-9]{6}\b|\d+)", lambda m: f"#⟨{self.visible('roll', m[1])}⟩", value, count=1)

    def field(self, group, column, value, row, messages):
        if value is None:
            return None
        if column == "shown_id":
            return self.get("shown", value)
        if group == "dismissal":
            if column == "digest":
                return self.get("digest", int(value, 16))
            if column == "hidden_id":
                return self.get("dismissal", value)
            if column == "entry":
                if __package__:
                    from .journal_facts import waiting_entry
                else:
                    from journal_facts import waiting_entry
                return waiting_entry(self, value, messages, first=True)
        if group == "reportShare" and column == "body":
            return self.report(value)
        if group == "notice" and column == "detail" and row["field"] == "weapon":
            return self.get("weapon", value)
        if group == "decision" and column == "snapshot":
            return self.snapshot(json.loads(value), row)
        if group == "decision" and column == "answer":
            return self.answer(row["kind"], value)
        if group == "zero" and column == "previous_marks":
            return [[self.get("campaign", x[0]), *x[1:]] for x in json.loads(value)]
        if column == "message_id":
            return messages.get(str(value)) or self.get("post", value)
        link = SPECIAL.get((group, column), LINKS.get(column))
        if group == "history":
            kind = row["kind"]
            if column == "ref_id":
                if kind in ("condition_add", "condition_remove", "conscious_lift", "conscious_fall", "psy_halved"):
                    link = "condition"
                elif kind in ("roll", "concealed_roll", "concealed_post", "luck_spend", "judged_roll",
                              "judged_undone", "pulp_heal", "dying_roll", "luck_pow_gain", "amnesia_luck",
                              "first_aid_fatal", "first_aid_died", "first_aid_spared", "pulp_augment_san",
                              "pulp_augment_no_cost", "psy_treat", "psy_fumble", "psy_barred", "psychoanalysis_luck"):
                    link = "roll"
                elif kind == "understanding_used":
                    link = "understanding"
                elif kind == "revert" and row["field"] == "condition":
                    link = "condition"
                elif kind.startswith("pulp_") or kind == "resource":
                    link = "payment"
                else:
                    link = "history"
            if column == "new_value":
                if kind in ("roll", "concealed_post", "wound_recovery"):
                    return self.roll_text(value)
                link = {"judged_undone": "roll", "condition_remove": "history",
                        "psy_barred": "hero", "psychoanalysis_luck": "roll"}.get(kind, link)
            if kind == "sanity_insanity" and column == "old_value":
                link = "condition"
        if link:
            return self.get(link, value)
        if isinstance(value, str):
            if value.startswith(("{", "[")):
                try:
                    return self.nested(json.loads(value))
                except json.JSONDecodeError:
                    pass
            if column in ("request_id", "request_key", "applied_request_id", "interaction_id"):
                return self.get("request", self.request(value))
            return self.text(value)
        return value
