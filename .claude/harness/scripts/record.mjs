#!/usr/bin/env node
// 대기 목록에 회고·검사 통과를 한 줄 더한다(formats 3·8절).
import { execSync } from 'node:child_process';
import { projectRoot, queuePath, appendQueue, parseArgs, git, readConfig, checkItemErrors } from './lib.mjs';

function fail(msg) { process.stderr.write(msg + '\n'); process.exit(1); }

const given = (v) => v !== undefined && v !== true;

const a = parseArgs(process.argv.slice(2));
const cmd = a._[0];
const root = projectRoot();
let file;
try { file = queuePath(root); } catch { fail('git 저장소가 아니다: ' + root); }

if (cmd === 'retro') {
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
  fail('사용법: record.mjs retro|checks [옵션]');
}
