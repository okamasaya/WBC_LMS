import importlib.util
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from drills.importing import save_bank


def load_validator():
    """Reuse the authoring checks, so a file that passes there also imports here."""
    path = settings.REPO_DIR / "scripts" / "validate-it-bank.py"
    spec = importlib.util.spec_from_file_location("validate_it_bank", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Command(BaseCommand):
    help = "教材JSON (it-polarity-pool v0.2.0) を取り込む。同じファイル名の再取り込みは更新になる"

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+", type=Path)

    @transaction.atomic
    def handle(self, files, **options):
        validator = load_validator()
        for path in files:
            try:
                result = validator.validate_files([path])
            except ValueError as error:
                raise CommandError(str(error)) from error
            if result["versions"] != ["0.2.0"]:
                raise CommandError(f"{path}: schema_version 0.2.0 だけを取り込めます")
            bank = validator.load_json(path)
            save_bank(path.stem, bank["exam_id"], [self.to_question(bank, q) for q in bank["questions"]])
            self.stdout.write(f"{path.name}: {result['questions']}問 / {result['options']}候補")

    def to_question(self, bank, q):
        # These banks define no skills, so mastery is tracked per chapter.
        return {
            "question_id": q["question_id"],
            "question_type": q["question_type"],
            "chapter": q["chapter"],
            "topic": q["topic"],
            "question": q["question"],
            "instructions": q.get("instructions", {}),
            "explanation": q["explanation"],
            "skill_id": f"{bank['exam_id']}_CH{q['chapter']:02}",
            "skill_name": f"第{q['chapter']}章",
            "options": [
                {**option, "pool": pool} for pool, group in q["pools"].items() for option in group
            ],
        }
