/* 見本データで動くAPIの代わり。サーバーのないGitHub Pagesで画面を確認するためのもの。
   samples.jsonは実際のAPIの応答を記録したもの（manage.py export_samples）。
   本物との違い: 出題は練習3問と模試30問で固定、絞り込みは無視、保存はページを閉じるまで、
   結果データ（/results）は記録した練習の固定値、模試の回答は理解度推定に入らない。 */
import { ApiError } from './api.mjs';

export async function createMockApi(url = new URL('./samples.json', import.meta.url)) {
    return mockApi(await (await fetch(url)).json());
}

export function mockApi(samples) {
    const copy = value => structuredClone(value);
    const exercises = [];
    let pattern = '', mastery = null;
    const conflict = message => { throw new ApiError(409, message); };

    function refresh(e) {
        if (e.deadline && !e.finished_at) {
            e.remaining_seconds = Math.max(0, (Date.parse(e.deadline) - Date.now()) / 1000);
            if (!e.remaining_seconds) finish(e);
        }
        e.answered_count = e.items.filter(i => i.choice !== null).length;
        e.correct_count = e.items.filter(i => i.grade?.is_correct).length;
        return e;
    }
    function start(sample) {
        const e = { ...copy(sample), id: crypto.randomUUID(), created_at: new Date().toISOString() };
        if (e.deadline) e.deadline = new Date(Date.now() + sample.remaining_seconds * 1000).toISOString();
        if (e.kind === 'drill') pattern = '';
        exercises.unshift(e);
        return refresh(e);
    }
    function reveal(e, item) {
        const grade = e.kind === 'drill' ? samples.drill.grades[item.position - 1]
            : samples.actual.finished.items[item.position - 1].grade;
        item.grade = { ...copy(grade), is_correct: item.choice === null ? null : item.choice === grade.correct_choice };
    }
    function finish(e) {
        if (e.finished_at) return;
        e.finished_at = new Date(Math.min(Date.now(), e.deadline ? Date.parse(e.deadline) : Infinity)).toISOString();
        e.remaining_seconds = null;
        e.items.forEach(item => { if (!item.grade) reveal(e, item); });
        if (e.kind === 'actual') {
            let from = 0;
            e.skill_scores = samples.actual.finished.skill_scores.map(s => {
                const items = e.items.slice(from, from += s.question_count);
                return { ...s, correct_count: items.filter(i => i.grade.is_correct).length };
            });
        } else {
            const { skill_id, skill_name } = samples.drill.mastery['1'];
            e.skill_scores = [{ skill_id, skill_name, question_count: e.items.length,
                correct_count: e.items.filter(i => i.grade.is_correct).length }];
        }
    }
    const actions = {
        answer(e, item, { choice, confidence = null, response_time_ms = 0 }) {
            if (e.kind !== 'drill') conflict('模試の回答は途中保存で送ってください');
            if (e.finished_at) conflict('この演習は終了しています');
            if (item.grade) conflict('この問題は回答済みです');
            Object.assign(item, { choice, confidence, response_time_ms });
            reveal(e, item);
            pattern += Number(item.grade.is_correct);
            mastery = samples.drill.mastery[pattern];
            return { ...item.grade, mastery };
        },
        progress(e, item, changes) {
            if (e.finished_at) conflict('この演習は終了しています');
            if (e.kind !== 'actual' && Object.keys(changes).some(k => k !== 'flagged')) conflict('練習の回答は回答の送信で確定してください');
            if ('choice' in changes && changes.choice !== item.choice) item.confidence = null;
            return Object.assign(item, changes);
        },
        review(e, item, changes) {
            if (!item.grade) conflict('解説を表示してから入力してください');
            return Object.assign(item, changes);
        }
    };
    function route(method, path, body = {}) {
        const [name, id, sub, position, action] = path.split('?')[0].split('/').slice(1);
        if (name === 'auth') return id === 'login' ? { username: body.username } : { detail: 'ok' };
        if (name === 'exams') return samples.exams;
        if (name === 'mastery') return mastery ? [mastery] : [];
        if (name === 'actual-exercises') return start(samples.actual.start);
        if (name === 'exercises' && !id) {
            if (method === 'POST') return start(samples.drill.start);
            const finished = new URLSearchParams(path.split('?')[1]).get('finished');
            const found = exercises.map(refresh).filter(e => finished === null || String(Boolean(e.finished_at)) === finished);
            return { count: found.length, items: found.map(({ items, skill_scores, ...summary }) => summary) };
        }
        const exercise = exercises.find(e => e.id === id);
        const item = exercise?.items[position - 1];
        if (name !== 'exercises' || !exercise || (sub === 'items' && (!item || !actions[action]))) throw new ApiError(404, 'Not Found');
        refresh(exercise);
        if (sub === 'items') return actions[action](exercise, item, body);
        if (sub === 'finish') finish(exercise);
        if (sub === 'results') return exercise.finished_at ? samples.drill.results : conflict('演習を終えてから取得してください');
        return refresh(exercise);
    }
    return async (method, path, body) => copy(route(method, path, body));
}
