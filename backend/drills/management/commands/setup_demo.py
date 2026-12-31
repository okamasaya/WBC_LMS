import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand

IT = settings.REPO_DIR / "prototype/it/GenAI_Passport/data"
N2 = settings.REPO_DIR / "prototype/language/JLPT_N2/conf_JLPT_N2_LK.json"
LISTENING = settings.BASE_DIR / "drills/content"


class Command(BaseCommand):
    help = "見本用の準備をまとめて行う。DBの更新、教材の取り込み、管理者の作成。何度実行してもよい"

    def handle(self, **options):
        call_command("migrate", interactive=False, stdout=self.stdout)
        call_command(
            "import_bank",
            str(IT / "GenAI_pp_1-2-4.json"),
            str(IT / "polarity_demo_questions.json"),
            stdout=self.stdout,
        )
        call_command(
            "import_fixed", str(N2), *map(str, sorted(LISTENING.glob("conf_*.json"))), stdout=self.stdout
        )
        name = os.environ.get("DEMO_ADMIN_USERNAME")
        password = os.environ.get("DEMO_ADMIN_PASSWORD")
        if name and password and not get_user_model().objects.filter(username=name).exists():
            get_user_model().objects.create_superuser(name, password=password)
            self.stdout.write(f"管理者 {name} を作成しました")
