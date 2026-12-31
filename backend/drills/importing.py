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
    options, keys = [], []
    for fields in questions:
        fields = dict(fields)
        drafts = fields.pop("options")
        question, _ = Question.objects.update_or_create(
            question_id=fields.pop("question_id"),
            defaults={"bank": name, "exam": exam, "active": True, **fields},
        )
        keys.append(question.pk)
        options += [Option(question=question, **draft) for draft in drafts]
    # By key: on a table PostgreSQL has no statistics for, joining on the bank took minutes.
    Option.objects.filter(question_id__in=keys).delete()
    Option.objects.bulk_create(options)
    # Refresh the statistics now, so the first queries after an import are not slow either.
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE drills_question, drills_option")
