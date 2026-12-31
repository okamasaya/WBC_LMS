import uuid

from django.conf import settings
from django.db import models


class Exam(models.Model):
    """One exam and the settings its screens and mock exam run with."""

    exam_id = models.CharField(max_length=100, unique=True)
    title = models.CharField("試験名", max_length=200)
    exam_type = models.CharField(max_length=50, blank=True)
    exam_level = models.CharField(max_length=50, blank=True)
    # Validated by exam_settings.py when a bank is imported.
    drill = models.JSONField("練習の設定", default=dict, blank=True)
    actual = models.JSONField("模試の設定", null=True, blank=True)
    source_files = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["exam_id"]

    def __str__(self):
        return self.title


class Question(models.Model):
    class Type(models.TextChoices):
        POLARITY = "polarity", "切り替え型"
        STANDARD = "standard", "通常4択"

    question_id = models.CharField(max_length=100, unique=True)
    bank = models.CharField("教材", max_length=100, db_index=True)
    exam = models.ForeignKey(
        Exam, on_delete=models.CASCADE, to_field="exam_id", related_name="questions"
    )
    question_type = models.CharField(max_length=10, choices=Type)
    chapter = models.PositiveIntegerField("章または分類の番号")
    category_lv1 = models.CharField(max_length=100)
    category_lv2 = models.CharField(max_length=100, blank=True)
    category_lv3 = models.CharField(max_length=100, blank=True)
    difficulty = models.PositiveSmallIntegerField("難易度1〜5", null=True, blank=True)
    topic = models.CharField(max_length=200)
    question = models.TextField("問題文")
    instructions = models.JSONField("末尾表現", default=dict, blank=True)
    explanation = models.TextField("共通解説")
    # What learners' mastery is tracked by. One BKT chain per skill.
    skill_id = models.CharField(max_length=100, db_index=True, default="")
    skill_name = models.CharField("スキル", max_length=200, default="")
    # N2 texts contain <br> and <u>; the IT banks are plain text and may contain a literal "<".
    is_html = models.BooleanField("本文はHTML", default=False)
    audio = models.CharField("音声ファイル", max_length=200, blank=True)
    active = models.BooleanField("出題する", default=True)

    class Meta:
        ordering = ["question_id"]

    def __str__(self):
        return f"{self.question_id} {self.topic}"


class Option(models.Model):
    class Pool(models.TextChoices):
        APPROPRIATE = "appropriate", "適切"
        INAPPROPRIATE = "inappropriate", "不適切"
        CORRECT = "correct", "正解"
        INCORRECT = "incorrect", "不正解"

    option_id = models.CharField(max_length=100, unique=True)
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    pool = models.CharField("プール", max_length=13, choices=Pool)
    text = models.TextField("本文")
    explanation = models.TextField("理由", blank=True)

    class Meta:
        ordering = ["option_id"]

    def __str__(self):
        return self.option_id


class Exercise(models.Model):
    """One learner's run through a fixed set of drawn questions."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    class Kind(models.TextChoices):
        DRILL = "drill", "練習"
        ACTUAL = "actual", "模試"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, to_field="exam_id")
    kind = models.CharField("種類", max_length=6, choices=Kind)
    mode = models.CharField(max_length=13)
    # What the learner asked for. Empty means everything.
    category_lv1 = models.CharField(max_length=100, blank=True)
    category_lv2 = models.CharField(max_length=100, blank=True)
    category_lv3 = models.CharField(max_length=100, blank=True)
    difficulty = models.CharField(max_length=4, default="all")
    record_confidence = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ExerciseItem(models.Model):
    """What was actually shown. Copied, so later edits to a question do not change history."""

    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveIntegerField()
    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    question_mode = models.CharField(max_length=13)
    question_text = models.TextField()
    selected_instruction = models.TextField(null=True, blank=True)
    instruction_position = models.PositiveSmallIntegerField(null=True, blank=True)
    explanation = models.TextField()
    # Four entries in display order: option_id, text, pool, explanation, is_correct.
    options = models.JSONField()
    choice = models.PositiveSmallIntegerField(null=True, blank=True)
    confidence = models.PositiveSmallIntegerField(null=True, blank=True)
    # Stays empty until graded: on answering in a drill, at the end in a mock exam.
    is_correct = models.BooleanField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    # Reported by the screen: total time the question was displayed.
    response_time_ms = models.PositiveIntegerField(default=0)
    flagged = models.BooleanField("解答中の確認フラグ", default=False)
    # Entered after reading the explanation: 0 (not at all) to 3 (understood).
    understanding = models.PositiveSmallIntegerField(null=True, blank=True)
    review_flag = models.BooleanField("要復習", default=False)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["exercise", "position"], name="unique_item_position")
        ]
