"""Guard the boundary between menus and questions that settle game state."""
import ast
from pathlib import Path


# These controls belong to the optional journal. Navigation is rebuilt from IDs,
# and the action runner checks revisions and receipts without a stored question.
JOURNAL_CONTROLS = {
    ("engine/discord/interactions.py", "Decision"),
    ("engine/discord/roll_posts.py", "Controls"),
    ("engine/discord/rolls.py", "Input"),
    ("engine/discord/sheets.py", "Controls"),
    ("engine/discord/sheets.py", "SheetForm"),
}


# Outside the resource/condition workflows, or forwarding to a question on another view.
EXCEPTIONS = {
    "announcer": "View Modal",
    "age_views": "AgeModal AgeSplitModal",
    "allocation_views": "InterestSpecView ArchetypeSpecView InterestPickerView InterestPointsModal InterestScreenView",
    "ammo_views": "ReloadView SizeModal TargetView",
    "arrange_views": "ArrangeView",
    "campaign_choice_views": "CampaignChoiceView",
    "characteristic_methods": "MethodModal",
    "choices_form": "ChoicesFormView ChoicesModal",
    "choices_views": "ChoicesStepView ChoiceSpecView",
    "collection_views": "CollectionView ConfirmDeleteView",
    "combat_luck_views": "_SetPick",
    "creation_views": "StepView",
    "editor_views": "BioModal ReviewBioModal",
    "experience_views": "DiscardConfirmView PackageSpecView MythosModal PackagePointsModal _Modal",
    "sheet_and_check": "PostConcealedView",
    "keeper_views": "DetailView",
    "console_history": "HistoryView",
    "roster_views": "RosterView",
    "occupation_views": "OccupationStepView OccupationCardView OccupationSearchModal HomebrewModal",
    "opposed_views": "OpposedModal",
    "panels": "OwnedView OwnedModal",
    "party_views": "ReadoutView LossModal AwardModal",
    "point_forms": "SkillEditModal",
    "points_views": "PointsPreviewView PointsBoxModal AllocationStepView",
    "pulp_cog": "UnderstandingView",
    "pulp_creation_views": "TalentsStepView PulpOptionsView", "archetype_points_views": "ArchetypePointsView ArchetypePointsModal",
    "post_views": "JoinedView",
    "pulp_talent_choice": "_Owned TalentChoiceView TalentChoiceModal ChooseTalentView",
    "question_recovery": "Offers ReopenForm Pages",
    "review_views": "ReviewFixView _Modal",
    "sanity_reduce_views": "ResilientModal",
    "sheet_pages": "SheetPagesView StoryView WeaponsView RestModal BackstoryModal TextModal LookModal MoneyModal WeaponModal ArmourSheetModal",
    "skill_picker_views": "SkillSearchModal",
    "specialization_views": "SpecNameView SpecNameModal",
    "weapon_list_views": "WeaponListView SearchModal",
    "weapon_pick_views": "PickView PickSearchModal AddView",
}


def test_discord_question_bases():
    """Check named View/Modal subclasses transitively. This cannot prove that callbacks
    on an existing class use answering(), or see dynamically attached or aliased bases.
    """
    root = Path(__file__).resolve().parents[1]
    classes = []
    for path in sorted(p for folder in ("apps/discord_bot", "engine/discord") for p in (root / folder).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = {ast.unparse(base).split(".")[-1] for base in node.bases}
                classes.append((path, node, bases))

    def descendants(*names):
        known = set(names)
        while new := {cls.name for _, cls, bases in classes if bases & known} - known:
            known.update(new)
        return known

    ui = descendants("View", "Modal")
    questions = descendants("Question")
    errors = []
    for path, cls, bases in classes:
        if (path.relative_to(root).as_posix(), cls.name) in JOURNAL_CONTROLS:
            continue
        if bases & ui and not bases & questions and cls.name not in EXCEPTIONS.get(path.stem, "").split():
            errors.append(f"{path.relative_to(root)}:{cls.lineno} {cls.name} needs a question base or a reviewed exemption")
    assert not errors, "\n".join(errors)
