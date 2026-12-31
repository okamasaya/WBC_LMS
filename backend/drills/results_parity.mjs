/* Test helper: rebuild results with the browser code, for comparison with drills/results.py.
   stdin: { root, it, session, metadata, title, data }. stdout: { data, files }. */
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const input = JSON.parse(readFileSync(0, 'utf8'));
const js = `${input.root}/prototype/assets/js/`;
globalThis.window = {};
for (const name of ['resultData', 'resultReport']) (0, eval)(readFileSync(`${js}shared/${name}.js`, 'utf8'));
const { ResultData, ResultReport } = window;
const s = input.session;
const time = { startedAt: Date.parse(s.startedAt), endedAt: Date.parse(s.endedAt) };
let data, files;
if (input.it) {
    const it = await import(pathToFileURL(`${js}drill_IT/results.mjs`));
    data = it.buildResults({ ...s, ...time, active: false }, input.title, { ResultData, sessionId: input.sessionId });
    files = d => [...['json', 'session', 'questions', 'options'].map(t => it.exportFile(d, t, ResultReport).content), it.buildReport(d, ResultReport)];
} else {
    data = ResultData.build({ questions: s.exercise.questions, answers: s.answers, metadata: input.metadata, ...time,
        resolveSkill: q => q.skill });
    files = d => [...['session', 'questions', 'raw'].map(t => ResultReport.exportCsv(d, t).content), ResultReport.buildReport(d)];
}
// Both must also produce usable files from the server's data.
console.log(JSON.stringify({ data, files: files(input.data) }));
