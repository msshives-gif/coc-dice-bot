"""Treatments, hazards, exposure and decisions by the patient."""
from cases._mosh_ways import screens
from cases import mosh_downtime as downtime
from cases import mosh_receipts as receipts
from cases import mosh_table as table
from cases import mosh_upkeep as upkeep


def register(add):
    show = screens(add)
    show(downtime.debt_limits, "Apply care")
    show(downtime.debt_limits, "Apply care", at=2)
    show(downtime.debt_limits, "Keep debt part · 3", "Treat whole minimum · 1")

    show(downtime.treatment, "Keep debt part · 2", "Treat whole minimum · 1")
    show(downtime.treatment, "Keep debt part · 2", "Treat whole minimum · 1", at=2)

    show(receipts.care_costs, "Roll damage", "Roll damage [+]", "Roll damage [−]", feed=(5, 5))
    show(receipts.care_costs, "Review damage · 2", "Review damage · 3")
    show(receipts.care_costs, "Take dose", "Take dose [+]", "Take dose [−]", who="peer", feed=(2, 2, 2, 2))
    show(receipts.care_costs, "Review damage", who="peer")
    show(receipts.care_costs, "Take dose", "Take dose [+]", "Take dose [−]", at=2, feed=(2, 2, 2, 2))
    show(receipts.care_costs, "Overdose", "Overdose [+]", "Overdose [−]", feed=(1, 1, 1))
    show(receipts.care_costs, "Apply care", "Apply care [+]", "Apply care [−]", who="peer")
    show(receipts.care_costs, "Side effect", "Side effect [+]", "Side effect [−]", who="peer", feed=(2, 2, 2))
    show(receipts.care_costs, "Score loss", "Score loss [+]", "Score loss [−]", who="peer")

    show(receipts.departure, "Record reminder")

    show(receipts.healer_left, "Apply care", "Apply care [+]", "Apply care [−]", who="peer")
    show(receipts.healer_left, "Side effect", "Side effect [+]", "Side effect [−]", who="peer", feed=(2, 2, 2))

    # Each of the eleven receipts names its own care event.
    for copy in range(1, 12):
        show(receipts.many_calls, "Take dose", "Take dose [+]", "Take dose [−]", at=copy, feed=(2, 2, 2, 2))
        show(receipts.many_calls, "Review damage", at=copy)

    show(table.air_previews, "Subtract interval", who="third")

    show(table.courses, "Record reminder", who="peer")
    show(table.courses, "Side effect", "Side effect [+]", "Side effect [−]", who="peer", feed=(2, 2, 2))
    show(table.courses, "Apply care", at=2, who="peer")

    show(table.daily, "Restore Health")

    show(table.exposure, "Roll damage", "Roll damage [+]", "Roll damage [−]", feed=(5, 5))
    show(table.exposure, "Review damage")
    show(table.exposure, "Reduce scores")
    show(table.exposure, "Review damage", at=3)
    show(table.exposure, "Record reminder")
    show(table.exposure, "Record reminder", at=2)

    show(table.one_course, "Apply care", who="peer")
    show(table.one_course, "Record reminder", who="peer")
    show(table.one_course, "Apply care", at=3, who="peer")
    show(table.one_course, "Side effect", "Side effect [+]", "Side effect [−]", at=2, who="peer", feed=(2, 2, 2))
    show(table.one_course, "Apply care", at=4)

    show(table.one_hit, "Roll damage", "Roll damage [+]", "Roll damage [−]", feed=(5, 5))
    show(table.one_hit, "Chime", "Chime [+]", "Chime [−]")
    show(table.one_hit, "Mist", "Mist [+]", "Mist [−]")

    show(table.partial_treatment, "Apply care", who="peer")
    show(table.partial_treatment, "Record reminder", at=2, who="peer")
    show(table.partial_treatment, "Apply care", at=2, who="peer")
    show(table.partial_treatment, "Side effect", "Side effect [+]", "Side effect [−]", at=2, who="peer", feed=(2, 2, 2))

    show(table.patients, "Apply care", "Apply care [+]", "Apply care [−]", who="peer")
    show(table.patients, "Side effect", "Side effect [+]", "Side effect [−]", who="peer", feed=(2, 2, 2))
    show(table.patients, "Score loss", "Score loss [+]", "Score loss [−]", who="peer")
    show(table.patients, "Apply care", at=2, who="peer")

    show(table.recovery_routes, "Restore Health")
    show(table.recovery_routes, "Count earlier heal", "Restore now")
    show(table.recovery_routes, "Restore Health", at=2)
    show(table.recovery_routes, "Restore Health", at=4)
    show(table.recovery_routes, "Count earlier heal", "Restore now", at=3)

    show(table.rounds, "Apply care")

    show(table.separate_dice, "Apply care [+]", "Apply care [−]", who="peer")
    show(table.separate_dice, "Side effect", "Side effect [+]", "Side effect [−]", who="peer", feed=(2, 2, 2))
    show(table.separate_dice, "Score loss", "Score loss [+]", "Score loss [−]", who="peer")
    show(table.separate_dice, "Apply care [+]", "Apply care [−]", at=2, who="peer")
    show(table.separate_dice, "Side effect", "Side effect [+]", "Side effect [−]", at=2, who="peer", feed=(2, 2, 2))

    show(table.stimulant, "Record reminder")
    show(table.stimulant, "Take dose", "Take dose [+]", "Take dose [−]", feed=(2, 2, 2, 2))
    show(table.stimulant, "Overdose", "Overdose [+]", "Overdose [−]", feed=(1, 1, 1))
    show(table.stimulant, "Take dose", "Take dose [+]", "Take dose [−]", at=2, feed=(2, 2, 2, 2))

    show(upkeep.reminders, "Record reminder")
