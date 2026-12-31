"""Result data in the format of the existing browser code.

Mirrors ResultData.build in prototype/assets/js/shared/resultData.js (schema 2.0.0) and
buildResults in prototype/assets/js/drill_IT/results.mjs (it-polarity-result/1.1.0), so
resultReport.js, resultOutput.js and exportFile build reports and CSVs from it unchanged.
ResultParityTests compares the output with those files.
"""
import math
from collections import Counter
from datetime import timedelta, timezone as tz
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from .models import Exercise, Question

IT_VERSION = "it-polarity-result/1.1.0"
CONFIDENCE = {1: "自信がある", 2: "少し自信がある", 3: "やや不安", 4: "直感に近い"}
UNDERSTANDING = ["全然分からない", "まだ少し分からない", "だいたい理解できた", "理解できた"]
DIFFICULTY = {1: "基礎", 2: "基礎", 3: "標準", 4: "発展", 5: "発展"}
DIFFICULTY_MODES = {"all": "すべて", "easy": "易しい", "hard": "難しい"}
MODE_LABELS = {
    "appropriate": "適切を選ぶ", "inappropriate": "不適切を選ぶ", "mixed": "混在", "standard": "通常4択",
}


def iso(value):
    """Same text as JavaScript's Date.toISOString()."""
    return value.astimezone(tz.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def tenths(milliseconds):
    """Seconds, rounded like JavaScript's toFixed(1)."""
    return float(Decimal(milliseconds / 1000).quantize(Decimal("0.1"), ROUND_HALF_UP))


def percent(correct, total):
    return math.floor(correct / total * 100 + 0.5)


def build_results(exercise):
    """exercise must be finished."""
    exam = exercise.exam
    is_it = exam.exam_type == "IT"
    session_id = f"SESS_{exercise.pk}"
    items = list(exercise.items.select_related("question"))
    ended = iso(exercise.finished_at)
    identity = {
        "dataSchemaVersion": IT_VERSION if is_it else "2.0.0",
        "sessionId": session_id,
        "studentId": str(exercise.user_id),
        "examId": exam.exam_id,
        "examType": exam.exam_type or None,
        "examLevel": exam.exam_level or None,
        "examTitle": exam.title,
        "mode": "Actual" if exercise.kind == Exercise.Kind.ACTUAL else "Drill",
        "useConfidence": exercise.record_confidence,
        "difficultyMode": exercise.difficulty,
    }
    records, questions, stats = [], [], {}
    for item in items:
        q = item.question
        # IT banks keep the topic where the N2 format has its second category level.
        levels = [q.category_lv1, q.topic if is_it else q.category_lv2, q.category_lv3]
        if is_it:
            label, main = f"{levels[0]} > {levels[1]}", levels[0]
        else:
            label, main = f"【{levels[0]}】" + " > ".join(filter(None, levels[1:])), levels[0]
        stat = stats.setdefault(main, {"total": 0, "correct": 0})
        stat["total"] += 1
        stat["correct"] += item.is_correct is True
        selected = item.options[item.choice - 1] if item.choice else None
        correct_position = next(i for i, o in enumerate(item.options, 1) if o["is_correct"])
        correct = item.options[correct_position - 1]
        answered_at = item.answered_at if selected else None
        record = {
            **identity,
            "resultId": f"{session_id}_{item.position}",
            "questionSequence": item.position,
            "questionId": q.question_id,
            "skillId": q.skill_id or None,
            "skillName": q.skill_name or None,
            "categoryLevel1": levels[0],
            "categoryLevel2": levels[1],
            "categoryLevel3": levels[2],
            "categoryLabel": label,
            "difficulty": q.difficulty,
            "difficultyLabel": DIFFICULTY.get(q.difficulty, "未設定"),
            "questionText": item.question_text,
            "userAnswerDisplayedPosition": item.choice,
            "userAnswerText": selected and selected["text"],
            "correctAnswerDisplayedPosition": correct_position,
            "correctAnswerText": correct["text"],
            "correctAnswerSource": None if is_it else correct["text"],
            "isAnswered": bool(selected),
            "isCorrect": item.is_correct is True,
            "responseTimeMs": item.response_time_ms,
            "answerTimeSec": tenths(item.response_time_ms),
            "elapsedTimeSec": answered_at
            and tenths(max(0, (answered_at - exercise.created_at) / timedelta(milliseconds=1))),
            "answeredAt": answered_at and iso(answered_at),
            "confidenceLevel": item.confidence,
            "confidenceLabel": CONFIDENCE.get(item.confidence, "未入力")
            if exercise.record_confidence
            else "記録なし",
            "understandingLevel": item.understanding,
            "understandingLabel": "未入力"
            if item.understanding is None
            else UNDERSTANDING[item.understanding],
            "reviewFlag": item.review_flag,
            "duringExamReviewFlag": item.flagged,
            "explanation": item.explanation,
            "createdAt": ended,
        }
        if is_it:
            instruction = item.selected_instruction
            record |= {
                "questionType": q.question_type,
                "questionMode": item.question_mode,
                "questionPrefix": item.question_text.removesuffix(instruction) if instruction else None,
                "selectedInstruction": instruction,
                "instructionPosition": item.instruction_position,
                "bankSource": f"{q.bank}.json",
                "bankFormat": "it-polarity-pool",
                "bankSchemaVersion": "0.2.0",
                "chapter": q.chapter,
                "topic": q.topic,
                "commonExplanation": item.explanation,
                "correctOptionId": correct["option_id"],
                "selectedOptionId": selected and selected["option_id"],
                "selectedPool": selected and selected["pool"],
                "answerConfirmed": bool(selected),
                "displayedOptions": [
                    {
                        "displayedPosition": i,
                        "optionId": o["option_id"],
                        "text": o["text"],
                        "pool": o["pool"],
                        "explanation": o["explanation"],
                        "isCorrect": o["is_correct"],
                    }
                    for i, o in enumerate(item.options, 1)
                ],
            }
        records.append(record)
        questions.append({
            "id": q.question_id,
            "question": item.question_text,
            "difficulty": q.difficulty,
            "explanation": item.explanation,
            "options": [
                {
                    "text": o["text"],
                    "isCorrect": o["is_correct"],
                    "rationale": o["explanation"] or item.explanation,
                }
                for o in item.options
            ],
        })

    answered = sum(r["isAnswered"] for r in records)
    correct_count = sum(r["isCorrect"] for r in records)
    seconds = int((exercise.finished_at - exercise.created_at).total_seconds())
    banks = sorted({i.question.bank for i in items})
    summary = {
        **identity,
        "difficultyModeLabel": DIFFICULTY_MODES[exercise.difficulty],
        "selectedCategoryLevel1": exercise.category_lv1 or "all",
        "selectedCategoryLevel2": exercise.category_lv2 or "all",
        "selectedCategoryLevel3": exercise.category_lv3 or "all",
        "startAt": iso(exercise.created_at),
        "endAt": ended,
        "totalTimeSec": seconds,
        "totalQuestions": len(items),
        "answeredQuestions": answered,
        "unansweredQuestions": len(items) - answered,
        "correctCount": correct_count,
        "incorrectCount": answered - correct_count,
        "wrongCount": len(items) - correct_count,
        "scoreRate": percent(correct_count, len(items)),
        "sourceQuestionFiles": " | ".join(
            [f"{b}.json" for b in banks] if is_it else exam.source_files
        ),
        "createdAt": ended,
    }
    report = (
        f"演習モード: {'模擬試験' if identity['mode'] == 'Actual' else '練習ドリル'}\n"
        f"実施日時: {timezone.localtime(exercise.finished_at):%Y/%m/%d %H:%M:%S}\n"
        f"総実施時間: {seconds // 60}分{seconds % 60}秒\n"
        f"総合スコア: {summary['scoreRate']}点\n\n■ 分野別正解率\n"
    )
    for name, stat in stats.items():
        rate = percent(stat["correct"], stat["total"])
        report += f"· {name}: {rate}% ({stat['correct']}/{stat['total']})\n"
    if is_it:
        polarity = any(i.question.question_type == Question.Type.POLARITY for i in items)
        mode = exercise.mode if polarity else "standard"
        summary |= {
            "questionMode": mode,
            "selectedQuestionId": "all",
            "bankSources": [
                {"url": f"{b}.json", "format": "it-polarity-pool", "schemaVersion": "0.2.0"}
                for b in banks
            ],
            "questionTypeCounts": dict(Counter(i.question.question_type for i in items)),
        }
        report += (
            f"\n出題方式: {MODE_LABELS[mode]}\n通常型は完成した問題文に対する正解候補を選びます。"
            "切り替え型は内容の適否と、この回に選ぶ正解を区別してください。\n"
        )
    return {
        "summary": summary,
        "records": records,
        "questions": questions,
        "reportBaseText": report,
        "mainCatStats": stats,
    }
