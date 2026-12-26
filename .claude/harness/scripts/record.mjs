#!/usr/bin/env node
// 대기 목록에 관찰·답·철회·회고·검사 통과를 한 줄 더한다(formats 3·8절).
import { execSync } from 'node:child_process';
import { TYPES, SOURCES, ANSWERS, projectRoot, queuePath, readQueue, appendQueue, currentTask, parseArgs, relPath, git, readConfig, checkItemErrors } from './lib.mjs';

function fail(msg) { process.stderr.write(msg + '\n'); process.exit(1); }

const given = (v) => v !== undefined && v !== true;

const a = parseArgs(process.argv.slice(2));
const cmd = a._[0];
const root = projectRoot();
let file;
try { file = queuePath(root); } catch { fail('git 저장소가 아니다: ' + root); }
const entries = readQueue(file);

if (cmd === 'observe') {
  for (const k of ['type', 'target', 'source', 'summary']) if (!given(a[k])) fail('--' + k + '가 필요하다');
  if (!TYPES.includes(a.type)) fail('유형 값이 아니다: ' + a.type + ' (허용: ' + TYPES.join(', ') + ')');
  if (!SOURCES.includes(a.source)) fail('source 값이 아니다: ' + a.source + ' (허용: ' + SOURCES.join(', ') + ')');
  let task = a.task;
  if (!given(task)) { try { task = currentTask(root); } catch { fail('현재 브랜치를 알 수 없다. --task로 작업 이름을 준다.'); } }
  const id = given(a.id) ? a.id : task + ':' + a.source + ':' + Date.now();
  if (entries.some((e) => e.kind === 'observation' && e.id === id)) fail('이미 있는 id: ' + id);
  const e = { kind: 'observation', id, task, source: a.source, type: a.type, target: relPath(root, a.target), summary: a.summary };
  if (given(a.ref)) e.ref = a.ref;
  appendQueue(file, e);
  console.log(id);
} else if (cmd === 'decide') {
  for (const k of ['type', 'target', 'answer']) if (!given(a[k])) fail('--' + k + '가 필요하다');
  if (!TYPES.includes(a.type)) fail('유형 값이 아니다: ' + a.type);
  if (!ANSWERS.includes(a.answer)) fail('answer 값이 아니다: ' + a.answer + ' (허용: ' + ANSWERS.join(', ') + ')');
  const e = { kind: 'decision', type: a.type, target: relPath(root, a.target), answer: a.answer };
  if (given(a.ref)) e.ref = a.ref;
  appendQueue(file, e);
} else if (cmd === 'retract') {
  for (const k of ['id', 'reason']) if (!given(a[k])) fail('--' + k + '가 필요하다');
  if (!entries.some((e) => e.kind === 'observation' && e.id === a.id)) fail('없는 id: ' + a.id);
  appendQueue(file, { kind: 'retract', id: a.id, reason: a.reason });
} else if (cmd === 'retro') {
  // 회고를 마쳤다는 표시. 회고 알림은 이 줄 뒤의 작업 PR부터 다시 센다(3-6).
  appendQueue(file, given(a.ref) ? { kind: 'retro', ref: a.ref } : { kind: 'retro' });
} else if (cmd === 'checks') {
  // 커밋하지 않은 변경이 없을 때 작업 트리에서 check 명령을 돌리고, 모두 통과하면 HEAD의 트리로 check-pass 줄을 남긴다(3-7).
  if (git(['status', '--porcelain'], root)) fail('커밋하지 않은 변경이 있다. 커밋한 뒤 다시 돌린다.');
  const checks = readConfig(root).check || [];
  const bad = checkItemErrors(checks);
  if (bad.length) fail(bad.join('\n'));
  for (const c of checks) {
    try { execSync(c, { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }); }
    catch (e) { fail('검사 명령이 실패했다: ' + c + '\n' + ((e.stdout || '') + (e.stderr || '')).trim()); }
  }
  // 검사가 추적 파일을 고쳤으면 검사한 내용이 HEAD 트리와 다르다.
  const changed = git(['status', '--porcelain'], root);
  if (changed) fail('검사가 파일을 바꿨다. 바뀐 것을 커밋한 뒤 다시 돌린다.\n' + changed);
  const commit = git(['rev-parse', 'HEAD'], root);
  appendQueue(file, { kind: 'check-pass', commit, tree: git(['rev-parse', 'HEAD^{tree}'], root) });
  console.log(commit);
} else {
  fail('사용법: record.mjs observe|decide|retract|retro|checks [옵션]');
}
