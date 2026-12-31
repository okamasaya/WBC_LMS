import json
import random
from itertools import product
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.test import Client

from drills.api import api
from drills.services import start_actual, start_drill

OPENAPI = settings.BASE_DIR / "openapi.json"
SAMPLES = settings.BASE_DIR / "drills/static/check/samples.json"


def openapi_text():
    schema = api.get_openapi_schema(path_prefix="/api/v1/")
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


class Command(BaseCommand):
    help = "openapi.jsonと、画面の動作確認に使う応答の見本を書き出す。先にsetup_demoが必要。DBには何も残さない"

    def handle(self, **options):
        OPENAPI.write_text(openapi_text())
        with transaction.atomic():
            samples = self.record()
            transaction.set_rollback(True)
        SAMPLES.write_text(json.dumps(samples, ensure_ascii=False, indent=1) + "\n")
        for path in (OPENAPI, SAMPLES):
            self.stdout.write(str(Path(path).relative_to(settings.REPO_DIR)))

    def record(self):
        """Record real responses. The drill's mastery is recorded for every right/wrong pattern."""
        users = get_user_model().objects
        mastery = {}
        for number, pattern in enumerate(product("10", repeat=3)):
            user = users.create_user(f"sample-{number}")
            client = Client(SERVER_NAME="localhost")
            client.force_login(user)

            def call(method, path, data=None):
                response = getattr(client, method)(
                    f"/api/v1{path}", data, content_type="application/json"
                )
                assert response.status_code == 200, response.content
                return response.json()

            exercise = start_drill(
                user, "GENAI_PASSPORT", category_lv1="第1章", count=3, rng=random.Random(2)
            )
            url = f"/exercises/{exercise.pk}"
            start = call("get", url)
            grades = []
            for item, right in zip(exercise.items.all(), pattern):
                choice = [o["is_correct"] for o in item.options].index(right == "1") + 1
                answer = call("post", f"{url}/items/{item.position}/answer", {
                    "choice": choice, "confidence": 2, "response_time_ms": 0,
                })
                mastery["".join(pattern[: item.position])] = answer.pop("mastery")
                grades.append(answer)
            call("post", f"{url}/finish")
            results = call("get", f"{url}/results")

        mock = start_actual(user, "JLPT_N2_LK", rng=random.Random(1))
        url = f"/exercises/{mock.pk}"
        return {
            "exams": call("get", "/exams"),
            "drill": {"start": start, "grades": grades, "mastery": mastery, "results": results},
            "actual": {"start": call("get", url), "finished": call("post", f"{url}/finish")},
        }
