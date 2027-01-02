"""Guard the boundary between menus and questions that settle game state."""
from contextlib import closing
import json
from pathlib import Path

from cocbot.campaigns.questions import ask
from tests import early, source_scan
from tests.helpers import fresh_db


def test_campaign_amounts_keep_the_original_player_order():
    with closing(fresh_db()) as db:
        db.execute("INSERT INTO campaign_records(name,created_by) VALUES('Lamp','1')")
        for iid, owner in ((10, "9999"), (12, "1111")):
            db.execute("INSERT INTO characters(character_id,name,owner,variant) VALUES(?,?,?,'coc7e')",
                       (iid, owner, owner))
            db.execute("INSERT INTO coc_sheets(investigator_id,hp_current) VALUES(?,12)", (iid,))
            db.execute("INSERT INTO campaign_cast(campaign_id,character_id,user_id) VALUES(1,?,?)",
                       (iid, owner))
        key = ask(db, "rest", {"amounts": ("hp",)}, "keeper", campaign=1)
        snapshot, = db.execute("SELECT snapshot FROM questions WHERE question_id=?", (key,)).fetchone()
        assert list(json.loads(snapshot)["amounts"].items()) == [("12", {"hp": 12}), ("10", {"hp": 12})]


# These controls belong to the optional journal. Navigation is rebuilt from IDs,
# and the action runner checks revisions and receipts without a stored question.
JOURNAL_CONTROLS = {
    ("engine/discord/action_groups.py", "Line"),
    ("engine/discord/confirm.py", "Decision"),
    ("engine/discord/roll_posts.py", "Controls"),
    ("engine/discord/rolls.py", "Input"),
    ("engine/discord/sheets.py", "Controls"),
    ("engine/discord/sheets.py", "SheetForm"),
    ("engine/discord/step_layout.py", "StepControls"),  # admission only, Edit again reopens Inputs without a write
    ("engine/discord/sheet_fields.py", "Name"),  # opening-specific receipt, no record until submission
    ("engine/discord/steps.py", "Frame"),  # navigate by address, write against the draft revision
    ("engine/discord/steps.py", "Inputs"),
    ("engine/discord/picker.py", "SearchForm"),
    ("engine/discord/history.py", "View"),  # navigation and selection only, the decision owns the write
    ("engine/discord/help.py", "View"),  # read only: every press redraws the page its id names
    # the shared decision post: every control answers its stored question row by id, live or after a restart
    ("engine/discord/attacks.py", "OptionView"),  # the stored question names the option and stage
    ("engine/discord/decisions.py", "View"),
    ("engine/discord/decisions.py", "_Form"),
    # _Review saves a question itself. Approve and Deny answer it through the game's contract.
    ("engine/discord/campaign_requests.py", "_Review"),
    ("engine/discord/campaign_requests.py", "RequestView"),
    ("engine/discord/campaign_requests.py", "Denial"),
    # These addresses reopen saved settings only. Live writes check the version and consequences under lock.
    ("engine/discord/campaign_rules.py", "Page"),
    ("engine/discord/campaign_rules.py", "Numbers"),
}


# Outside the resource/condition workflows, or forwarding to a question on another view.
EXCEPTIONS = {
    "announcer": "View Modal",
    "age_views": "AgeModal AgeSplitModal",
    "ammo_views": "ReloadView SizeModal TargetView",
    "arrange_views": "ArrangeView",
    # /bot disable has no game question row. UniversalBot.dispatch routes every press to bot_admin._request.
    # tests/test_universal_servers.py::_admin checks the asker, single use, cancellation and restart expiry.
    "bot_admin": "_PreviewView",
    "campaign_choice_views": "CampaignChoiceView",
    "characteristic_methods": "MethodModal",
    "choices_form": "ChoicesFormView ChoicesModal",
    "choices_views": "ChoicesStepView ChoiceSpecView",
    "combat_luck_views": "_SetPick",
    "creation_views": "StepView",
    "editor": "CreateModal",
    "sheet_editor": "EditorView EditorForm",
    "experience_views": "MythosModal PackageNameModal",  # the issuing view owns the claim
    "sheet_and_check": "PostConcealedView",
    "keeper_views": "DetailView",
    "roster_views": "RosterView",
    "occupation_views": "OccupationStepView OccupationCardView OccupationSearchModal HomebrewModal",
    "panels": "OwnedView OwnedModal",
    "party_views": "ReadoutView LossModal AwardModal",
    "point_forms": "SkillEditModal",
    "points_views": "PointsPreviewView PointsBoxModal AllocationStepView",
    "pulp_cog": "UnderstandingView",
    "pulp_creation_views": "TalentsStepView PulpOptionsView",
    "post_views": "JoinedView",
    "pulp_talent_choice": "_Owned TalentChoiceView CreationChoice TalentChoiceModal ChooseTalentView",
    "question_recovery": "Offers Pages",
    "contests": "AnswerForm Invitation",
    "contest": "Contest",
    "comparisons": "Comparison",  # joined host, each ruling carries its own Decision
    "action_groups": "ReopenForm",
    "review_views": "ReviewStepView",  # only the guarded buttons carry the Decision
    "sanity_reduce_views": "ResilientModal",
    "skill_picker_views": "PickerStep SkillSearchModal",
    "specialization_views": "SpecNameView SpecNameModal",
    "weapon_pick_views": "AddView",
}


@early.ahead(source_scan.start)
def test_discord_question_bases():
    """Check named View/Modal subclasses transitively. This cannot prove that callbacks
    on an existing class use answering(), or see dynamically attached or aliased bases.
    """
    classes = [(name, line, cls, set(bases)) for name, line, cls, bases in source_scan.start().result()["bases"]]

    def descendants(*names):
        known = set(names)
        while new := {cls for _, _, cls, bases in classes if bases & known} - known:
            known.update(new)
        return known

    ui = descendants("View", "Modal")
    questions = descendants("Question")
    errors = []
    for path, line, cls, bases in classes:
        if (path, cls) in JOURNAL_CONTROLS:
            continue
        if bases & ui and not bases & questions and cls not in EXCEPTIONS.get(Path(path).stem, "").split():
            errors.append(f"{path}:{line} {cls} needs a question base or a reviewed exemption")
    assert not errors, "\n".join(errors)
