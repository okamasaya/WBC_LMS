"""Run exercises: draw questions, save answers, enforce the time limit and grade.

Drawing follows prototype/assets/js/drill_IT/bank.mjs (one option from the pool being asked
for, three from the other one) and prototype/assets/js/actual/examCore.js (mock exams).
"""
import random
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Exam, Exercise, ExerciseItem, Option, Question

MAX_COUNT = 200  # N2 alone has 1,821 questions.
MODES = ("appropriate", "inappropriate", "mixed")
DIFFICULTY_RANGES = {"easy": (1, 3), "hard": (3, 5)}
# Saved on every answer. The other columns hold the whole question and never change.
ANSWER_FIELDS = ("choice", "confidence", "response_time_ms", "answered_at")
OPPOSITE = {
    Option.Pool.APPROPRIATE: Option.Pool.INAPPROPRIATE,
    Option.Pool.INAPPROPRIATE: Option.Pool.APPROPRIATE,
    Option.Pool.CORRECT: Option.Pool.INCORRECT,
}


class DrillError(Exception):
    """The request cannot be fulfilled as asked."""


class Conflict(DrillError):
    """The exercise is not in a state that allows this action."""


def draw_item(question, mode, rng, shuffle=True):
    """Return the ExerciseItem fields for one question. Does not save anything."""
    instruction = position = None
    if question.question_type == Question.Type.STANDARD:
        question_mode, target = "standard", Option.Pool.CORRECT
    else:
        question_mode = rng.choice(MODES[:2]) if mode == "mixed" else mode
        target = Option.Pool(question_mode)
        position = rng.randrange(len(question.instructions[question_mode])) + 1
        instruction = question.instructions[question_mode][position - 1]
        shuffle = True  # Pools have no original order to keep.
    pools = {target: [], OPPOSITE[target]: []}
    for option in question.options.all():
        pools[option.pool].append(option)
    drawn = rng.sample(pools[target], 1) + rng.sample(pools[OPPOSITE[target]], 3)
    if shuffle:
        rng.shuffle(drawn)
    else:
        drawn.sort(key=lambda o: o.option_id)
    return {
        "question": question,
        "question_mode": question_mode,
        "question_text": question.question + (instruction or ""),
        "selected_instruction": instruction,
        "instruction_position": position,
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


def get_exam(exam_id):
    exam = Exam.objects.filter(exam_id=exam_id).first()
    if not exam:
        raise DrillError("試験がありません")
    return exam


def create_exercise(exam, ids, rng, shuffle_options, **fields):
    found = Question.objects.prefetch_related("options").in_bulk(ids)
    exercise = Exercise.objects.create(exam=exam, **fields)
    ExerciseItem.objects.bulk_create(
        ExerciseItem(
            exercise=exercise,
            position=i,
            **draw_item(found[pk], exercise.mode, rng, shuffle_options),
        )
        for i, pk in enumerate(ids, 1)
    )
    return exercise


@transaction.atomic
def start_drill(
    user, exam_id, mode="mixed", category_lv1="", category_lv2="", category_lv3="",
    difficulty="all", count=None, record_confidence=None, rng=None,
):
    """Draw up to count questions that match the conditions."""
    rng = rng or random.SystemRandom()
    exam = get_exam(exam_id)
    settings = exam.drill
    if mode not in MODES:
        raise DrillError("出題方式が不正です")
    if difficulty not in settings["difficulty_modes"]:
        raise DrillError("この試験では選べない難易度です")
    categories = {
        "category_lv1": category_lv1, "category_lv2": category_lv2, "category_lv3": category_lv3,
    }
    if any(categories.values()) and not settings["allow_category_selection"]:
        raise DrillError("この試験では分類を選べません")
    if record_confidence is None:
        record_confidence = settings["record_confidence"]
    elif record_confidence != settings["record_confidence"] and not settings["allow_confidence_toggle"]:
        raise DrillError("この試験では自信度の記録を変更できません")

    questions = exam.questions.filter(active=True, **{k: v for k, v in categories.items() if v})
    if difficulty in DIFFICULTY_RANGES:
        questions = questions.filter(difficulty__range=DIFFICULTY_RANGES[difficulty])
    ids = list(questions.values_list("pk", flat=True))
    if not ids:
        raise DrillError("条件に合う問題がありません")
    if settings["shuffle_questions"]:
        rng.shuffle(ids)
    return create_exercise(
        exam, ids[: min(count or MAX_COUNT, MAX_COUNT)], rng, settings["shuffle_options"],
        user=user, kind=Exercise.Kind.DRILL, mode=mode, difficulty=difficulty,
        record_confidence=record_confidence, **categories,
    )


@transaction.atomic
def start_actual(user, exam_id, rng=None):
    """Draw a mock exam: a fixed number per category, in the configured order."""
    rng = rng or random.SystemRandom()
    exam = get_exam(exam_id)
    settings = exam.actual
    if not settings:
        raise DrillError("この試験には模試の設定がありません")
    available = defaultdict(list)
    for chapter, pk in exam.questions.filter(active=True).values_list("chapter", "pk"):
        available[chapter].append(pk)
    ids = []
    for chapter, count in sorted(settings["counts"].items(), key=lambda pair: int(pair[0])):
        found = available[int(chapter)]
        if len(found) < count:
            raise DrillError(f"分類{chapter}の問題が足りません（{count}問必要、{len(found)}問）")
        ids += rng.sample(found, count) if settings["shuffle_questions_within_category"] else found[:count]
    return create_exercise(
        exam, ids, rng, settings["shuffle_options"],
        user=user, kind=Exercise.Kind.ACTUAL, mode="mixed",
        record_confidence=settings["record_confidence"],
        deadline=timezone.now() + timedelta(minutes=settings["time_limit_minutes"]),
    )


def lock_open_item(exercise, position):
    """Lock the exercise first, so nothing can slip in while it is being finished."""
    exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
    if exercise.finished_at or (exercise.deadline and exercise.deadline <= timezone.now()):
        raise Conflict("この演習は終了しています")
    return exercise, exercise.items.select_related("question").get(position=position)


def grade(item):
    item.is_correct = item.options[item.choice - 1]["is_correct"]


def capped_time(exercise, milliseconds):
    """Displayed time comes from the browser. It cannot exceed the time since the start."""
    elapsed = (timezone.now() - exercise.created_at) / timedelta(milliseconds=1)
    return min(milliseconds, int(elapsed))


def check_confidence(exercise, confidence):
    if confidence is not None and not exercise.record_confidence:
        raise DrillError("この演習では自信度を記録しません")


@transaction.atomic
def answer_item(exercise, position, choice, confidence=None, response_time_ms=0):
    """Grade one drill answer. The first answer is final."""
    exercise, item = lock_open_item(exercise, position)
    if exercise.kind != Exercise.Kind.DRILL:
        raise Conflict("模試の回答は途中保存で送ってください")
    if item.answered_at:
        raise Conflict("この問題は回答済みです")
    check_confidence(exercise, confidence)
    item.choice = choice
    item.confidence = confidence
    item.response_time_ms = capped_time(exercise, response_time_ms)
    item.answered_at = timezone.now()
    grade(item)
    item.save(update_fields=[*ANSWER_FIELDS, "is_correct"])
    return item


@transaction.atomic
def save_progress(exercise, position, changes):
    """Save what may still change while answering. Never reveals whether it is correct."""
    exercise, item = lock_open_item(exercise, position)
    if exercise.kind != Exercise.Kind.ACTUAL and changes.keys() - {"flagged"}:
        raise Conflict("練習の回答は回答の送信で確定してください")
    if "choice" in changes and changes["choice"] != item.choice:
        item.choice = changes["choice"]
        item.answered_at = timezone.now() if item.choice else None
        item.confidence = None  # It belonged to the previous choice.
    if "confidence" in changes:
        check_confidence(exercise, changes["confidence"])
        if changes["confidence"] is not None and item.choice is None:
            raise DrillError("自信度は回答と一緒に送ってください")
        item.confidence = changes["confidence"]
    if "response_time_ms" in changes:
        item.response_time_ms = capped_time(exercise, changes["response_time_ms"])
    if "flagged" in changes:
        item.flagged = changes["flagged"]
    item.save(update_fields=[*ANSWER_FIELDS, "flagged"])
    return item


@transaction.atomic
def save_review(exercise, position, changes):
    """Save the learner's own review, once the explanation has been shown."""
    exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
    item = exercise.items.select_related("question").get(position=position)
    if not is_revealed(exercise, item):
        raise Conflict("解説を表示してから入力してください")
    for name, value in changes.items():
        setattr(item, name, value)
    item.save(update_fields=list(changes))
    return item


def is_revealed(exercise, item):
    return exercise.finished_at is not None or item.is_correct is not None


@transaction.atomic
def finish_exercise(exercise):
    exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
    if exercise.finished_at:
        return exercise
    now = timezone.now()
    exercise.finished_at = min(now, exercise.deadline) if exercise.deadline else now
    exercise.save(update_fields=["finished_at"])
    if exercise.kind == Exercise.Kind.ACTUAL:
        items = list(exercise.items.filter(choice__isnull=False))
        for item in items:
            grade(item)
        ExerciseItem.objects.bulk_update(items, ["is_correct"])
    return exercise


def close_expired(user):
    """Finish mock exams whose time ran out, also when the browser was closed."""
    expired = Exercise.objects.filter(
        user=user, finished_at__isnull=True, deadline__lte=timezone.now()
    )
    for exercise in expired:
        finish_exercise(exercise)
