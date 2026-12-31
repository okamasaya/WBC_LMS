import json
import os
import random
import tempfile
from collections import Counter
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.core.management import CommandError, call_command
from django.test import Client, TestCase

from .models import Exercise, Option, Question
from .services import start_exercise

DATA = settings.REPO_DIR / "prototype/it/GenAI_Passport/data"
DEMO = DATA / "polarity_demo_questions.json"
STANDARD = DATA / "GenAI_pp_1-2-4.json"
EXAM = "GENAI_PASSPORT"
N2 = settings.REPO_DIR / "prototype/language/JLPT_N2/conf_JLPT_N2_LK.json"
LISTENING = sorted((settings.BASE_DIR / "drills/content").glob("conf_*.json"))


def import_bank(*paths):
    call_command("import_bank", *map(str, paths), stdout=StringIO())


class DrillTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        import_bank(DEMO)
        cls.user = get_user_model().objects.create_user("learner", password="pw-for-tests")

    def setUp(self):
        self.client.force_login(self.user)

    def post(self, path, data=None, client=None):
        return (client or self.client).post(
            f"/api/v1{path}", data or {}, content_type="application/json"
        )


class DrawTests(DrillTestCase):
    def test_pool_ratio_and_instruction_follow_the_mode(self):
        for mode in ("appropriate", "inappropriate"):
            other = {"appropriate": "inappropriate", "inappropriate": "appropriate"}[mode]
            for seed in range(20):
                exercise = start_exercise(self.user, EXAM, mode, rng=random.Random(seed))
                for item in exercise.items.select_related("question"):
                    self.assertEqual(
                        Counter(o["pool"] for o in item.options), {mode: 1, other: 3}
                    )
                    self.assertEqual(len({o["option_id"] for o in item.options}), 4)
                    [correct] = [o for o in item.options if o["is_correct"]]
                    self.assertEqual(correct["pool"], mode)
                    self.assertIn(item.selected_instruction, item.question.instructions[mode])
                    self.assertTrue(item.question_text.endswith(item.selected_instruction))

    def test_mixed_uses_both_modes_and_every_position(self):
        modes, positions = set(), set()
        for seed in range(20):
            for item in start_exercise(self.user, EXAM, rng=random.Random(seed)).items.all():
                modes.add(item.question_mode)
                positions.add([o["is_correct"] for o in item.options].index(True))
        self.assertEqual(modes, {"appropriate", "inappropriate"})
        self.assertEqual(positions, {0, 1, 2, 3})

    def test_standard_questions_ignore_the_mode(self):
        import_bank(STANDARD)
        exercise = start_exercise(self.user, EXAM, "inappropriate")
        self.assertEqual(exercise.items.count(), 64)
        for item in exercise.items.filter(question__question_type="standard"):
            self.assertEqual(item.question_mode, "standard")
            self.assertEqual(
                Counter(o["pool"] for o in item.options), {"correct": 1, "incorrect": 3}
            )


class SetupDemoTests(TestCase):
    def test_can_run_twice(self):
        env = {"DEMO_ADMIN_USERNAME": "boss", "DEMO_ADMIN_PASSWORD": "pw-for-tests"}
        with patch.dict(os.environ, env):
            for _ in range(2):
                call_command("setup_demo", stdout=StringIO())
        self.assertTrue(get_user_model().objects.get(username="boss").check_password("pw-for-tests"))
        self.assertEqual(Question.objects.filter(active=True).count(), 59 + 5 + 1821 + 2)

    def test_content_can_be_chosen_per_environment(self):
        with patch.dict(os.environ, {"LMS_IT_BANKS": str(DEMO), "LMS_FIXED_CONFIGS": "none"}):
            call_command("setup_demo", stdout=StringIO())
        self.assertEqual(Question.objects.count(), 5)


class ApiTests(DrillTestCase):
    def start(self, **data):
        response = self.post("/exercises", {"exam_id": EXAM, **data})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_answers_are_hidden_until_answered(self):
        body = self.start()
        for item in body["items"]:
            self.assertIsNone(item["grade"])
        stored = Exercise.objects.get().items.all()
        raw = json.dumps(body, ensure_ascii=False)
        for item in stored:
            self.assertNotIn(item.explanation, raw)
            for option in item.options:
                self.assertNotIn(option["option_id"], raw)
                self.assertNotIn(option["explanation"], raw)

    def test_full_run(self):
        body = self.start(count=3)
        items = list(Exercise.objects.get().items.all())
        right = [o["is_correct"] for o in items[0].options].index(True) + 1
        url = f"/exercises/{body['id']}"
        grade = self.post(f"{url}/items/1/answer", {"choice": right, "confidence": 4}).json()
        self.assertTrue(grade["is_correct"])
        wrong = [o["is_correct"] for o in items[1].options].index(False) + 1
        grade = self.post(f"{url}/items/2/answer", {"choice": wrong}).json()
        self.assertFalse(grade["is_correct"])
        self.assertNotEqual(grade["correct_choice"], wrong)

        again = self.client.get(f"/api/v1{url}").json()
        self.assertEqual(
            [i["options"] for i in again["items"]], [i["options"] for i in body["items"]]
        )
        self.assertIsNone(again["items"][2]["grade"])

        self.assertEqual(self.post(f"{url}/items/1/answer", {"choice": 1}).status_code, 409)
        done = self.post(f"{url}/finish").json()
        self.assertEqual(
            (done["question_count"], done["answered_count"], done["correct_count"]), (3, 2, 1)
        )
        self.assertIsNone(done["items"][2]["grade"]["is_correct"])
        self.assertEqual(self.post(f"{url}/items/3/answer", {"choice": 1}).status_code, 409)

    def test_bad_requests(self):
        for data in ({"count": 6}, {"chapter": 99}, {"exam_id": "NONE"}):
            response = self.post("/exercises", {"exam_id": EXAM, **data})
            self.assertEqual(response.status_code, 400, data)
        url = f"/exercises/{self.start()['id']}/items"
        self.assertEqual(self.post(f"{url}/1/answer", {"choice": 5}).status_code, 422)
        self.assertEqual(self.post(f"{url}/9/answer", {"choice": 1}).status_code, 404)

    def test_other_users_cannot_see_an_exercise(self):
        url = f"/exercises/{self.start()['id']}"
        other = Client()
        self.assertEqual(other.get(f"/api/v1{url}").status_code, 401)
        other.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(other.get(f"/api/v1{url}").status_code, 404)
        self.assertEqual(
            self.post(f"{url}/items/1/answer", {"choice": 1}, other).status_code, 404
        )

    def test_login_needs_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        data = {"username": "learner", "password": "pw-for-tests"}
        self.assertEqual(self.post("/auth/login", data, client).status_code, 403)
        client.get("/api/v1/auth/csrf")
        headers = {"X-CSRFToken": client.cookies["csrftoken"].value}

        def send(path, body):
            return client.post(
                f"/api/v1{path}", body, content_type="application/json", headers=headers
            )

        self.assertEqual(send("/auth/login", {**data, "password": "x"}).status_code, 401)
        self.assertEqual(send("/auth/login", data).json(), {"username": "learner"})
        self.assertEqual(client.get("/api/v1/exams").status_code, 200)

    def test_repeated_login_failures_lock_the_username(self):
        client = Client()
        data = {"username": "learner", "password": "wrong"}
        for _ in range(9):
            self.assertEqual(self.post("/auth/login", data, client).status_code, 401)
        self.assertEqual(self.post("/auth/login", data, client).status_code, 429)
        data["password"] = "pw-for-tests"
        self.assertEqual(self.post("/auth/login", data, client).status_code, 429)

    def test_health_check_ignores_host(self):
        response = self.client.get("/healthz", headers={"host": "10.0.0.1"})
        self.assertEqual(response.status_code, 200)


class ImportTests(DrillTestCase):
    def reimport(self, change, name=DEMO.name):
        bank = json.loads(DEMO.read_text())
        change(bank)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_text(json.dumps(bank))
            import_bank(path)

    def test_reimport_updates_without_touching_history(self):
        exercise = start_exercise(self.user, EXAM)
        before = list(exercise.items.values())

        def change(bank):
            bank["questions"].pop()
            bank["questions"][0]["pools"]["appropriate"][0]["text"] = "変更後の本文"

        self.reimport(change)
        self.assertEqual(list(exercise.items.values()), before)
        self.assertEqual(Question.objects.filter(active=True).count(), 4)
        self.assertEqual(Question.objects.count(), 5)
        self.assertTrue(Option.objects.filter(text="変更後の本文").exists())

    def test_invalid_bank_changes_nothing(self):
        def too_few(bank):
            bank["questions"][0]["pools"]["inappropriate"] = []

        with self.assertRaises(CommandError):
            self.reimport(too_few)
        with self.assertRaises(CommandError):
            self.reimport(lambda bank: None, name="another.json")
        self.assertEqual(Option.objects.count(), 40)


class FixedBankTests(DrillTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        call_command("import_fixed", str(N2), *map(str, LISTENING), stdout=StringIO())

    def test_n2_questions(self):
        self.assertEqual(Question.objects.filter(exam_id="JLPT_N2_LK").count(), 393 + 729 + 699)
        body = self.post("/exercises", {"exam_id": "JLPT_N2_LK"}).json()
        self.assertEqual(body["question_count"], 200)
        self.assertTrue(body["items"][0]["is_html"])
        self.assertIsNone(body["items"][0]["audio_url"])
        source = json.loads((N2.parent / "data/JLPT_N2_LK_Vo.json").read_text())
        for q in source:
            option = Option.objects.get(question__question_id=q["question_id"], pool="correct")
            self.assertEqual(option.text, q["correct_answer"])

    def test_listening_demos_have_audio(self):
        self.assertEqual(len(LISTENING), 2)
        for exam in ("JLPT_N2_LISTENING_DEMO", "TOEIC_STYLE_LISTENING_DEMO"):
            [item] = self.post("/exercises", {"exam_id": exam}).json()["items"]
            self.assertTrue(item["audio_url"].endswith(".mp3"))
            self.assertIsNotNone(finders.find(item["audio_url"].removeprefix("/static/")))


class MasteryTests(DrillTestCase):
    def answer(self, position, correct):
        item = self.exercise.items.get(position=position)
        choice = [o["is_correct"] for o in item.options].index(correct) + 1
        url = f"/exercises/{self.exercise.id}/items/{position}/answer"
        return self.post(url, {"choice": choice}).json()["mastery"]

    def test_mastery_moves_with_each_answer_and_carries_over(self):
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [])
        self.exercise = start_exercise(self.user, EXAM, chapter=1)
        first = self.answer(1, True)
        # Worked by hand: .2*.9/(.2*.9+.8*.25) = .473684, then + (1-.473684)*.1
        self.assertAlmostEqual(first["p_mastery"], 0.5263158, places=6)
        self.assertEqual(first["skill_name"], "第1章")

        self.exercise = start_exercise(self.user, EXAM, chapter=1)
        second = self.answer(1, False)
        self.assertLess(second["p_mastery"], first["p_mastery"])
        self.assertEqual((second["attempts"], second["correct_count"]), (2, 1))
        self.assertEqual(second["trend"][:2], [0.2, first["p_mastery"]])
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [second])

    def test_mastery_is_separate_for_each_learner(self):
        self.exercise = start_exercise(self.user, EXAM, chapter=1)
        self.answer(1, True)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [])
