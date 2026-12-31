"""Draw questions from the pools and grade answers.

Follows prototype/assets/js/drill_IT/bank.mjs: one option from the pool being asked for,
three from the other one, then shuffled.
"""
import random

from django.db import transaction
from django.utils import timezone

from .models import Exercise, ExerciseItem, Option, Question

MAX_COUNT = 200  # N2 alone has 1,821 questions.
MODES = ("appropriate", "inappropriate", "mixed")
OPPOSITE = {
    Option.Pool.APPROPRIATE: Option.Pool.INAPPROPRIATE,
    Option.Pool.INAPPROPRIATE: Option.Pool.APPROPRIATE,
    Option.Pool.CORRECT: Option.Pool.INCORRECT,
}


class DrillError(Exception):
    """The request cannot be fulfilled as asked."""


class Conflict(DrillError):
    """The exercise is already past the state this action needs."""


def draw_item(question, mode, rng):
    """Return the ExerciseItem fields for one question. Does not save anything."""
    instruction = None
    if question.question_type == Question.Type.STANDARD:
        question_mode, target = "standard", Option.Pool.CORRECT
    else:
        question_mode = rng.choice(MODES[:2]) if mode == "mixed" else mode
        target = Option.Pool(question_mode)
        instruction = rng.choice(question.instructions[question_mode])
    pools = {target: [], OPPOSITE[target]: []}
    for option in question.options.all():
        pools[option.pool].append(option)
    drawn = rng.sample(pools[target], 1) + rng.sample(pools[OPPOSITE[target]], 3)
    rng.shuffle(drawn)
    return {
        "question": question,
        "question_mode": question_mode,
        "question_text": question.question + (instruction or ""),
        "selected_instruction": instruction,
        "explanation": question.explanation,
        "options": [
            {
                "option_id": o.option_id,
                "text": o.text,
                "pool": o.pool,
                "explanation": o.explanation,
                "is_correct": o.pool == target,
            }
            for o in drawn
        ],
    }


@transaction.atomic
def start_exercise(user, exam_id, mode="mixed", chapter=None, count=None, rng=None):
    rng = rng or random.SystemRandom()
    if mode not in MODES:
        raise DrillError("出題方式が不正です")
    questions = Question.objects.filter(exam_id=exam_id, active=True)
    if chapter is not None:
        questions = questions.filter(chapter=chapter)
    ids = list(questions.values_list("pk", flat=True))
    if not ids:
        raise DrillError("条件に合う問題がありません")
    limit = min(len(ids), MAX_COUNT)
    if count is not None and not 1 <= count <= limit:
        raise DrillError(f"問題数は1〜{limit}で指定してください")
    ids = rng.sample(ids, count or limit)
    found = Question.objects.prefetch_related("options").in_bulk(ids)
    chosen = [found[pk] for pk in ids]
    exercise = Exercise.objects.create(user=user, exam_id=exam_id, mode=mode)
    ExerciseItem.objects.bulk_create(
        ExerciseItem(exercise=exercise, position=i, **draw_item(q, mode, rng))
        for i, q in enumerate(chosen, 1)
    )
    return exercise


@transaction.atomic
def answer_item(exercise, position, choice, confidence=None):
    """Grade one answer. The first answer is final."""
    # Lock the exercise first, so an answer cannot slip in while it is being finished.
    exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
    item = exercise.items.get(position=position)
    if exercise.finished_at:
        raise Conflict("この演習は終了しています")
    if item.answered_at:
        raise Conflict("この問題は回答済みです")
    item.choice = choice
    item.confidence = confidence
    item.is_correct = item.options[choice - 1]["is_correct"]
    item.answered_at = timezone.now()
    item.save(update_fields=["choice", "confidence", "is_correct", "answered_at"])
    return item


@transaction.atomic
def finish_exercise(exercise):
    exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
    if not exercise.finished_at:
        exercise.finished_at = timezone.now()
        exercise.save(update_fields=["finished_at"])
    return exercise
