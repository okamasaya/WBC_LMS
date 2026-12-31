import json
import os
import random
import shutil
import subprocess
import tempfile
from collections import Counter
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.core.management import CommandError, call_command
from django.test import Client, TestCase
from django.utils import timezone

from .api import AnswerOut, ExamOut, ExerciseOut
from .management.commands.export_samples import OPENAPI, SAMPLES, openapi_text
from .models import Exam, Exercise, Option, Question
from .results import iso
from .services import start_actual, start_drill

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

    def patch(self, path, data):
        return self.client.patch(f"/api/v1{path}", data, content_type="application/json")

    def post(self, path, data=None, client=None):
        return (client or self.client).post(
            f"/api/v1{path}", data or {}, content_type="application/json"
        )


class DrawTests(DrillTestCase):
    def test_pool_ratio_and_instruction_follow_the_mode(self):
        for mode in ("appropriate", "inappropriate"):
            other = {"appropriate": "inappropriate", "inappropriate": "appropriate"}[mode]
            for seed in range(20):
                exercise = start_drill(self.user, EXAM, mode, rng=random.Random(seed))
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
            for item in start_drill(self.user, EXAM, rng=random.Random(seed)).items.all():
                modes.add(item.question_mode)
                positions.add([o["is_correct"] for o in item.options].index(True))
        self.assertEqual(modes, {"appropriate", "inappropriate"})
        self.assertEqual(positions, {0, 1, 2, 3})

    def test_standard_questions_ignore_the_mode(self):
        import_bank(STANDARD)
        exercise = start_drill(self.user, EXAM, "inappropriate")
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
        review = self.patch(f"{url}/items/1/review", {"understanding": 3}).json()
        self.assertEqual((review["understanding"], review["review_flag"]), (3, False))
        self.assertEqual(self.patch(f"{url}/items/2/review", {"understanding": 3}).status_code, 409)
        self.assertEqual(self.patch(f"{url}/items/2/progress", {"choice": 1}).status_code, 409)
        self.assertTrue(self.patch(f"{url}/items/2/progress", {"flagged": True}).json()["flagged"])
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

    def test_history_is_newest_first(self):
        ids = [self.start(count=1)["id"] for _ in range(5)]
        page = self.client.get("/api/v1/exercises?limit=3").json()
        self.assertEqual(page["count"], 5)
        self.assertEqual([e["id"] for e in page["items"]], ids[::-1][:3])

    def test_bad_requests(self):
        for data in ({"category_lv1": "第99章"}, {"difficulty": "easy"}, {"exam_id": "NONE"}):
            response = self.post("/exercises", {"exam_id": EXAM, **data})
            self.assertEqual(response.status_code, 400, data)
        self.assertEqual(self.post("/actual-exercises", {"exam_id": EXAM}).status_code, 400)
        self.assertEqual(self.start(count=200)["question_count"], 5)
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
        exercise = start_drill(self.user, EXAM)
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
        [exam] = [e for e in self.client.get("/api/v1/exams").json() if e["exam_id"] == "JLPT_N2_LK"]
        self.assertEqual(sum(c["question_count"] for c in exam["categories"]), 1821)
        self.assertEqual(exam["actual"]["question_count"], 30)
        self.assertEqual(exam["drill"]["question_counts"], [10, 30, 50])
        self.assertTrue(body["items"][0]["is_html"])
        self.assertIsNone(body["items"][0]["audio_url"])
        source = json.loads((N2.parent / "data/JLPT_N2_LK_Vo.json").read_text())
        stored = Option.objects.filter(question__exam="JLPT_N2_LK", pool="correct")
        correct = dict(stored.values_list("question__question_id", "text"))
        for q in source:
            self.assertEqual(correct[q["question_id"]], q["correct_answer"])

    def test_listening_demos_have_audio(self):
        self.assertEqual(len(LISTENING), 2)
        for exam in ("JLPT_N2_LISTENING_DEMO", "TOEIC_STYLE_LISTENING_DEMO"):
            [item] = self.post("/exercises", {"exam_id": exam}).json()["items"]
            self.assertTrue(item["audio_url"].endswith(".mp3"))
            self.assertIsNotNone(finders.find(item["audio_url"].removeprefix("/static/")))


class ActualTests(DrillTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        call_command("import_fixed", str(N2), stdout=StringIO())

    def start(self):
        body = self.post("/actual-exercises", {"exam_id": "JLPT_N2_LK"}).json()
        self.exercise = Exercise.objects.get(pk=body["id"])
        self.url = f"/exercises/{body['id']}"
        return body

    def choice(self, position, correct):
        options = self.exercise.items.get(position=position).options
        return [o["is_correct"] for o in options].index(correct) + 1

    def test_drawn_by_category_in_order_without_shuffling_options(self):
        body = self.start()
        self.assertEqual(
            list(Counter(i["chapter"] for i in body["items"]).items()),
            list(zip(range(1, 10), [5, 3, 3, 5, 3, 3, 4, 2, 2])),
        )
        self.assertEqual(len({i.question_id for i in self.exercise.items.all()}), 30)
        for item in self.exercise.items.all():
            ids = [o["option_id"] for o in item.options]
            self.assertEqual(ids, sorted(ids))
        self.assertAlmostEqual(body["remaining_seconds"], 2400, delta=5)

    def test_answers_can_change_and_stay_hidden_until_the_end(self):
        self.start()
        item = f"{self.url}/items/1"
        self.patch(f"{item}/progress", {"choice": self.choice(1, False), "confidence": 2})
        changed = self.patch(f"{item}/progress", {"choice": self.choice(1, True)}).json()
        self.assertIsNone(changed["confidence"])
        self.assertIsNone(changed["grade"])
        self.patch(f"{item}/progress", {"flagged": True, "response_time_ms": 86_400_000})
        self.patch(f"{self.url}/items/2/progress", {"choice": self.choice(2, False)})
        self.patch(f"{self.url}/items/3/progress", {"choice": 1})
        self.assertEqual(
            self.patch(f"{self.url}/items/3/progress", {"choice": None}).json()["choice"], None
        )
        self.assertEqual(
            self.patch(f"{self.url}/items/3/progress", {"confidence": 1}).status_code, 400
        )
        self.assertEqual(self.post(f"{item}/answer", {"choice": 1}).status_code, 409)
        self.assertEqual(self.patch(f"{item}/review", {"understanding": 1}).status_code, 409)
        self.assertEqual(self.client.get(f"/api/v1{self.url}/results").status_code, 409)

        resumed = self.client.get(f"/api/v1{self.url}").json()
        self.assertEqual((resumed["answered_count"], resumed["correct_count"]), (2, 0))
        self.assertIsNone(resumed["skill_scores"])
        self.assertTrue(all(i["grade"] is None for i in resumed["items"]))
        self.assertLess(resumed["items"][0]["response_time_ms"], 60_000)
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [])

        done = self.post(f"{self.url}/finish").json()
        self.assertEqual((done["answered_count"], done["correct_count"]), (2, 1))
        self.assertEqual(done["skill_scores"][0]["question_count"], 5)
        self.assertEqual(done["skill_scores"][0]["correct_count"], 1)
        self.assertIsNone(done["items"][2]["grade"]["is_correct"])
        [mastery] = self.client.get("/api/v1/mastery").json()
        self.assertEqual((mastery["attempts"], mastery["correct_count"]), (2, 1))
        self.assertEqual(self.patch(f"{item}/progress", {"choice": 1}).status_code, 409)

    def test_time_limit_is_enforced_without_the_browser(self):
        self.start()
        self.patch(f"{self.url}/items/1/progress", {"choice": self.choice(1, True)})
        deadline = timezone.now() - timedelta(seconds=1)
        Exercise.objects.update(deadline=deadline)
        late = self.patch(f"{self.url}/items/2/progress", {"choice": 1})
        self.assertEqual(late.status_code, 409)
        [row] = self.client.get("/api/v1/exercises?finished=true").json()["items"]
        self.assertEqual(row["correct_count"], 1)
        self.exercise.refresh_from_db()
        self.assertEqual(self.exercise.finished_at, deadline)
        self.assertEqual(self.client.get("/api/v1/exercises?finished=false").json()["count"], 0)

    def test_drill_filters(self):
        body = self.post("/exercises", {
            "exam_id": "JLPT_N2_LK", "category_lv2": "文字", "category_lv3": "表記",
            "difficulty": "hard", "count": 10, "record_confidence": False,
        }).json()
        self.assertEqual(body["question_count"], 10)
        for item in Exercise.objects.get().items.select_related("question"):
            self.assertEqual(item.question.category_lv3, "表記")
            self.assertGreaterEqual(item.question.difficulty, 3)
        answer = f"/exercises/{body['id']}/items/1/answer"
        self.assertEqual(self.post(answer, {"choice": 1, "confidence": 1}).status_code, 400)

    def test_settings_are_enforced(self):
        exam = Exam.objects.get(exam_id="JLPT_N2_LK")
        exam.drill |= {"allow_category_selection": False, "allow_confidence_toggle": False,
                       "shuffle_questions": False, "shuffle_options": False}
        exam.save()
        for data in ({"category_lv2": "文字"}, {"record_confidence": False}):
            response = self.post("/exercises", {"exam_id": exam.exam_id, **data})
            self.assertEqual(response.status_code, 400)
        start_drill(self.user, exam.exam_id, count=3)
        shown = [i.question.question_id for i in Exercise.objects.get().items.all()]
        first = Question.objects.filter(exam=exam).values_list("question_id", flat=True)[:3]
        self.assertEqual(shown, list(first))

    def test_broken_settings_are_rejected(self):
        config = json.loads(N2.read_text())
        config["questionFiles"] = [str(N2.parent / f) for f in config["questionFiles"]]
        for change in (
            lambda c: c["actual"].update(timeLimitMinutes=0),
            lambda c: c["actual"].update(shuffleOptions="yes"),
            lambda c: c["categories"][0].update(actualCount=5000),
            lambda c: c["drill"].update(defaultQuestionCount=11),
            lambda c: c["drill"].update(typo=True),
        ):
            broken = json.loads(json.dumps(config))
            change(broken)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "conf.json"
                path.write_text(json.dumps(broken))
                with self.assertRaises(CommandError):
                    call_command("import_fixed", str(path), stdout=StringIO())


@skipUnless(shutil.which("node"), "node is not installed")
class ResultParityTests(DrillTestCase):
    """The server's result data equals what the existing browser code builds."""

    maxDiff = None

    def compare(self, exercise, metadata):
        """Answer 1 right, 2 wrong, leave the rest, then compare with the JavaScript."""
        items = list(exercise.items.select_related("question"))
        url = f"/exercises/{exercise.pk}"
        for item, correct in zip(items, (True, False)):
            choice = [o["is_correct"] for o in item.options].index(correct) + 1
            data = {"choice": choice, "confidence": 2, "response_time_ms": 1}
            if exercise.kind == "actual":
                response = self.patch(f"{url}/items/{item.position}/progress", data)
            else:
                response = self.post(f"{url}/items/{item.position}/answer", data)
            self.assertEqual(response.status_code, 200)
        exercise.items.filter(position=1).update(response_time_ms=12_350, flagged=True)
        self.post(f"{url}/finish")
        self.patch(f"{url}/items/1/review", {"understanding": 2, "review_flag": True})
        data = self.client.get(f"/api/v1{url}/results").json()

        exercise.refresh_from_db()
        is_it = exercise.exam.exam_type == "IT"
        questions, answers = [], []
        for item in exercise.items.select_related("question"):
            q = item.question
            questions.append({
                "id": q.question_id, "question": item.question_text, "difficulty": q.difficulty,
                "category_lv1": q.category_lv1, "explanation": q.explanation,
                "category_lv2": q.topic if is_it else q.category_lv2, "category_lv3": q.category_lv3,
                "category": f"第{q.chapter}章 > {q.topic}" if is_it
                else f"【{q.category_lv1}】{q.category_lv2} > {q.category_lv3}",
                **({} if is_it else {"correct_answer": q.options.get(pool="correct").text}),
                "skill": {"skillId": q.skill_id, "skillName": q.skill_name},
                "questionType": q.question_type, "questionMode": item.question_mode,
                "questionPrefix": q.question if item.selected_instruction else None,
                "selectedInstruction": item.selected_instruction,
                "instructionPosition": item.instruction_position,
                "bankSource": f"{q.bank}.json", "bankFormat": "it-polarity-pool",
                "bankSchemaVersion": "0.2.0", "chapter": q.chapter, "topic": q.topic,
                "options": [
                    {"optionId": o["option_id"], "text": o["text"], "pool": o["pool"],
                     "rationale": o["explanation"], "isCorrect": o["is_correct"]}
                    for o in item.options
                ],
            })
            answers.append({
                "selected": item.choice and item.choice - 1, "confirmed": item.choice is not None,
                "confidence": item.confidence, "elapsedTimeMs": item.response_time_ms,
                "answeredAt": item.answered_at and iso(item.answered_at),
                "flagged": item.flagged,
            })
        source = data["summary"]["sourceQuestionFiles"]
        run = subprocess.run(
            ["node", str(Path(__file__).with_name("results_parity.mjs"))],
            input=json.dumps({
                "root": str(settings.REPO_DIR), "it": is_it, "data": data,
                "title": exercise.exam.title, "sessionId": data["summary"]["sessionId"],
                "metadata": {**metadata, "useConfidence": True, "sourceQuestionFiles": source},
                "session": {
                    "startedAt": iso(exercise.created_at),
                    "endedAt": iso(exercise.finished_at),
                    "useConfidence": True, "answers": answers,
                    "exercise": {
                        "questions": questions, "examId": exercise.exam_id, "chapter": "all",
                        "requestedMode": exercise.mode, "questionId": "all",
                        "bankSources": data["summary"].get("bankSources", []),
                    },
                },
            }),
            capture_output=True, text=True, check=True, env={**os.environ, "TZ": "Asia/Tokyo"},
        )
        output = json.loads(run.stdout)
        expected = output["data"]
        # Set by the server or by the learner afterwards. IT exams had no skills in the browser.
        ignore = {"sessionId", "resultId", "studentId", "understandingLevel", "understandingLabel", "reviewFlag"}
        if is_it:
            ignore |= {"skillId", "skillName"}

        def strip(row):
            return {k: v for k, v in row.items() if k not in ignore}

        self.assertEqual(strip(data["summary"]), strip(expected["summary"]))
        self.assertEqual(list(map(strip, data["records"])), list(map(strip, expected["records"])))
        self.assertEqual(
            {k: set(v) for k, v in zip("sr", (data["summary"], data["records"][0]))},
            {k: set(v) for k, v in zip("sr", (expected["summary"], expected["records"][0]))},
        )
        self.assertEqual(data["mainCatStats"], expected["mainCatStats"])

        def without_date(text):
            return [line for line in text.split("\n") if not line.startswith("実施日時")]

        self.assertEqual(without_date(data["reportBaseText"]), without_date(expected["reportBaseText"]))
        self.assertEqual(data["records"][0]["understandingLabel"], "だいたい理解できた")
        self.assertEqual(data["records"][0]["answerTimeSec"], 12.3)
        for file in output["files"]:
            self.assertIn(data["summary"]["sessionId"], file)

    def test_it_exam(self):
        self.compare(start_drill(self.user, EXAM), {})

    def test_n2_mock_exam(self):
        call_command("import_fixed", str(N2), stdout=StringIO())
        self.compare(start_actual(self.user, "JLPT_N2_LK"), {
            "examId": "JLPT_N2_LK", "examType": "JLPT", "examLevel": "N2",
            "examTitle": "JLPT N2 言語知識", "mode": "Actual",
        })


class MasteryTests(DrillTestCase):
    def answer(self, position, correct):
        item = self.exercise.items.get(position=position)
        choice = [o["is_correct"] for o in item.options].index(correct) + 1
        url = f"/exercises/{self.exercise.id}/items/{position}/answer"
        return self.post(url, {"choice": choice}).json()["mastery"]

    def test_mastery_moves_with_each_answer_and_carries_over(self):
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [])
        self.exercise = start_drill(self.user, EXAM, category_lv1="第1章")
        first = self.answer(1, True)
        # Worked by hand: .2*.9/(.2*.9+.8*.25) = .473684, then + (1-.473684)*.1
        self.assertAlmostEqual(first["p_mastery"], 0.5263158, places=6)
        self.assertEqual(first["skill_name"], "第1章")

        self.exercise = start_drill(self.user, EXAM, category_lv1="第1章")
        second = self.answer(1, False)
        self.assertLess(second["p_mastery"], first["p_mastery"])
        self.assertEqual((second["attempts"], second["correct_count"]), (2, 1))
        self.assertEqual(second["trend"][:2], [0.2, first["p_mastery"]])
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [second])

    def test_mastery_is_separate_for_each_learner(self):
        self.exercise = start_drill(self.user, EXAM, category_lv1="第1章")
        self.answer(1, True)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get("/api/v1/mastery").json(), [])


class SpecTests(TestCase):
    """What the screens are built against. Refresh with: manage.py export_samples"""

    def test_openapi_file_is_current(self):
        self.assertEqual(OPENAPI.read_text(), openapi_text())

    def test_samples_match_the_current_api(self):
        samples = json.loads(SAMPLES.read_text())
        for exam in samples["exams"]:
            ExamOut.model_validate(exam)
        drill, actual = samples["drill"], samples["actual"]
        for exercise in (drill["start"], actual["start"], actual["finished"]):
            self.assertEqual(set(exercise), set(ExerciseOut.model_fields))
            ExerciseOut.model_validate(exercise)
        for grade in drill["grades"]:
            AnswerOut.model_validate({**grade, "mastery": drill["mastery"]["1"]})
        self.assertEqual(len(drill["mastery"]), 2 + 4 + 8)
