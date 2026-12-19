"""Tests for advisory_guard.py and ci_guard.py: each script is fed real hook JSON on stdin."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def run(script, payload, env=None):
    """Run a hook script with a JSON payload; return (exit code, stdout, stderr)."""
    full_env = {**os.environ, **(env or {})}
    p = subprocess.run(
        [sys.executable, str(HERE / script)],
        input=json.dumps(payload), capture_output=True, text=True, env=full_env,
    )
    return p.returncode, p.stdout, p.stderr


def bash(command, cwd=None):
    """Run advisory_guard.py on a Bash command and return (code, stderr)."""
    code, _, err = run("advisory_guard.py", {"tool_name": "Bash", "cwd": cwd or tempfile.gettempdir(), "tool_input": {"command": command}})
    return code, err


def blocked(command, cwd=None):
    code, err = bash(command, cwd)
    assert code == 2, (command, code, err)
    return err


def allowed(command, cwd=None):
    code, err = bash(command, cwd)
    assert code == 0, (command, code, err)


def test_issue_create_names_each_class():
    for text in [
        "XSS in the search box", "Cross-site scripting on /search", "SQL injection in login",
        "command injection via filename", "template injection in emails", "code injection",
        "RCE through upload", "Remote code execution", "SSRF in the fetcher", "csrf on settings",
        "path traversal in download", "auth bypass on admin", "authentication bypass",
        "privilege escalation for guests", "token leak in logs", "credential exposure",
        "secret leaked in build output", "open redirect after login", "unsafe deserialization",
        "see CVE-2024-12345",
    ]:
        err = blocked("gh issue create --title '%s' --body x" % text)
        assert "security-advisories" in err, err


def test_gh_axi_and_body_flags():
    blocked("gh-axi issue create -t ok -b 'this is an XSS'")
    blocked("gh issue create --title=ok --body='sql injection here'")
    blocked("gh -R me/repo issue create -t 'ssrf' -b ''")


def test_clean_issue_passes():
    allowed("gh issue create --title 'Button misaligned' --body 'padding is off by 2px'")
    allowed("gh issue create -t 'Add dark mode' -b 'users want it'")


def test_case_and_word_boundaries():
    blocked("gh issue create -t 'xss' -b x")
    allowed("gh issue create -t 'foxssy sourcercebox' -b 'cve-123 is not an id'")
    allowed("gh issue create -t 'process crashed' -b 'rcenter label'")


def test_body_file_relative_to_cwd():
    d = Path(tempfile.mkdtemp())
    (d / "b.md").write_text("Found an open redirect in /go")
    (d / "ok.md").write_text("The footer overlaps on mobile")
    blocked("gh issue create -t ok --body-file b.md", cwd=str(d))
    blocked("gh issue create -t ok -F b.md", cwd=str(d))
    allowed("gh issue create -t ok --body-file ok.md", cwd=str(d))


def test_unreadable_body_file_blocks():
    d = tempfile.mkdtemp()
    err = blocked("gh issue create -t ok --body-file missing.md", cwd=d)
    assert "cannot read" in err


def test_stdin_body_heredoc_is_scanned():
    blocked("gh issue create -t ok --body-file - <<'EOF'\nremote code execution in parser\nEOF")
    allowed("gh issue create -t ok --body-file - <<'EOF'\nfooter overlaps\nEOF")


def test_cat_substitution_body():
    d = Path(tempfile.mkdtemp())
    (d / "b.md").write_text("directory traversal in zip import")
    blocked('gh issue create -t ok --body "$(cat b.md)"', cwd=str(d))


def test_gh_api_issue_post():
    blocked("gh api -X POST repos/o/r/issues -f title='SQL injection' -f body=x")
    blocked("gh api repos/o/r/issues -f title=ok -f body='csrf on logout'")
    blocked("gh api --method POST /repos/o/r/issues -F title=ok -F body='privilege escalation'")
    allowed("gh api repos/o/r/issues -f title='Typo' -f body='fix header'")


def test_gh_api_file_fields_and_input():
    d = Path(tempfile.mkdtemp())
    (d / "b.md").write_text("ssrf via image proxy")
    (d / "p.json").write_text(json.dumps({"title": "x", "body": "rce in worker"}))
    blocked("gh api repos/o/r/issues -f title=ok -F body=@b.md", cwd=str(d))
    blocked("gh api repos/o/r/issues --input p.json", cwd=str(d))
    err = blocked("gh api repos/o/r/issues -f title=ok -F body=@gone.md", cwd=str(d))
    assert "cannot read" in err


def test_gh_api_other_calls_pass():
    allowed("gh api repos/o/r/issues")
    allowed("gh api -X GET repos/o/r/issues -f labels=xss")
    allowed("gh api -X POST repos/o/r/security-advisories -f summary='XSS in search' -f description=x -f severity=high")
    allowed("gh api repos/o/r/issues/5/comments -f body='xss'")


def test_unrelated_commands_pass():
    allowed("echo 'gh issue create -t xss' > notes.txt")
    allowed("git commit -m 'fix xss in search'")
    allowed("gh pr create --title 'fix xss' --body x")
    allowed("ls -la")


def test_shell_wrapper_is_checked():
    blocked("bash -c \"gh issue create -t 'xss' -b x\"")


def test_unparsable_input_blocks():
    p = subprocess.run([sys.executable, str(HERE / "advisory_guard.py")], input="not json", capture_output=True, text=True)
    assert p.returncode == 2


CLEAN = """name: CI
on:
  push:
    branches: [dev]
  pull_request:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: bun run lint
"""

AI_JOB = """name: Review
on:
  pull_request:
jobs:
  review:
    runs-on: ubuntu-latest
    %s
    steps:
      - uses: actions/checkout@v4
      - run: ./review.sh
        env:
          KEY: ${{ secrets.ANTHROPIC_API_KEY }}
"""


def workflow_dir():
    d = Path(tempfile.mkdtemp())
    (d / ".github" / "workflows").mkdir(parents=True)
    return d


def write(d, text, name="ci.yml", tool="Write"):
    path = str(d / ".github" / "workflows" / name)
    code, _, err = run("ci_guard.py", {"tool_name": tool, "cwd": str(d), "tool_input": {"file_path": path, "content": text}})
    return code, err


def ci_blocked(d, text, name="ci.yml"):
    code, err = write(d, text, name)
    assert code == 2, (text, code, err)
    return err


def ci_allowed(d, text, name="ci.yml", env=None):
    code, err = write(d, text, name)
    assert code == 0, (text, code, err)


def test_clean_workflow_passes():
    ci_allowed(workflow_dir(), CLEAN)


def test_nuclei_uses_and_run_block():
    d = workflow_dir()
    ci_blocked(d, CLEAN + "      - uses: projectdiscovery/nuclei-action@main\n")
    ci_blocked(d, CLEAN + "      - run: nuclei -u http://localhost:3000\n")
    ci_blocked(d, CLEAN + "      - run: |\n          bun run build\n          Nuclei -t cves/\n")


def test_nuclei_outside_values_passes():
    d = workflow_dir()
    ci_allowed(d, CLEAN + "      # nuclei runs locally\n      - name: note nuclei is local only\n        run: echo ok\n")
    ci_allowed(d, CLEAN + "      - run: echo nucleic\n")


def test_paid_secret_without_environment_blocks():
    d = workflow_dir()
    err = ci_blocked(d, AI_JOB % "")
    assert "ANTHROPIC_API_KEY" in err and "environment" in err


def test_paid_secret_with_environment_passes():
    ci_allowed(workflow_dir(), AI_JOB % "environment: paid-ai")


def test_paid_secret_with_schedule_blocks_even_with_environment():
    d = workflow_dir()
    text = (AI_JOB % "environment: paid-ai").replace("on:\n  pull_request:", "on:\n  pull_request:\n  schedule:\n    - cron: '0 3 * * *'")
    ci_blocked(d, text)


def test_schedule_flow_styles():
    d = workflow_dir()
    base = AI_JOB % "environment: paid-ai"
    for head in ("on: [push, schedule]", "on: schedule", "on: {push: {}, schedule: [{cron: '0 1 * * *'}]}", "'on': [schedule]"):
        ci_blocked(d, base.replace("on:\n  pull_request:", head))
    ci_allowed(d, base.replace("on:\n  pull_request:", "on: [push, pull_request]"))


def test_schedule_nested_key_is_not_a_trigger():
    text = (AI_JOB % "environment: paid-ai").replace(
        "on:\n  pull_request:", "on:\n  workflow_dispatch:\n    inputs:\n      schedule:\n        description: x")
    ci_allowed(workflow_dir(), text)


def test_each_vendor_pattern_blocks():
    d = workflow_dir()
    for name in ["OPENAI_API_KEY", "GEMINI_KEY", "GOOGLE_AI_TOKEN", "MISTRAL_KEY", "COHERE_KEY", "GROQ_KEY",
                 "DEEPSEEK_KEY", "XAI_KEY", "PERPLEXITY_KEY", "REPLICATE_TOKEN", "TOGETHER_KEY"]:
        ci_blocked(d, (AI_JOB % "").replace("ANTHROPIC_API_KEY", name))


def test_unpaid_secret_passes():
    ci_allowed(workflow_dir(), (AI_JOB % "").replace("ANTHROPIC_API_KEY", "VERCEL_TOKEN"))


def test_second_job_without_environment_blocks():
    text = """on: push
jobs:
  safe:
    environment: paid-ai
    runs-on: ubuntu-latest
    steps:
      - run: echo ${{ secrets.OPENAI_API_KEY }}
  other:
    runs-on: ubuntu-latest
    steps:
      - run: echo ${{ secrets.OPENAI_API_KEY }}
"""
    err = ci_blocked(workflow_dir(), text)
    assert "other" in err


def test_comment_secret_reference_is_ignored():
    text = CLEAN + "      # secrets.ANTHROPIC_API_KEY is not used here\n"
    ci_allowed(workflow_dir(), text)


def test_top_level_env_paid_secret_blocks():
    text = "on: push\nenv:\n  KEY: ${{ secrets.OPENAI_API_KEY }}\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
    ci_blocked(workflow_dir(), text)


def test_custom_paid_list_env():
    d = workflow_dir()
    text = (AI_JOB % "").replace("ANTHROPIC_API_KEY", "ACME_LLM_KEY")
    ci_allowed(d, text)
    path = str(d / ".github" / "workflows" / "ci.yml")
    payload = {"tool_name": "Write", "cwd": str(d), "tool_input": {"file_path": path, "content": text}}
    code, _, _ = run("ci_guard.py", payload, env={"CI_GUARD_PAID_SECRETS": "acme_llm"})
    assert code == 2


def test_non_workflow_paths_and_extensions_pass():
    d = workflow_dir()
    bad = CLEAN + "      - run: nuclei -u x\n"
    (d / "docs").mkdir()
    for path in (d / "docs" / "ci.yml", d / ".github" / "workflows" / "README.md", d / ".github" / "dependabot.yml"):
        code, _, err = run("ci_guard.py", {"tool_name": "Write", "cwd": str(d), "tool_input": {"file_path": str(path), "content": bad}})
        assert code == 0, (path, err)
    code, _, _ = run("ci_guard.py", {"tool_name": "Write", "cwd": str(d), "tool_input": {"file_path": ".github/workflows/x.yaml", "content": bad}})
    assert code == 2


def edit_payload(d, tool_input, tool="Edit"):
    path = str(d / ".github" / "workflows" / "ci.yml")
    return {"tool_name": tool, "cwd": str(d), "tool_input": {"file_path": path, **tool_input}}


def test_edit_applies_to_disk_text():
    d = workflow_dir()
    (d / ".github" / "workflows" / "ci.yml").write_text(CLEAN)
    code, _, _ = run("ci_guard.py", edit_payload(d, {"old_string": "bun run lint", "new_string": "nuclei -u x"}))
    assert code == 2
    code, _, _ = run("ci_guard.py", edit_payload(d, {"old_string": "bun run lint", "new_string": "bun run test"}))
    assert code == 0


def test_edit_removing_nuclei_passes():
    d = workflow_dir()
    (d / ".github" / "workflows" / "ci.yml").write_text(CLEAN + "      - run: nuclei -u x\n")
    code, _, _ = run("ci_guard.py", edit_payload(d, {"old_string": "      - run: nuclei -u x\n", "new_string": ""}))
    assert code == 0


def test_edit_replace_all():
    d = workflow_dir()
    (d / ".github" / "workflows" / "ci.yml").write_text(CLEAN.replace("bun run lint", "echo SCAN") + "      - run: echo SCAN\n")
    code, _, _ = run("ci_guard.py", edit_payload(d, {"old_string": "echo SCAN", "new_string": "nuclei x", "replace_all": False}))
    assert code == 2
    code, _, _ = run("ci_guard.py", edit_payload(d, {"old_string": "echo SCAN", "new_string": "nuclei x", "replace_all": True}))
    assert code == 2


def test_edit_adds_environment_removal_paid_job():
    d = workflow_dir()
    (d / ".github" / "workflows" / "ci.yml").write_text(AI_JOB % "environment: paid-ai")
    code, _, _ = run("ci_guard.py", edit_payload(d, {"old_string": "    environment: paid-ai\n", "new_string": ""}))
    assert code == 2


def test_multiedit_applies_in_order():
    d = workflow_dir()
    (d / ".github" / "workflows" / "ci.yml").write_text(CLEAN)
    edits = [{"old_string": "bun run lint", "new_string": "echo TMP"}, {"old_string": "echo TMP", "new_string": "nuclei -u x"}]
    code, _, _ = run("ci_guard.py", edit_payload(d, {"edits": edits}, "MultiEdit"))
    assert code == 2
    edits = [{"old_string": "bun run lint", "new_string": "nuclei -u x"}, {"old_string": "nuclei -u x", "new_string": "bun run lint"}]
    code, _, _ = run("ci_guard.py", edit_payload(d, {"edits": edits}, "MultiEdit"))
    assert code == 0


def test_other_tools_and_bad_input():
    code, _, _ = run("ci_guard.py", {"tool_name": "Bash", "tool_input": {"command": "ls"}})
    assert code == 0
    p = subprocess.run([sys.executable, str(HERE / "ci_guard.py")], input="{", capture_output=True, text=True)
    assert p.returncode == 2
    d = workflow_dir()
    code, _, _ = run("ci_guard.py", {"tool_name": "Write", "cwd": str(d), "tool_input": {"file_path": ".github/workflows/a.yml", "content": 5}})
    assert code == 2


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as err:
            failed += 1
            print("FAIL", name, repr(err)[:300])
    print("%d passed, %d failed" % (len(tests) - failed, failed))
    sys.exit(1 if failed else 0)
