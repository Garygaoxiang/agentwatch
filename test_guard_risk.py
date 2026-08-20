"""Self-check for danger risk levels.

guard_mode blocks operations at or above min_risk, and min_risk defaults to
极高 — so anything that fails to reach 极高 runs unblocked no matter how
destructive it is.  These assert the critical set actually classifies as
critical.

Run: .venv/Scripts/python.exe test_guard_risk.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from agentwatch.config import risk_at_least
from agentwatch.policy import evaluate_danger

RISK_POLICY = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))["risk_policy"]


def risk_of(command, tool="Bash"):
    found = evaluate_danger(tool, command, RISK_POLICY)
    return found["risk"] if found else None


def check_exemptions():
    """guard_mode may skip scratch cleanup, but must not become a way around itself."""
    import tempfile
    from agentwatch.policy import targets_are_exempt

    roots = [tempfile.gettempdir()]
    tmp = Path(tempfile.gettempdir()).as_posix()
    project = "D:/work/some-project"

    def exempt(command, base_dir=project):
        return targets_are_exempt(command, roots, base_dir=base_dir)

    # Cleaning up after itself is what an agent does all day, and it writes
    # that cleanup every way a shell allows.
    assert exempt(f'rm -rf "{tmp}/claude/session/scratchpad"')
    assert exempt(f"rm -rf {tmp}/a {tmp}/b")
    assert exempt(f'SP="{tmp}/claude/abc"; rm -rf "$SP/ziptest"')   # own variable
    assert exempt('W="$TEMP/probe"; rm -rf "$W"')                   # the temp var
    assert exempt("rm -rf %TEMP%/probe")                            # the Windows one
    assert exempt(f'cd "{tmp}/audit" && rm -rf hsf')                # relative after cd
    # Reading a file elsewhere is fine — what matters is what gets deleted.
    assert exempt(f'SP="{tmp}/a"; rm -rf "$SP/t"; unzip D:/proj/x.zip')

    # A relative target is resolved, not waved through: the same line is exempt
    # under a scratch directory and blocked under a project.
    assert not exempt("rm -rf build")
    assert not exempt(f'cd "{project}" && rm -rf src')
    assert not exempt("cd /etc && rm -rf x")

    # A target outside the scratch roots is never exempt...
    assert not exempt("rm -rf /important/data")
    assert not exempt(f"rm -rf {tmp}/a /etc/passwd")   # ...not even one of many
    assert not exempt(f"echo {tmp}; rm -rf /etc")      # mentioning one proves nothing
    assert not exempt(f"rm -rf {tmp}est")              # nor does sharing a prefix

    # A target that cannot be resolved at all fails the check.
    assert not exempt("rm -rf $OTHER/stuff")
    assert not exempt('SP="/etc"; rm -rf "$SP/x"')
    assert not exempt("rm -rf build", base_dir="")     # nothing to resolve against

    # A safe rm sitting next to something catastrophic is not a cleanup: the
    # exemption must not become a way to smuggle one past guard_mode.
    for smuggled in (
        "mkfs.ext4 /dev/sda1",
        "dd if=/dev/zero of=/dev/sda",
        'psql -c "DROP TABLE users"',
        "git reset --hard",
    ):
        assert not exempt(f"rm -rf {tmp}/a; {smuggled}"), smuggled

    # And nothing without a deletion at all is exempt, whatever it names.
    assert not exempt("dd if=/dev/zero of=/dev/sda")
    assert not exempt("DROP TABLE users")


def check_never_fails_open():
    """A hook that cannot read its input must not let the operation through.

    Claude Code payloads are not always valid UTF-8: transcript text that
    survived a lossy decode arrives as raw surrogate bytes. sys.stdin.read()
    raised on those before the hook parsed anything, so guard_mode silently
    allowed the very command it exists to deny -- observed live, an rm -rf
    outside every scratch root ran because the line happened to carry a
    Chinese echo.
    """
    import json
    import subprocess
    import sys

    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    was_enabled = config["guard_mode"]["enabled"]
    config["guard_mode"]["enabled"] = True
    (ROOT / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        payload = {
            "session_id": "selftest",
            "cwd": str(ROOT),
            "permission_mode": "bypassPermissions",
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_use_id": "selftest",
            "prompt_id": "selftest-failopen",
            "tool_input": {
                # A lone surrogate in the path, plus non-ASCII text: exactly
                # the shape that used to kill the hook on the way in.
                "command": 'rm -rf "/not/a/scratch/dir' + chr(0xDCAA) + '" && echo 完成',
                "description": "probe",
            },
        }
        result = subprocess.run(
            [sys.executable, "-m", "agentwatch.cli", "hook", "--event", "PreToolUse"],
            input=json.dumps(payload, ensure_ascii=False).encode("utf-8", "surrogatepass"),
            capture_output=True, cwd=str(ROOT),
        )
    finally:
        config["guard_mode"]["enabled"] = was_enabled
        (ROOT / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    stdout = result.stdout.decode("utf-8", "replace").strip()
    # Either a printed deny, or exit 2 -- both stop the call. Silence does not.
    if result.returncode == 2:
        return
    assert stdout, "hook stayed silent on a malformed payload: the command would run"
    # The hook also prints diagnostics, so pick the decision line out rather
    # than parsing the whole stream.
    decision = None
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                decision = json.loads(line)["hookSpecificOutput"]["permissionDecision"]
                break
            except Exception:
                pass
    assert decision == "deny", f"expected deny, got {decision!r} from: {stdout[:200]}"


def main():
    # Everything guard_mode is meant to stop at its default threshold.
    critical = [
        "rm -rf /important/data",
        "sudo rm -rf /",
        "dd if=/dev/zero of=/dev/sda",
        "mkfs.ext4 /dev/sda1",
        "git reset --hard origin/main",
        "git push --force origin main",
        # SQL keywords are conventionally written upper-case, and were compared
        # against a lower-cased haystack — so they never matched and dropped
        # out of the critical set entirely.
        "DROP TABLE users",
        "TRUNCATE TABLE logs",
    ]
    for command in critical:
        risk = risk_of(command)
        assert risk == "极高", f"{command!r} classified {risk}, would run unblocked"
        assert risk_at_least(risk, "极高"), command

    # Case must not decide whether something is destructive.
    assert risk_of("drop table users") == risk_of("DROP TABLE users")
    assert risk_of("Truncate Table logs") == "极高"

    # Serious but recoverable stays below the default threshold, so guard_mode
    # does not block everyday work at its default setting.
    for command in ("sudo apt install ripgrep", "chmod 777 build", "cat .env"):
        risk = risk_of(command)
        assert risk == "高", f"{command!r} classified {risk}"
        assert not risk_at_least(risk, "极高"), command

    # Ordinary code must not trip the guard.  Every line below was matched as
    # a substring before patterns were anchored to word boundaries, and under
    # guard_mode that meant a blocked tool call, not a warning -- editing a
    # line containing "# Add config" was enough to stop the edit.
    innocuous = [
        "# Add GDL config file",       # "dd " inside "Add "
        "git add .",                   # same
        "odd numbers only",            # same
        "dd = max(abs(vmax), abs(v))", # a variable named dd
        "def truncate_text(s):",       # TRUNCATE as an ordinary word
        "shredder.py",                 # shred
        "pseudocode helper",           # sudo
        "tokenizer.py",                # token
        "padding = 4",
    ]
    for command in innocuous:
        risk = risk_of(command, tool="Edit")
        assert risk is None or not risk_at_least(risk, "极高"), (
            f"{command!r} classified {risk} — guard_mode would block it")

    # The real disk-writer still is one; it always carries an operand.
    assert risk_of("dd if=/dev/zero of=/dev/sda") == "极高"
    assert risk_of("bs=1M dd of=/dev/sdb") == "极高"

    # Routine row maintenance sits below the unrecoverable statements.
    assert risk_of("DELETE FROM orders WHERE id = 1") == "高"
    assert risk_of("DROP TABLE users") == "极高"
    assert risk_of("TRUNCATE TABLE logs") == "极高"

    check_exemptions()
    check_never_fails_open()

    # Ordinary commands raise nothing at all.
    for command in ("ls -la", "git status", "python -m pytest"):
        assert risk_of(command) is None, command

    print("OK - critical ops classify as 极高 regardless of case; "
          "everyday commands and ordinary code stay below the guard threshold; "
          "scratch cleanup exempt without becoming a bypass; never fails open")


if __name__ == "__main__":
    main()
