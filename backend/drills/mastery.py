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
    """Return the model's states and history. Recomputed from every answer each time."""
    items = ExerciseItem.objects.filter(exercise__user=user, answered_at__isnull=False)
    if skill_id:
        items = items.filter(question__skill_id=skill_id)
    records = [
        {
            "StudentID": str(user.pk),
            "SkillID": item.question.skill_id,
            "SkillName": item.question.skill_name,
            "SessionID": str(item.exercise_id),
            "ResultID": str(item.pk),
            "QuestionID": item.question.question_id,
            "QuestionSequence": item.position,
            "AnsweredAt": item.answered_at.isoformat(),
            "IsAnswered": True,
            "IsCorrect": item.is_correct,
        }
        for item in items.select_related("question")
    ]
    return estimate(records, DEFAULTS, BY_SKILL)
