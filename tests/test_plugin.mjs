// dsh-paper2code 插件入口离线测试（Node 内置 test 断言，无第三方依赖）。
// 运行：node tests/test_plugin.mjs

import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { apply, inject, name } from '../index.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const python = process.env.PAPER2CODE_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');

// ---------------------------------------------------------------------------
// 1) 注册结构：与 dsh 的 ctx.skills / ctx.tools 接口一致
// ---------------------------------------------------------------------------
assert.equal(name, 'paper2code');
assert.deepEqual(inject, ['tools', 'skills']);

const tools = new Map();
const skills = [];
const registeredOrder = [];
const ctx = {
  tools: {
    register(def) {
      registeredOrder.push(def.name);
      tools.set(def.name, def);
    },
  },
  skills: {
    register(skill) {
      skills.push(skill);
    },
  },
};

apply(ctx, { pythonPath: python });

assert.equal(skills.length, 1, '应注册 1 个技能');
const skill = skills[0];
assert.equal(skill.name, 'paper2code');
assert.equal(skill.source, 'runtime');
assert.ok(skill.description.length > 20, '技能 description 不能为空');
assert.equal(skill.resourceBase.kind, 'directory');
assert.ok(existsSync(join(skill.resourceBase.path, 'SKILL.md')), 'resourceBase 应指向技能目录');
assert.ok(existsSync(join(skill.resourceBase.path, 'references', '01_audit_schema.md')));
assert.ok(existsSync(join(skill.resourceBase.path, 'references', '02_codegen_rules.md')));
assert.ok(existsSync(join(skill.resourceBase.path, 'references', '03_guardrails.md')));
assert.ok(skill.content.includes('paper2code_fetch'), '技能正文应说明工具用法');
assert.ok(!skill.content.trimStart().startsWith('---'), '技能正文不应包含 frontmatter');

const expectedTools = [
  'paper2code_fetch',
  'paper2code_audit_check',
  'paper2code_anchor_check',
  'paper2code_verify',
  'paper2code_report',
];
assert.deepEqual([...tools.keys()].sort(), [...expectedTools].sort());
assert.equal(registeredOrder.length, 5);

for (const tool of tools.values()) {
  assert.equal(typeof tool.description, 'string');
  assert.ok(tool.description.length > 20, `${tool.name} 缺少 description`);
  assert.equal(tool.parameters.type, 'object');
  assert.equal(tool.parameters.additionalProperties, false);
  assert.ok(Array.isArray(tool.parameters.required));
  assert.ok(tool.parameters.properties && typeof tool.parameters.properties === 'object');
  // 输出契约：字符串 schema + 文本渲染 + 纯函数
  assert.deepEqual(tool.output.schema, { type: 'string' });
  assert.deepEqual(tool.output.render({}, 'hello'), [{ type: 'text', text: 'hello' }]);
  assert.equal(typeof tool.execute, 'function');
}
assert.deepEqual(tools.get('paper2code_fetch').parameters.required, ['source']);
assert.deepEqual(tools.get('paper2code_verify').parameters.required, ['workdir', 'command']);

// 无 skills 服务时不抛错，仅告警
const toolsOnly = new Map();
apply({ tools: { register: (t) => toolsOnly.set(t.name, t) } }, { pythonPath: python });
assert.equal(toolsOnly.size, 5);

// 插件展示元数据：locale/icon/package files 应可被 DSH Plugin Manager 读取
const packageRoot = resolve(HERE, '..');
const manifest = JSON.parse(readFileSync(join(packageRoot, 'package.json'), 'utf8'));
assert.equal(manifest.dsh.bundle.patch, './cordis.patch.yml');
assert.equal(manifest.exports['./locale/*.json'], './locale/*.json');
assert.equal(manifest.exports['./icon'], './icon.svg');
for (const file of ['icon.svg', 'SECURITY.md', 'locale/en.json', 'locale/zh.json']) {
  assert.ok(existsSync(join(packageRoot, file)), `缺少发布资源 ${file}`);
}
for (const lang of ['en', 'zh']) {
  const meta = JSON.parse(readFileSync(join(packageRoot, 'locale', `${lang}.json`), 'utf8')).meta;
  assert.ok(meta.title && meta.description, `${lang} locale 缺少 meta.title/description`);
  assert.ok(!/sandbox|沙箱/i.test(meta.description), `${lang} locale 不应宣称沙箱隔离`);
}

// ---------------------------------------------------------------------------
// 2) 通过 Node → Python 桥调用工具（离线：本地 fixture 论文）
// ---------------------------------------------------------------------------
const work = mkdtempSync(join(tmpdir(), 'paper2code-plugin-test-'));
const exec = { signal: new AbortController().signal };
try {
  const fetchTool = tools.get('paper2code_fetch');

  // 参数校验：缺 source
  await assert.rejects(() => fetchTool.execute({}, exec), /source/);
  await assert.rejects(() => fetchTool.execute({ source: '   ' }, exec), /source/);

  const fetchRaw = await fetchTool.execute(
    { source: join(HERE, 'fixtures', 'mini_paper.md'), workdir: join(work, 'wd') },
    exec,
  );
  assert.equal(typeof fetchRaw, 'string', '工具应返回 JSON 字符串');
  const fetched = JSON.parse(fetchRaw);
  assert.equal(fetched.ok, true);
  assert.equal(fetched.paper.title, 'Tiny Adaptive Optimizer: A Toy Paper');
  assert.ok(existsSync(join(fetched.workdir, 'paper.json')));
  assert.ok(existsSync(join(fetched.workdir, 'paper.md')));
  assert.ok(fetched.section_ids.some((s) => s.id === '2.1'));
  assert.ok(fetched.extraction.equations >= 2);

  // 未写 audit.json 时 audit_check 应给出可读错误
  const auditTool = tools.get('paper2code_audit_check');
  await assert.rejects(() => auditTool.execute({ workdir: fetched.workdir }, exec), /audit\.json/);

  // 无代码时 anchor_check 仍可运行（passed=false，repo 为空）
  const anchorTool = tools.get('paper2code_anchor_check');
  const anchorRes = JSON.parse(await anchorTool.execute({ workdir: fetched.workdir }, exec));
  assert.equal(anchorRes.ok, true);
  assert.equal(anchorRes.passed, false);
  assert.equal(anchorRes.summary.files_scanned, 0);

  // 报告工具在仅有 paper.json 时也能生成“需关注”报告
  const reportTool = tools.get('paper2code_report');
  const reportRes = JSON.parse(await reportTool.execute({ workdir: fetched.workdir }, exec));
  assert.equal(reportRes.ok, true);
  assert.equal(reportRes.overall_status, 'needs_attention');
  const reportText = readFileSync(join(fetched.workdir, 'REPORT.md'), 'utf8');
  assert.ok(existsSync(join(fetched.workdir, 'REPORT.md')));
  assert.ok(
    reportText.includes('论文提及的代码仓库（自动抽取，供核对）'),
    '报告应把自动抽取的仓库标为候选，而不是声称官方代码',
  );

  console.log('test_plugin.mjs: 所有断言通过（技能 1 个，工具 5 个，Node→Python 桥接正常）');
} finally {
  rmSync(work, { recursive: true, force: true });
}
