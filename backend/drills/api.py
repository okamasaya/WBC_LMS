from datetime import datetime
from typing import Literal
from uuid import UUID

from django.contrib.auth import authenticate, login, logout
from django.db.models import Count
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.templatetags.static import static
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from ninja import Field, NinjaAPI, Schema
from ninja.decorators import decorate_view
from ninja.security import django_auth

from . import services
from .mastery import estimate_mastery
from .models import Exercise, Question

# django_auth uses the session cookie and enforces CSRF on every write.
api = NinjaAPI(title="自作LMS API", version="1.0.0", auth=django_auth)


@api.exception_handler(services.Conflict)
def on_conflict(request, exc):
    return api.create_response(request, {"detail": str(exc)}, status=409)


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


class ExamOut(Schema):
    exam_id: str
    chapter: int = Field(description="IT教材では章、N2形式の教材では分類の通し番号")
    skill_name: str
    question_count: int


class ExerciseIn(Schema):
    exam_id: str
    mode: Literal["appropriate", "inappropriate", "mixed"] = "mixed"
    chapter: int | None = Field(None, ge=1)
    count: int | None = Field(None, ge=1, description="省略すると条件に合う全問。最大200問")


class AnswerIn(Schema):
    choice: int = Field(ge=1, le=4, description="表示順の番号")
    confidence: int | None = Field(
        None, ge=1, le=4, description="1=自信がある、2=少し自信がある、3=やや不安、4=直感に近い"
    )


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
    choice: int | None
    confidence: int | None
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
    grade: Grade | None = Field(description="回答前はnull。正解と解説は回答後か終了後にだけ返す")


class ExerciseOut(Schema):
    id: UUID
    exam_id: str
    mode: str
    created_at: datetime
    finished_at: datetime | None
    question_count: int
    answered_count: int
    correct_count: int
    items: list[ItemOut]


def grade_out(item):
    return {
        "choice": item.choice,
        "confidence": item.confidence,
        "is_correct": item.is_correct,
        "correct_choice": next(i for i, o in enumerate(item.options, 1) if o["is_correct"]),
        "explanation": item.explanation,
        "options": item.options,
    }


def exercise_out(exercise):
    items = list(exercise.items.select_related("question"))
    return {
        "id": exercise.id,
        "exam_id": exercise.exam_id,
        "mode": exercise.mode,
        "created_at": exercise.created_at,
        "finished_at": exercise.finished_at,
        "question_count": len(items),
        "answered_count": sum(i.answered_at is not None for i in items),
        "correct_count": sum(i.is_correct is True for i in items),
        "items": [
            {
                "position": i.position,
                "chapter": i.question.chapter,
                "topic": i.question.topic,
                "question_text": i.question_text,
                "is_html": i.question.is_html,
                "audio_url": static(i.question.audio) if i.question.audio else None,
                # Option IDs are left out: their A/I suffixes give the answer away.
                "options": [o["text"] for o in i.options],
                "grade": grade_out(i) if i.answered_at or exercise.finished_at else None,
            }
            for i in items
        ],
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


def own_exercise(request, exercise_id):
    return get_object_or_404(Exercise, pk=exercise_id, user=request.user)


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


@api.get("/exams", response=list[ExamOut], tags=["drill"], summary="出題できる試験と章")
def exams(request: HttpRequest):
    return (
        Question.objects.filter(active=True)
        .values("exam_id", "chapter", "skill_name")
        .annotate(question_count=Count("id"))
        .order_by("exam_id", "chapter")
    )


@api.post("/exercises", response={201: ExerciseOut, 400: Message}, tags=["drill"], summary="プールから出題して演習を始める")
def create_exercise(request: HttpRequest, data: ExerciseIn):
    return 201, exercise_out(services.start_exercise(request.user, **data.dict()))


@api.get("/exercises/{uuid:exercise_id}", response=ExerciseOut, tags=["drill"], summary="演習の状態")
def get_exercise(request: HttpRequest, exercise_id: UUID):
    return exercise_out(own_exercise(request, exercise_id))


@api.post(
    "/exercises/{uuid:exercise_id}/items/{int:position}/answer",
    response={200: AnswerOut, 409: Message},
    tags=["drill"],
    summary="回答して採点結果と解説を受け取る",
)
def answer(request: HttpRequest, exercise_id: UUID, position: int, data: AnswerIn):
    exercise = own_exercise(request, exercise_id)
    get_object_or_404(exercise.items, position=position)
    item = services.answer_item(exercise, position, data.choice, data.confidence)
    [mastery] = mastery_out(request.user, item.question.skill_id)
    return 200, {**grade_out(item), "mastery": mastery}


@api.post("/exercises/{uuid:exercise_id}/finish", response=ExerciseOut, tags=["drill"], summary="演習を終える")
def finish(request: HttpRequest, exercise_id: UUID):
    return exercise_out(services.finish_exercise(own_exercise(request, exercise_id)))


@api.get("/mastery", response=list[SkillMastery], tags=["mastery"], summary="スキルごとの理解度推定")
def mastery(request: HttpRequest):
    return mastery_out(request.user)
