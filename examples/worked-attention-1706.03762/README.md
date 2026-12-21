# Worked example: Attention Is All You Need (1706.03762)

This directory is a sample Paper2Code output: `contribution.md`, `audit.json`,
`REPORT.md`, `report.json`, `repo/`, and the check artifacts.

The full paper text (`paper.md` and `sections/`) is **not redistributed here** because
the arXiv paper uses the arXiv.org perpetual, non-exclusive license, not the
repository's MIT license. The report and audit retain short quotations with
attribution for review.

To fetch the paper and run the checks yourself from the plugin root:

```bash
python python/paper2code/cli.py fetch 1706.03762 --workdir paper2code_out/attention
```

Then use the resulting workdir with `paper2code_audit_check`,
`paper2code_anchor_check`, `paper2code_report`, and the generated `repo/` if you
want to reproduce the full verification flow.
