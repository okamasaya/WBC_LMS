from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from django.contrib.auth import authenticate, login, logout
from django.db.models import Count, Q
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from ninja import Field, NinjaAPI, Query, Schema
from ninja.decorators import decorate_view
from ninja.security import django_auth

from . import services
from .exam_settings import Difficulty, DrillSettings
from .mastery import estimate_mastery
from .models import Exam, Exercise, ExerciseItem, Question
from .results import build_results

# django_auth uses the session cookie and enforces CSRF on every write.
api = NinjaAPI(title="自作LMS API", version="1.0.0", auth=django_auth)


@api.exception_handler(services.Conflict)
def on_conflict(request, exc):
    return api.create_response(request, {"detail": str(exc)}, status=409)


@api.exception_handler(ExerciseItem.DoesNotExist)
def on_missing_item(request, exc):
    return api.create_response(request, {"detail": "問題がありません"}, status=404)


@api.exception_handler(services.DrillError)
def on_drill_error(request, exc):
    return api.create_response(request, {"detail": str(exc)}, status=400)


class Message(Schema):
    detail: str


class LoginIn(Schema):
    username: str
    password: str


class UserOut(Schema):
    username: str


class CategoryOut(Schema):
    category_lv1: str
    category_lv2: str
    category_lv3: str
    skill_id: str
    skill_name: str
    question_count: int
    easy_count: int = Field(description="難易度1〜3の問題数")
    hard_count: int = Field(description="難易度3〜5の問題数")


class ActualOut(Schema):
    time_limit_minutes: float
    question_count: int
    record_confidence: bool


class ExamOut(Schema):
    exam_id: str
    title: str
    exam_type: str
    exam_level: str
    has_polarity: bool = Field(description="適切・不適切の切り替え型を含むか。含むときだけmodeを選ばせる")
    drill: DrillSettings
    actual: ActualOut | None = Field(description="模試がない試験はnull")
    categories: list[CategoryOut] = Field(description="表示順")


class ExerciseIn(Schema):
    exam_id: str
    mode: Literal["appropriate", "inappropriate", "mixed"] = "mixed"
    category_lv1: str = Field("", description="空なら全分類")
    category_lv2: str = ""
    category_lv3: str = ""
    difficulty: Difficulty = "all"
    count: int | None = Field(
        None, ge=1, le=services.MAX_COUNT,
        description="省略すると条件に合う全問（最大200問）。足りないときは、ある分だけ出す",
    )
    record_confidence: bool | None = Field(None, description="省略すると試験の設定に従う")


class ActualIn(Schema):
    exam_id: str


Confidence = Annotated[
    int, Field(ge=1, le=4, description="1=自信がある、2=少し自信がある、3=やや不安、4=直感に近い")
]
Choice = Annotated[int, Field(ge=1, le=4, description="表示順の番号")]
# The upper bound is a mock exam's longest time limit, which also fits the database column.
Milliseconds = Annotated[
    int, Field(ge=0, le=86_400_000, description="この問題を表示していた累計時間。解説を読む時間は除く")
]


class AnswerIn(Schema):
    choice: Choice
    confidence: Confidence | None = None
    response_time_ms: Milliseconds = 0


class ProgressIn(Schema):
    """送った項目だけを変更する。"""

    choice: Choice | None = Field(None, description="模試だけ。nullで未回答に戻す。変えると自信度は消える")
    confidence: Confidence | None = Field(None, description="模試だけ")
    response_time_ms: Milliseconds = Field(0, description="模試だけ")
    flagged: bool = Field(False, description="あとで確認する印。練習でも使える")


class ReviewIn(Schema):
    """送った項目だけを変更する。"""

    understanding: int | None = Field(
        None, ge=0, le=3,
        description="解説の理解度。0=全然分からない、1=まだ少し分からない、2=だいたい理解できた、3=理解できた",
    )
    review_flag: bool = Field(False, description="あとで復習する印")


class GradedOption(Schema):
    text: str
    explanation: str
    pool: str
    is_correct: bool


class SkillMastery(Schema):
    skill_id: str
    skill_name: str
    attempts: int
    correct_count: int
    p_mastery: float = Field(description="習得確率の推定値。仮のパラメータによる値で、校正していない")
    p_next_correct: float = Field(description="同じスキルの次の問題に正解する確率の推定値")
    trend: list[float] = Field(description="初期値から始まる、回答ごとのp_masteryの推移")


class Grade(Schema):
    is_correct: bool | None
    correct_choice: int
    explanation: str
    options: list[GradedOption]


class AnswerOut(Grade):
    mastery: SkillMastery = Field(description="この回答を反映した、この問題のスキルの推定値")


class ItemOut(Schema):
    position: int
    chapter: int
    topic: str
    question_text: str
    is_html: bool = Field(description="trueなら本文、選択肢、解説は<br>と<u>を含むHTML。falseは文字のまま表示する")
    audio_url: str | None = Field(description="聴解の音声。ない問題はnull")
    options: list[str] = Field(description="表示順の選択肢本文")
    choice: int | None
    confidence: int | None
    response_time_ms: int
    flagged: bool
    understanding: int | None
    review_flag: bool
    grade: Grade | None = Field(
        description="正解と解説。練習は回答後、模試は終了後にだけ返す。それまではnull"
    )


class ExerciseSummary(Schema):
    id: UUID
    exam_id: str
    exam_title: str
    kind: Literal["drill", "actual"] = Field(description="drill=練習、actual=模試")
    mode: str
    difficulty: str
    record_confidence: bool
    created_at: datetime
    finished_at: datetime | None = Field(description="nullなら途中。同じ問題から再開できる")
    deadline: datetime | None = Field(description="模試の期限。過ぎるとサーバーが自動で採点する")
    remaining_seconds: float | None = Field(description="応答した時点の残り秒数。画面の時計はこれに合わせる")
    question_count: int
    answered_count: int
    correct_count: int = Field(description="採点済みの正解数。模試では終了まで0")


class ExercisePage(Schema):
    count: int
    items: list[ExerciseSummary]


class SkillScore(Schema):
    skill_id: str
    skill_name: str
    question_count: int
    correct_count: int


class ExerciseOut(ExerciseSummary):
    skill_scores: list[SkillScore] | None = Field(description="分類別の成績。終了までnull")
    items: list[ItemOut]


class ResultsOut(Schema):
    """docs/standard/results.md の形。resultReport.js、resultOutput.js、resultReview.jsにそのまま渡せる。"""

    summary: dict[str, Any]
    records: list[dict[str, Any]]
    questions: list[dict[str, Any]]
    reportBaseText: str
    mainCatStats: dict[str, dict[str, int]]


def grade_out(item):
    return {
        "is_correct": item.is_correct,
        "correct_choice": next(i for i, o in enumerate(item.options, 1) if o["is_correct"]),
        "explanation": item.explanation,
        "options": item.options,
    }


def item_out(exercise, item):
    q = item.question
    return {
        "position": item.position,
        "chapter": q.chapter,
        "topic": q.topic,
        "question_text": item.question_text,
        "is_html": q.is_html,
        "audio_url": static(q.audio) if q.audio else None,
        # Option IDs are left out: their A/I suffixes give the answer away.
        "options": [o["text"] for o in item.options],
        **{
            name: getattr(item, name)
            for name in (
                "choice", "confidence", "response_time_ms", "flagged", "understanding", "review_flag",
            )
        },
        "grade": grade_out(item) if services.is_revealed(exercise, item) else None,
    }


def summary_out(exercise):
    """exercise comes from own_exercises(), which adds the counts."""
    remaining = None
    if exercise.deadline and not exercise.finished_at:
        remaining = max(0, (exercise.deadline - timezone.now()).total_seconds())
    return {
        "exam_title": exercise.exam.title,
        "remaining_seconds": remaining,
        **{
            name: getattr(exercise, name)
            for name in (
                "id", "exam_id", "kind", "mode", "difficulty", "record_confidence", "created_at",
                "finished_at", "deadline", "question_count", "answered_count", "correct_count",
            )
        },
    }


def exercise_out(request, exercise_id):
    exercise = own_exercise(request, exercise_id)
    items = list(exercise.items.select_related("question"))
    scores = {}
    for item in items if exercise.finished_at else []:
        q = item.question
        score = scores.setdefault(
            q.skill_id,
            {"skill_id": q.skill_id, "skill_name": q.skill_name, "question_count": 0, "correct_count": 0},
        )
        score["question_count"] += 1
        score["correct_count"] += item.is_correct is True
    return {
        **summary_out(exercise),
        "skill_scores": list(scores.values()) if exercise.finished_at else None,
        "items": [item_out(exercise, i) for i in items],
    }


def mastery_out(user, skill_id=None):
    result = estimate_mastery(user, skill_id)
    trends = {}
    for row in result["history"]:
        trends.setdefault(row["SkillID"], [row["PBefore"]]).append(row["PAfterLearning"])
    return [
        {
            "skill_id": s["SkillID"],
            "skill_name": s["SkillName"],
            "attempts": s["Attempts"],
            "correct_count": s["CorrectCount"],
            "p_mastery": s["PMastery"],
            "p_next_correct": s["PNextCorrect"],
            "trend": trends[s["SkillID"]],
        }
        for s in result["states"]
    ]


def own_exercises(request):
    services.close_expired(request.user)
    return (
        Exercise.objects.filter(user=request.user)
        .select_related("exam")
        .annotate(
            question_count=Count("items"),
            answered_count=Count("items", filter=Q(items__choice__isnull=False)),
            correct_count=Count("items", filter=Q(items__is_correct=True)),
        )
        .order_by("-created_at")  # Meta.ordering is ignored once counts are added.
    )


def own_exercise(request, exercise_id):
    return get_object_or_404(own_exercises(request), pk=exercise_id)


@api.get("/auth/csrf", auth=None, response=Message, tags=["auth"], summary="CSRF Cookieを受け取る")
@decorate_view(ensure_csrf_cookie)
def csrf(request: HttpRequest):
    return {"detail": "ok"}


@api.post("/auth/login", auth=None, response={200: UserOut, 401: Message, 429: Message}, tags=["auth"], summary="ログイン")
@decorate_view(csrf_protect)
def log_in(request: HttpRequest, data: LoginIn):
    user = authenticate(request, username=data.username, password=data.password)
    if user is None:
        return 401, {"detail": "ユーザー名またはパスワードが違います"}
    login(request, user)
    return 200, user


@api.post("/auth/logout", response=Message, tags=["auth"], summary="ログアウト")
def log_out(request: HttpRequest):
    logout(request)
    return {"detail": "ok"}


@api.get("/exams", response=list[ExamOut], tags=["exams"], summary="出題できる試験、分類、画面の設定")
def exams(request: HttpRequest):
    rows = (
        Question.objects.filter(active=True)
        .values(
            "exam_id", "chapter", "category_lv1", "category_lv2", "category_lv3", "skill_id", "skill_name"
        )
        .annotate(
            question_count=Count("id"),
            easy_count=Count("id", filter=Q(difficulty__range=services.DIFFICULTY_RANGES["easy"])),
            hard_count=Count("id", filter=Q(difficulty__range=services.DIFFICULTY_RANGES["hard"])),
        )
        .order_by("exam_id", "chapter")
    )
    categories = {}
    for row in rows:
        categories.setdefault(row["exam_id"], []).append(row)
    polarity = set(
        Question.objects.filter(active=True, question_type=Question.Type.POLARITY)
        .values_list("exam_id", flat=True)
    )
    return [
        {
            "exam_id": exam.exam_id,
            "title": exam.title,
            "exam_type": exam.exam_type,
            "exam_level": exam.exam_level,
            "has_polarity": exam.exam_id in polarity,
            "drill": exam.drill,
            "actual": exam.actual
            and {**exam.actual, "question_count": sum(exam.actual["counts"].values())},
            "categories": categories[exam.exam_id],
        }
        for exam in Exam.objects.filter(exam_id__in=categories)
    ]


@api.get("/exercises", response=ExercisePage, tags=["exercises"], summary="演習の履歴（新しい順）")
def list_exercises(
    request: HttpRequest,
    finished: bool | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """`finished=false`で、再開できる途中の演習だけを返す。"""
    exercises = own_exercises(request)
    if finished is not None:
        exercises = exercises.filter(finished_at__isnull=not finished)
    return {
        "count": exercises.count(),
        "items": [summary_out(e) for e in exercises[offset : offset + limit]],
    }


@api.post("/exercises", response={201: ExerciseOut, 400: Message}, tags=["exercises"], summary="プールから出題して練習を始める")
def create_exercise(request: HttpRequest, data: ExerciseIn):
    return 201, exercise_out(request, services.start_drill(request.user, **data.dict()).pk)


@api.post("/actual-exercises", response={201: ExerciseOut, 400: Message}, tags=["exercises"], summary="模試を始める")
def create_actual(request: HttpRequest, data: ActualIn):
    return 201, exercise_out(request, services.start_actual(request.user, data.exam_id).pk)


@api.get("/exercises/{uuid:exercise_id}", response=ExerciseOut, tags=["exercises"], summary="演習の状態。再開にも使う")
def get_exercise(request: HttpRequest, exercise_id: UUID):
    return exercise_out(request, exercise_id)


ITEM = "/exercises/{uuid:exercise_id}/items/{int:position}"


@api.post(ITEM + "/answer", response={200: AnswerOut, 400: Message, 409: Message}, tags=["exercises"], summary="練習の回答を確定し、採点結果と解説を受け取る")
def answer(request: HttpRequest, exercise_id: UUID, position: int, data: AnswerIn):
    exercise = own_exercise(request, exercise_id)
    item = services.answer_item(exercise, position, **data.dict())
    [mastery] = mastery_out(request.user, item.question.skill_id)
    return 200, {**grade_out(item), "mastery": mastery}


@api.patch(ITEM + "/progress", response={200: ItemOut, 400: Message, 409: Message}, tags=["exercises"], summary="解答中の途中保存。模試の回答はここへ送る")
def progress(request: HttpRequest, exercise_id: UUID, position: int, data: ProgressIn):
    exercise = own_exercise(request, exercise_id)
    changes = data.dict(exclude_unset=True)
    return 200, item_out(exercise, services.save_progress(exercise, position, changes))


@api.patch(ITEM + "/review", response={200: ItemOut, 409: Message}, tags=["exercises"], summary="解説を読んだ後の理解度と復習の印")
def review(request: HttpRequest, exercise_id: UUID, position: int, data: ReviewIn):
    exercise = own_exercise(request, exercise_id)
    changes = data.dict(exclude_unset=True)
    return 200, item_out(exercise, services.save_review(exercise, position, changes))


@api.post("/exercises/{uuid:exercise_id}/finish", response=ExerciseOut, tags=["exercises"], summary="演習を終える。模試はここで採点する")
def finish(request: HttpRequest, exercise_id: UUID):
    services.finish_exercise(own_exercise(request, exercise_id))
    return exercise_out(request, exercise_id)


@api.get("/exercises/{uuid:exercise_id}/results", response={200: ResultsOut, 409: Message}, tags=["exercises"], summary="レポートとCSVの元になる結果データ")
def results(request: HttpRequest, exercise_id: UUID):
    exercise = own_exercise(request, exercise_id)
    if not exercise.finished_at:
        raise services.Conflict("演習を終えてから取得してください")
    return 200, build_results(exercise)


@api.get("/mastery", response=list[SkillMastery], tags=["mastery"], summary="スキルごとの理解度推定")
def mastery(request: HttpRequest):
    services.close_expired(request.user)
    return mastery_out(request.user)
