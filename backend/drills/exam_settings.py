"""Exam settings from the schemaVersion 2 configuration JSON.

Same rules as prototype/assets/js/shared/examConfig.js and actual/examCore.js.
Raises ValueError (pydantic's error is one) on anything invalid.
"""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Difficulty = Literal["all", "easy", "hard"]
QuestionCount = Annotated[int, Field(ge=1)] | Literal["all"]


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class DrillSettings(Settings):
    question_counts: list[QuestionCount] = Field(["all"], description="画面で選べる問題数")
    default_question_count: QuestionCount = "all"
    difficulty_modes: list[Difficulty] = Field(["all"], description="easyは難易度1〜3、hardは3〜5")
    default_difficulty_mode: Difficulty = "all"
    allow_category_selection: bool = True
    record_confidence: bool = Field(True, description="自信度を記録するかの初期値")
    allow_confidence_toggle: bool = Field(True, description="falseならrecord_confidenceで固定")
    shuffle_questions: bool = True
    shuffle_options: bool = True

    @model_validator(mode="after")
    def check(self):
        for values, default in (
            (self.question_counts, self.default_question_count),
            (self.difficulty_modes, self.default_difficulty_mode),
        ):
            if len(set(values)) != len(values) or default not in values:
                raise ValueError("選択肢が重複しているか、初期値が選択肢にありません")
        return self


class ActualSettings(Settings):
    time_limit_minutes: float = Field(gt=0, le=1440)
    record_confidence: bool
    shuffle_questions_within_category: bool
    shuffle_options: bool
    counts: dict[str, Annotated[int, Field(ge=0)]] = Field(description="分類の番号ごとの出題数")

    @model_validator(mode="after")
    def check(self):
        if not sum(self.counts.values()):
            raise ValueError("模試には1問以上必要です")
        return self


def snake(values):
    return {re.sub("([A-Z])", r"_\1", k).lower(): v for k, v in values.items()}


def read_config(config):
    """Return (drill, actual) as plain dicts. actual is None when the exam has no mock exam."""
    categories = config["categories"]
    keys = [(c["categoryLv1"], c["categoryLv2"], c["categoryLv3"]) for c in categories]
    if len(set(keys)) != len(keys):
        raise ValueError("分類が重複しています")
    drill = DrillSettings(**snake(config.get("drill", {}))).model_dump()
    if "actual" not in config:
        return drill, None
    counts = {str(i): c["actualCount"] for i, c in enumerate(categories, 1)}
    return drill, ActualSettings(**snake(config["actual"]), counts=counts).model_dump()
