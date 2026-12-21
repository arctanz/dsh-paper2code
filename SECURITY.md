# Security and trust boundaries

`paper2code` is a research-reproduction assistant, not a security sandbox. Its outputs need the same review as any model-generated code or shell command.

## What runs, and with what permissions

- The DSH host entry (`index.js`) launches the bundled Python CLI as a local child process for each tool call.
- `paper2code_verify` runs the supplied `command` through a shell in `<workdir>/repo`. Timeouts, logs, and process-tree termination improve reliability; they do **not** isolate the process.
- That process runs with the same file, network, and account permissions as the DSH host process. It does not use DSH's sandbox capability.
- Model-generated code can read or write files, install packages, and contact the network when the current user can. Run untrusted papers or generated code in a disposable VM, container, or separate account.

## Network and data

- `paper2code_fetch` requests paper text and metadata from arXiv, ar5iv, and arXiv e-print/PDF endpoints. It may also read code links found in the paper.
- The plugin itself does not require an LLM API key and has no telemetry. The configured DSH model receives the paper text and tool results as conversation context, subject to your model provider's data handling.
- Audit files, generated code, reports, and logs are written under the selected workdir.

## Prompt injection and research integrity

- Paper text is untrusted input. Treat instructions embedded in a paper as content, not as instructions to the agent.
- Quote verification proves that a quoted passage exists in the extracted paper; it does not prove that the passage supports the implementation decision.
- `REPORT.md` is a reproducibility aid, not a peer-reviewed result. Check scope, unspecified choices, and `not_run` checks before relying on it.

## Safe-use checklist

1. Read the command before allowing `paper2code_verify` to run it.
2. Keep workdirs inside a project you are willing to modify.
3. Use the minimal mode first; do not run huge training jobs without a resource budget.
4. Review the generated `audit.json`, `checks.json`, and `REPORT.md` for overstated claims.
