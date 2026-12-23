#!/usr/bin/env node
// 대기 목록을 읽어 알림, 세션 맥락, 측정값을 낸다(formats 3-5·3-6·7-2·8절).
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { projectRoot, queuePath, findingsDir, readQueue, pending, pendingMarkdown, parseArgs, normPath, readRounds, findingObservations } from './lib.mjs';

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

if (cmd === 'pending') {
  // --task: 그 작업의 findings 지적을 PR 생성 때처럼 관찰로 더해 센다(guard 5·6단계와 같은 결과).
  let es = entries();
  if (a.task && a.task !== true) {
    const have = new Set(es.filter((e) => e.kind === 'observation').map((e) => e.id));
    es = es.concat(findingObservations(root, readRounds(root, a.task), a.task).filter((e) => !have.has(e.id)));
  }
  const list = pending(es);
  if (a.markdown) { const md = pendingMarkdown(list); if (md) console.log(md); }
  else for (const p of list) console.log([p.type, p.target, p.count, p.tasks.join(',')].join('\t'));
} else if (cmd === 'session') {
  // 5절: 운영 원칙을 앞에 붙인다.
  const principles = fs.readFileSync(path.join(scriptsDir, '..', 'context', 'session.md'), 'utf8').trim() + '\n\n';
  let ctx = principles + 'solo-harness 스크립트 폴더: ' + scriptsDir + '. findings 폴더: ' + normPath(findingsDir(root)) + '. 관찰 기록: node "' + scriptsDir + '/record.mjs' + '" observe --type <유형> --target <대상> --source conversation --summary "<한 문장>".';
  try {
    const md = pendingMarkdown(pending(entries()));
    if (md) ctx += '\n\n' + md + '\n\n위 후보는 같은 키가 서로 다른 작업 두 곳에서 나온 것이다. 사용자에게 반영, 관찰 유지, 버림 가운데 하나를 물어 record.mjs decide로 남긴다.';
    const due = retroDue(entries());
    if (due) ctx += '\n\n## solo-harness 회고 시점\n\n마지막 회고 뒤 작업 PR이 ' + due + '개 쌓였다. 사용자에게 회고 시점임을 알리고, signals.mjs time과 ratio 결과를 보인다. 회고를 마치면 node "' + scriptsDir + '/record.mjs" retro --ref "<회고를 남긴 곳>"으로 남긴다.';
  } catch { /* 대기 목록을 못 읽어도 경로 안내는 낸다 */ }
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'SessionStart', additionalContext: ctx } }));
} else if (cmd === 'ratio') {
  // 하네스 변경 PR: 변경 이력 파일을 바꾼 PR(formats 4절). --input은 시험용 gh 출력 JSON.
  const raw = a.input && a.input !== true
    ? fs.readFileSync(a.input, 'utf8')
    : execFileSync('gh', ['pr', 'list', '--state', 'merged', '--limit', '1000', '--json', 'number,files'], { cwd: root, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  const prs = JSON.parse(raw);
  const harness = prs.filter((p) => (p.files || []).some((f) => f.path === '.claude/harness/CHANGELOG.md')).length;
  console.log('harness\t' + harness + '\nwork\t' + (prs.length - harness));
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
  process.stderr.write('사용법: signals.mjs pending [--task <작업>] [--markdown] | session | ratio [--input <json>] | rounds | time\n');
  process.exit(1);
}
