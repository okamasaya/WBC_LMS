import json
from pathlib import Path

from django.contrib.staticfiles import finders
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from drills.exam_settings import read_config
from drills.importing import save_bank
from drills.models import Exam


def to_question(q, category, chapter):
    """One question in the N2 format: four fixed options, one of them correct."""
    texts = [q[f"option_{i}"] for i in range(1, 5)]
    if len(set(texts)) != 4 or texts.count(q["correct_answer"]) != 1:
        raise CommandError(f"{q['question_id']}: 選択肢か正解が不正です")
    audio = q.get("audio", "")
    if audio and not finders.find(audio):
        raise CommandError(f"{q['question_id']}: 音声 {audio} がありません")
    return {
        "question_id": q["question_id"],
        "question_type": "standard",
        "chapter": chapter,
        "category_lv1": q["category_lv1"],
        "category_lv2": q["category_lv2"],
        "category_lv3": q["category_lv3"],
        "difficulty": q["difficulty"],
        "topic": category["skillName"],
        "question": q["question_text"],
        "explanation": q["explanation"],
        "skill_id": category["skillId"],
        "skill_name": category["skillName"],
        "is_html": True,
        "audio": audio,
        "options": [
            {
                "option_id": f"{q['question_id']}-{i}",
                "text": text,
                "pool": "correct" if text == q["correct_answer"] else "incorrect",
            }
            for i, text in enumerate(texts, 1)
        ],
    }


class Command(BaseCommand):
    help = "N2形式の教材を、設定JSON (schemaVersion 2) から取り込む。再実行すると更新になる"

    def add_arguments(self, parser):
        parser.add_argument("configs", nargs="+", type=Path)

    @transaction.atomic
    def handle(self, configs, **options):
        for path in configs:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
            if config.get("schemaVersion") != 2:
                raise CommandError(f"{path}: schemaVersion 2 だけを取り込めます")
            try:
                drill, actual = read_config(config)
            except ValueError as error:
                raise CommandError(f"{path}: {error}") from error
            categories = {
                (c["categoryLv1"], c["categoryLv2"], c["categoryLv3"]): (c, number)
                for number, c in enumerate(config["categories"], 1)
            }
            questions = []
            for file in config["questionFiles"]:
                for q in json.loads((path.parent / file).read_text(encoding="utf-8-sig")):
                    key = (q["category_lv1"], q["category_lv2"], q["category_lv3"])
                    if key not in categories:
                        raise CommandError(f"{q['question_id']}: 設定にない分類です {key}")
                    questions.append(to_question(q, *categories[key]))
            for chapter, count in (actual["counts"] if actual else {}).items():
                available = sum(q["chapter"] == int(chapter) for q in questions)
                if available < count:
                    raise CommandError(f"{path}: 分類{chapter}は{available}問で、模試の{count}問に足りません")
            exam, _ = Exam.objects.update_or_create(
                exam_id=config["examId"],
                defaults={
                    "title": config.get("examTitle") or config["title"],
                    "exam_type": config.get("examType", ""),
                    "exam_level": config.get("examLevel", ""),
                    "drill": drill,
                    "actual": actual,
                    "source_files": config["questionFiles"],
                },
            )
            save_bank(config["examId"], exam, questions)
            self.stdout.write(f"{config['examId']}: {len(questions)}問")
