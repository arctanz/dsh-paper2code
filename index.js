// dsh-paper2code — DeepSeek Harness (dsh) 插件入口。
//
// 加载时做两件事（零 npm 依赖，仅用 Node 内置模块 + 本包内的 Python 流水线）：
//   1. 向 ctx.skills 注册模型可调用技能 `paper2code`（正文来自 skills/paper2code/SKILL.md，
//      resourceBase 指向技能目录，使 references/*.md 可被解析）。
//   2. 向 ctx.tools 注册 5 个工具，把“抓取 → 审计核验 → 锚定扫描 → 运行验证 → 报告生成”
//      中的确定性工作交给 python/paper2code/cli.py；论文理解与代码生成由 dsh 智能体完成。
//
// 配置（apply 的第二个参数，均可省略）：
//   { pythonPath: 'python', }   // 指定 Python 解释器；也可用环境变量 PAPER2CODE_PYTHON

import { spawn } from 'node:child_process';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const PACKAGE_ROOT = dirname(fileURLToPath(import.meta.url));
const CLI_PATH = join(PACKAGE_ROOT, 'python', 'paper2code', 'cli.py');
const SKILL_DIR = join(PACKAGE_ROOT, 'skills', 'paper2code');

export const name = 'paper2code';
export const inject = ['tools', 'skills'];

const SKILL_NAME_RE = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/**
 * 极简 frontmatter 解析：仅读取技能文件顶部的单行 `key: value`。
 * @param {string} text
 * @returns {Record<string, string> | null}
 */
function parseFrontmatter(text) {
  const match = /^---\r?\n([\s\S]*?)\r?\n---/.exec(text);
  if (!match) return null;
  const fields = {};
  for (const line of match[1].split(/\r?\n/)) {
    if (!line || /^\s/.test(line) || line.trim().startsWith('#')) continue;
    const idx = line.indexOf(':');
    if (idx <= 0) continue;
    const key = line.slice(0, idx).trim();
    let value = line.slice(idx + 1).trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    if (fields[key] === undefined) fields[key] = value;
  }
  return fields;
}

/**
 * 从技能目录读取 SKILL.md。
 * @returns {{name: string, description: string, content: string, resourceBase: {kind: 'directory', path: string}}}
 */
function loadSkill() {
  const file = join(SKILL_DIR, 'SKILL.md');
  if (!existsSync(file) || !statSync(file).isFile()) {
    throw new Error(`找不到技能文件：${file}`);
  }
  const text = readFileSync(file, 'utf8');
  const fm = parseFrontmatter(text);
  if (!fm) throw new Error('SKILL.md 缺少 frontmatter');
  if (!SKILL_NAME_RE.test(fm.name || '')) throw new Error(`技能名不合法：${fm.name}`);
  if (!fm.description) throw new Error('SKILL.md 缺少 description');
  const bodyStart = text.indexOf('---', 3);
  const content = text.slice(bodyStart + 3).replace(/^\r?\n/, '');
  return {
    name: fm.name,
    description: fm.description,
    content,
    resourceBase: { kind: 'directory', path: SKILL_DIR },
  };
}

function resolvePython(config) {
  const configured = config && typeof config.pythonPath === 'string' ? config.pythonPath.trim() : '';
  if (configured) return configured;
  if (process.env.PAPER2CODE_PYTHON) return process.env.PAPER2CODE_PYTHON;
  return process.platform === 'win32' ? 'python' : 'python3';
}

function absWorkdir(value) {
  const raw = String(value || '').trim();
  return isAbsolute(raw) ? resolve(raw) : resolve(process.cwd(), raw);
}

function clampInt(value, fallback, min, max) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(max, Math.max(min, Math.round(n)));
}

/**
 * 启动 Python CLI 并解析其 stdout JSON。
 * @param {string} python
 * @param {string} subcommand
 * @param {string[]} cliArgs
 * @param {{signal?: AbortSignal, timeoutMs?: number}} options
 */
function runCli(python, subcommand, cliArgs, options = {}) {
  const { signal, timeoutMs = 240_000 } = options;
  return new Promise((resolvePromise, reject) => {
    let child;
    try {
      child = spawn(python, ['-X', 'utf8', CLI_PATH, subcommand, ...cliArgs], {
        cwd: process.cwd(),
        env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
        windowsHide: true,
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch (err) {
      reject(new Error(`无法启动 Python（${python}）：${err.message}`));
      return;
    }

    const MAX_STDOUT = 8 * 1024 * 1024;
    const MAX_STDERR = 256 * 1024;
    let stdout = '';
    let stderr = '';
    let settled = false;
    let timer = null;

    const cleanup = () => {
      if (timer) clearTimeout(timer);
      if (signal) signal.removeEventListener('abort', onAbort);
    };
    const finish = (fn, value) => {
      if (settled) return;
      settled = true;
      cleanup();
      fn(value);
    };
    const killChild = () => {
      try {
        child.kill('SIGKILL');
      } catch {
        /* 进程可能已退出 */
      }
    };
    const onAbort = () => {
      killChild();
      finish(reject, new Error(`paper2code ${subcommand} 已取消`));
    };

    if (signal) {
      if (signal.aborted) {
        onAbort();
        return;
      }
      signal.addEventListener('abort', onAbort, { once: true });
    }
    timer = setTimeout(() => {
      killChild();
      finish(reject, new Error(`paper2code ${subcommand} 执行超时（>${Math.round(timeoutMs / 1000)}s）`));
    }, timeoutMs);
    if (typeof timer.unref === 'function') timer.unref();

    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      if (stdout.length < MAX_STDOUT) stdout += chunk;
    });
    child.stderr.on('data', (chunk) => {
      if (stderr.length < MAX_STDERR) stderr += chunk;
    });
    child.on('error', (err) => {
      finish(
        reject,
        new Error(
          `无法启动 Python（${python}）：${err.message}。请确认已安装 Python 3.9+，` +
            '或设置环境变量 PAPER2CODE_PYTHON / 插件配置 pythonPath。',
        ),
      );
    });
    child.on('close', (code) => {
      const text = stdout.trim();
      let parsed = null;
      if (text) {
        try {
          parsed = JSON.parse(text);
        } catch {
          parsed = null;
        }
      }
      if (!parsed || typeof parsed !== 'object') {
        const tail = (stderr || stdout).trim().slice(-1200);
        finish(reject, new Error(`paper2code ${subcommand} 返回了非 JSON 输出（exit ${code}）：${tail || '无输出'}`));
        return;
      }
      if (code !== 0 || parsed.ok === false) {
        const msg = parsed.error || `paper2code ${subcommand} 失败（exit ${code}）`;
        const details = parsed.details ? `；详情：${JSON.stringify(parsed.details).slice(0, 800)}` : '';
        finish(reject, new Error(`${msg}${details}`));
        return;
      }
      finish(resolvePromise, parsed);
    });
  });
}

/**
 * 构造一个原生 ToolDefinition（不依赖 @deepseek-ai/dsh-tools，避免额外 npm 依赖）。
 * 参数校验由本函数负责；输出为 JSON 字符串。
 */
function makeTool({ name: toolName, description, properties, required = [], handler }) {
  return {
    name: toolName,
    description,
    parameters: {
      type: 'object',
      properties,
      required,
      additionalProperties: false,
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: String(value) }],
    },
    async execute(args, exec) {
      if (args === null || typeof args !== 'object' || Array.isArray(args)) {
        throw new Error(`${toolName} 的参数必须是对象`);
      }
      for (const key of required) {
        if (typeof args[key] !== 'string' || !args[key].trim()) {
          throw new Error(`${toolName} 缺少必填字符串参数：${key}`);
        }
      }
      const result = await handler(args, exec || {});
      return JSON.stringify(result, null, 2);
    },
  };
}

function buildTools(python) {
  return [
    makeTool({
      name: 'paper2code_fetch',
      description:
        '【paper2code 第 1 步】抓取并解析论文：接受 arXiv 编号/URL（如 1706.03762、https://arxiv.org/abs/1706.03762）' +
        '或本地论文文件（.pdf/.tex/.md/.txt/.html）。生成工作目录（paper.json、paper.md、sections/*.md、equations.md、' +
        'tables.md、figures.md、algorithms.md 以及空的 repo/），返回 JSON 概要（标题、章节列表、公式/表格数量、论文提及的代码仓库候选、下一步提示）。',
      properties: {
        source: {
          type: 'string',
          description: 'arXiv 编号（可带版本号）、arXiv 链接，或本地论文文件路径。',
        },
        workdir: {
          type: 'string',
          description: '可选：工作目录（建议绝对路径）。缺省为 ./paper2code_out/<slug>。后续工具请使用返回值里的绝对路径 workdir。',
        },
        timeout_sec: {
          type: 'integer',
          description: '可选：单次网络请求超时秒数，默认 45。',
        },
      },
      required: ['source'],
      async handler(args, exec) {
        const cliArgs = [args.source.trim()];
        if (args.workdir) cliArgs.push('--workdir', absWorkdir(args.workdir));
        if (args.timeout_sec !== undefined) cliArgs.push('--timeout', String(clampInt(args.timeout_sec, 45, 5, 180)));
        return runCli(python, 'fetch', cliArgs, { signal: exec.signal, timeoutMs: 420_000 });
      },
    }),

    makeTool({
      name: 'paper2code_audit_check',
      description:
        '【paper2code 第 3 步校验】校验工作目录中的 audit.json（歧义审计）：检查字段与四类覆盖（architecture/training/data/evaluation），' +
        '并逐条核验 SPECIFIED / PARTIALLY_SPECIFIED 的 evidence.quote 是否真实出现在论文原文中、标注章节是否与引文实际位置一致。' +
        '写出 audit_check.json，返回 JSON（passed、errors、warnings、summary 与逐条核验结果）。',
      properties: {
        workdir: { type: 'string', description: 'paper2code_fetch 返回的工作目录（绝对路径）。' },
      },
      required: ['workdir'],
      async handler(args, exec) {
        return runCli(python, 'audit-check', [absWorkdir(args.workdir)], { signal: exec.signal, timeoutMs: 120_000 });
      },
    }),

    makeTool({
      name: 'paper2code_anchor_check',
      description:
        '【paper2code 第 4 步校验】扫描 <workdir>/repo 下生成代码与配置（.py/.ipynb/.yaml/.yml）中的引用锚点' +
        '（§章节、Sec.、Eq.、Table、Figure、Algorithm、Appendix、状态标记 [UNSPECIFIED] 等），统计覆盖率，' +
        '并核对章节锚点是否指向论文中真实存在的章节（悬空锚点）。写出 anchors.json，返回 JSON。',
      properties: {
        workdir: { type: 'string', description: '工作目录（绝对路径）；扫描其下的 repo/。' },
        min_coverage: { type: 'number', description: '可选：含锚点文件占比阈值，默认 0.8。' },
      },
      required: ['workdir'],
      async handler(args, exec) {
        const cliArgs = [absWorkdir(args.workdir)];
        if (args.min_coverage !== undefined && Number.isFinite(Number(args.min_coverage))) {
          cliArgs.push('--min-coverage', String(Number(args.min_coverage)));
        }
        return runCli(python, 'anchor-check', cliArgs, { signal: exec.signal, timeoutMs: 120_000 });
      },
    }),

    makeTool({
      name: 'paper2code_verify',
      description:
        '【paper2code 第 5 步】在 <workdir>/repo 下执行命令（可选先执行 setup 安装命令），带超时、日志（logs/verify.log）' +
        '与结果记录（run.json）。返回 JSON：passed、exit_code、timed_out、duration_sec、output_tail、hints、日志路径。' +
        '最小可运行入口请使用 CPU 玩具规模（如 python smoke_test.py）。',
      properties: {
        workdir: { type: 'string', description: '工作目录（绝对路径）；命令在其下的 repo/ 中执行。' },
        command: { type: 'string', description: '要运行的主命令，如 "python smoke_test.py"。' },
        setup: { type: 'string', description: '可选：主命令前执行的安装命令，如 "python -m pip install -r requirements.txt"。' },
        timeout_sec: { type: 'integer', description: '可选：命令超时秒数，默认 300（范围 1-1800）。' },
      },
      required: ['workdir', 'command'],
      async handler(args, exec) {
        const timeout = clampInt(args.timeout_sec, 300, 1, 1800);
        const cliArgs = [absWorkdir(args.workdir), '--command', args.command, '--timeout', String(timeout)];
        if (args.setup) cliArgs.push('--setup', args.setup);
        const nodeTimeoutMs = (timeout * (args.setup ? 2 : 1) + 120) * 1000;
        return runCli(python, 'verify', cliArgs, { signal: exec.signal, timeoutMs: nodeTimeoutMs });
      },
    }),

    makeTool({
      name: 'paper2code_report',
      description:
        '【paper2code 第 6 步】根据工作目录中的 paper.json、audit.json / audit_check.json、anchors.json、run.json' +
        '（以及可选的 contribution.md、checks.json）生成确定性中文复现报告 REPORT.md 与 report.json，' +
        '包含实现决策溯源表、未指定项汇总、引用锚定审计、运行与数值核对、结论与局限。',
      properties: {
        workdir: { type: 'string', description: '工作目录（绝对路径）。' },
      },
      required: ['workdir'],
      async handler(args, exec) {
        return runCli(python, 'report', [absWorkdir(args.workdir)], { signal: exec.signal, timeoutMs: 120_000 });
      },
    }),
  ];
}

/**
 * Cordis 插件主体。
 * @param {any} ctx - Cordis 上下文（需含 tools 与 skills 服务）
 * @param {{pythonPath?: string}} [config]
 */
export function apply(ctx, config) {
  const python = resolvePython(config);

  // 1) 注册技能
  if (ctx && ctx.skills) {
    try {
      const skill = loadSkill();
      ctx.skills.register({ ...skill, source: 'runtime' });
    } catch (err) {
      console.warn(`[paper2code] 技能注册失败：${err.message}`);
    }
  } else {
    console.warn('[paper2code] ctx.skills 不可用，paper2code 技能未注册');
  }

  // 2) 注册工具
  if (!ctx || !ctx.tools) {
    console.warn('[paper2code] ctx.tools 不可用，工具未注册');
    return;
  }
  let registered = 0;
  for (const tool of buildTools(python)) {
    try {
      ctx.tools.register(tool);
      registered += 1;
    } catch (err) {
      console.warn(`[paper2code] 工具 ${tool.name} 注册失败：${err.message}`);
    }
  }
  console.log(`[paper2code] 就绪：已注册 paper2code 技能与 ${registered} 个工具（Python: ${python}）`);
}

export default { name, inject, apply };
