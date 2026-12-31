import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand

from drills.models import Exam

IT = settings.REPO_DIR / "prototype/it/GenAI_Passport/data"
IT_BANKS = [IT / "GenAI_pp_1-2-4.json", IT / "polarity_demo_questions.json"]
FIXED_CONFIGS = [
    settings.REPO_DIR / "prototype/language/JLPT_N2/conf_JLPT_N2_LK.json",
    *sorted((settings.BASE_DIR / "drills/content").glob("conf_*.json")),
]


def paths(name, bundled):
    """Files named in an environment variable, or the bundled ones. "none" loads nothing."""
    value = os.environ.get(name, "").strip()
    if value == "none":
        return []
    return [p.strip() for p in value.split(",") if p.strip()] or list(map(str, bundled))


class Command(BaseCommand):
    help = "見本用の準備をまとめて行う。DBの更新、教材の取り込み、管理者の作成。何度実行してもよい"

    def handle(self, **options):
        call_command("migrate", interactive=False, stdout=self.stdout)
        for command, files in (
            ("import_bank", paths("LMS_IT_BANKS", IT_BANKS)),
            ("import_fixed", paths("LMS_FIXED_CONFIGS", FIXED_CONFIGS)),
        ):
            if files:
                call_command(command, *files, stdout=self.stdout)
        # The IT bank format carries no exam name.
        Exam.objects.filter(exam_id="GENAI_PASSPORT", title="GENAI_PASSPORT").update(
            title="生成AIパスポート"
        )
        name = os.environ.get("DEMO_ADMIN_USERNAME")
        password = os.environ.get("DEMO_ADMIN_PASSWORD")
        if name and password and not get_user_model().objects.filter(username=name).exists():
            get_user_model().objects.create_superuser(name, password=password)
            self.stdout.write(f"管理者 {name} を作成しました")
