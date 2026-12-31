from django.core.management.base import CommandError
from django.db import connection

from .models import Option, Question


def save_bank(name, exam, questions):
    """Create or update one bank. Call inside a transaction.

    Each question is a dict of Question fields plus "options", a list of Option fields.
    """
    ids = [q["question_id"] for q in questions]
    clash = Question.objects.filter(question_id__in=ids).exclude(bank=name).first()
    if clash:
        raise CommandError(f"{clash.question_id} は別の教材 {clash.bank} にあります")
    # Questions dropped from the file stay for old results but are no longer drawn.
    Question.objects.filter(bank=name).exclude(question_id__in=ids).update(active=False)
    drafts = [q["options"] for q in questions]
    rows = [
        Question(bank=name, exam=exam, active=True, **{k: v for k, v in q.items() if k != "options"})
        for q in questions
    ]
    # One statement instead of three per question: this runs every time the container starts.
    rows = Question.objects.bulk_create(
        rows,
        update_conflicts=True,
        unique_fields=["question_id"],
        update_fields=[
            f.name for f in Question._meta.concrete_fields if f.name not in ("id", "question_id")
        ],
    )
    # By key: on a table PostgreSQL has no statistics for, joining on the bank took minutes.
    Option.objects.filter(question_id__in=[row.pk for row in rows]).delete()
    options = [Option(question=row, **o) for row, group in zip(rows, drafts) for o in group]
    Option.objects.bulk_create(options)
    # Refresh the statistics now, so the first queries after an import are not slow either.
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE drills_question, drills_option")
