#!/usr/bin/env node
// 대기 목록을 읽어 알림, 세션 맥락, 측정값을 낸다(formats 3-6·7-2·8절).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { projectRoot, queuePath, findingsDir, readQueue, parseArgs, normPath } from './lib.mjs';

// 3-6 회고 알림: 마지막 retro 뒤의 작업 PR(harness false)을 작업마다 한 번 센다.
const RETRO_EVERY = 5;
function retroDue(es) {
  const i = es.findLastIndex((e) => e.kind === 'retro');
  const tasks = new Set(es.slice(i + 1).filter((e) => e.kind === 'pr' && e.at && e.harness === false).map((e) => e.task));
  return tasks.size >= RETRO_EVERY ? tasks.size : 0;
}
// 3-3 라운드: 작업마다 라운드 번호 순으로, 같은 라운드는 마지막 줄.
function roundsOf(es) {
  const by = new Map();
  for (const e of es) if (e.kind === 'round' && e.at) {
    if (!by.has(e.task)) by.set(e.task, new Map());
    by.get(e.task).set(e.n, e);
  }
  return new Map([...by].map(([t, m]) => [t, [...m.values()].sort((x, y) => x.n - y.n)]));
}
// 3-6: 이 이름의 eval-start는 PR 전 검토 호출이다.
const REVIEWER = 'pr-reviewer';
const EVALUATOR = 'code-evaluator';
const minutes = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 60000);

const a = parseArgs(process.argv.slice(2));
const cmd = a._[0];
const root = projectRoot();
// 세션 맥락에 내는 경로는 Git Bash에서도 그대로 쓰이게 /로 낸다.
const scriptsDir = normPath(path.dirname(fileURLToPath(import.meta.url)));
const entries = () => readQueue(queuePath(root));

if (cmd === 'session') {
  // 5절: 운영 원칙을 앞에 붙인다.
  const principles = fs.readFileSync(path.join(scriptsDir, '..', 'context', 'session.md'), 'utf8').trim() + '\n\n';
  let ctx = principles + 'solo-harness 스크립트 폴더: ' + scriptsDir + '. findings 폴더: ' + normPath(findingsDir(root)) + '.';
  try {
    const due = retroDue(entries());
    if (due) ctx += '\n\n## solo-harness 회고 시점\n\n마지막 회고 뒤 작업 PR이 ' + due + '개 쌓였다. 사용자에게 회고 시점임을 알리고, signals.mjs time 결과를 보인다. 회고를 마치면 node "' + scriptsDir + '/record.mjs" retro --ref "<회고를 남긴 곳>"으로 남긴다.';
  } catch { /* 대기 목록을 못 읽어도 경로 안내는 낸다 */ }
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'SessionStart', additionalContext: ctx } }));
} else if (cmd === 'rounds') {
  for (const [task, rs] of roundsOf(entries())) console.log(task + '\t' + rs.map((e) => (e.counts ? e.counts[0] + e.counts[1] : '?')).join(','));
} else if (cmd === 'time') {
  // 작업 시간: 그 작업의 마지막 줄 at - 마지막 pr의 start. 평가 시간: code-evaluator의 첫 eval-start부터 마지막 round까지.
  // 검토 횟수: pr-reviewer eval-start 수(3-6). 모르면 -.
  const es = entries().filter((e) => e.at);
  const rounds = roundsOf(es);
  const prs = new Map();
  for (const e of es) if (e.kind === 'pr') prs.set(e.task, e);
  console.log('task\twork_min\teval_min\trounds\treviews\tharness');
  for (const [task, p] of prs) {
    const rs = rounds.get(task) || [];
    const mine = es.filter((e) => e.task === task);
    const st = mine.find((e) => e.kind === 'eval-start' && e.agent === EVALUATOR);
    const reviews = mine.filter((e) => e.kind === 'eval-start' && e.agent === REVIEWER).length;
    const end = mine.reduce((m, e) => (['pr', 'eval-start', 'round'].includes(e.kind) && e.at > m ? e.at : m), '');
    const lastRound = rs.reduce((m, e) => (e.at > m ? e.at : m), '');
    const work = p.start ? minutes(p.start, end) : '-';
    const ev = st && lastRound ? minutes(st.at, lastRound) : '-';
    console.log([task, work, ev, rs.length, reviews, p.harness ?? '-'].join('\t'));
  }
} else {
  process.stderr.write('사용법: signals.mjs session | rounds | time\n');
  process.exit(1);
}
