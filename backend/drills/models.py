import uuid

from django.conf import settings
from django.db import models


class Question(models.Model):
    class Type(models.TextChoices):
        POLARITY = "polarity", "切り替え型"
        STANDARD = "standard", "通常4択"

    question_id = models.CharField(max_length=100, unique=True)
    bank = models.CharField("教材", max_length=100, db_index=True)
    exam_id = models.CharField(max_length=100, db_index=True)
    question_type = models.CharField(max_length=10, choices=Type)
    chapter = models.PositiveIntegerField()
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
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    exam_id = models.CharField(max_length=100)
    mode = models.CharField(max_length=13)
    created_at = models.DateTimeField(auto_now_add=True)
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
    explanation = models.TextField()
    # Four entries in display order: option_id, text, pool, explanation, is_correct.
    options = models.JSONField()
    choice = models.PositiveSmallIntegerField(null=True, blank=True)
    confidence = models.PositiveSmallIntegerField(null=True, blank=True)
    is_correct = models.BooleanField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["exercise", "position"], name="unique_item_position")
        ]
