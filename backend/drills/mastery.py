"""Estimate mastery from saved answers with the existing BKT model."""
import json

from django.conf import settings
from sandbox.dashboard.bkt import BKTParameters, estimate

from .models import ExerciseItem

_config = json.loads(
    (settings.REPO_DIR / "sandbox/dashboard/bkt/bkt_parameters.json").read_text()
)
DEFAULTS = BKTParameters(**_config["defaults"])
BY_SKILL = {skill: BKTParameters(**values) for skill, values in _config["bySkill"].items()}


def estimate_mastery(user, skill_id=None):
    """Return the model's states and history, recomputed from every graded answer."""
    items = ExerciseItem.objects.filter(exercise__user=user, is_correct__isnull=False)
    if skill_id:
        items = items.filter(question__skill_id=skill_id)
    # Only the needed columns: loading whole items is most of the cost for a long history.
    rows = items.values_list(
        "pk", "exercise_id", "position", "answered_at", "is_correct",
        "question__question_id", "question__skill_id", "question__skill_name",
    )
    records = [
        {
            "StudentID": str(user.pk),
            "SkillID": skill,
            "SkillName": skill_name,
            "SessionID": str(exercise_id),
            "ResultID": str(pk),
            "QuestionID": question_id,
            "QuestionSequence": position,
            "AnsweredAt": answered_at.isoformat(),
            "IsAnswered": True,
            "IsCorrect": is_correct,
        }
        for pk, exercise_id, position, answered_at, is_correct, question_id, skill, skill_name in rows
    ]
    return estimate(records, DEFAULTS, BY_SKILL)
