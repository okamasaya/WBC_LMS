import importlib.util
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from drills.models import Option, Question


def load_validator():
    """Reuse the authoring checks, so a file that passes there also imports here."""
    path = settings.BASE_DIR.parent / "scripts" / "validate-it-bank.py"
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
            self.import_bank(path.stem, validator.load_json(path))
            self.stdout.write(f"{path.name}: {result['questions']}問 / {result['options']}候補")

    def import_bank(self, name, bank):
        ids = [q["question_id"] for q in bank["questions"]]
        clash = Question.objects.filter(question_id__in=ids).exclude(bank=name).first()
        if clash:
            raise CommandError(f"{clash.question_id} は別の教材 {clash.bank} にあります")
        # Questions dropped from the file stay for old results but are no longer drawn.
        Question.objects.filter(bank=name).exclude(question_id__in=ids).update(active=False)
        for q in bank["questions"]:
            question, _ = Question.objects.update_or_create(
                question_id=q["question_id"],
                defaults={
                    "bank": name,
                    "exam_id": bank["exam_id"],
                    "question_type": q["question_type"],
                    "chapter": q["chapter"],
                    "topic": q["topic"],
                    "question": q["question"],
                    "instructions": q.get("instructions", {}),
                    "explanation": q["explanation"],
                    "active": True,
                },
            )
            question.options.all().delete()
            Option.objects.bulk_create(
                Option(question=question, pool=pool, **option)
                for pool, options in q["pools"].items()
                for option in options
            )
