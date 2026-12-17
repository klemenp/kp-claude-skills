import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LIB = Path(os.environ["KP_GH_LIB_BIN"])
SEND = os.environ.get("KP_MSG_ME_SEND") or os.path.expanduser(
    "~/.claude/skills/kp-msg-me/scripts/send.sh")
GH_TIMEOUT_SECONDS = 30
# A helper that makes several GitHub calls of its own (milestone-gate.sh, item-outcome.sh).
HELPER_TIMEOUT_SECONDS = 300
PREAMBLE_TIMEOUT_SECONDS = 180
PR_LOOP_START_TIMEOUT_SECONDS = 600
# pr-loop.sh --wait may finish a close-out (merge, cleanup) after its own budget runs out.
PR_LOOP_WAIT_MARGIN_SECONDS = 600
DEFAULT_WAIT_MAX_SECONDS = 480
BUILD_TIMEOUT_MINUTES = 600
DEFAULT_MODEL = "opus"
DEFAULT_LOG_DIR = Path(os.environ.get("TMPDIR") or "/tmp")
# kp-gh-lib/NOTES.md § Audit gate: no seventh audit round runs for a milestone.
AUDIT_ROUND_CAP = 6
# The same defaults spec_pr_check.py applies when spec-sync.json names no specGlobs.
DEFAULT_SPEC_GLOBS = ["docs/specs/**/*.md", "specs/**/*.md", "SPEC*.md"]

EXIT_MERGED, EXIT_FAILED, EXIT_USAGE, EXIT_RUNNING, EXIT_STOPPED, EXIT_CAPACITY = range(6)
PREAMBLE_STOP_EXITS = (5, 6)
CHECKOUT_UNUSABLE = 5
LOCK_HELD = 3

HUMAN_GATED_TYPES = ("type:decision", "type:question", "type:conflict")
NOTIFY_OUTCOMES = ("blocked-on-dependency", "stalled-cross-milestone", "build-failed",
                   "pr-loop-failed")
REPAIR_ADVICE = ("fix the edge: re-run /kp-sync-spec-tasks (it pulls the blocker forward "
                 "into the dependent's milestone), or edit the marker to point at the "
                 "same-or-earlier-milestone item the dependent actually needs")

REPO = re.compile(r"[^/\s]+/[^/\s]+")
# A loosely matched start marker up to its end marker, or to the end of an unclosed body.
HUMAN_ONLY_FENCE = re.compile(
    r"<!--\s*human-only:start.*?(?:<!--\s*human-only:end\s*-->|\Z)", re.S)
SPEC_REF = re.compile(r"^[ \t]*spec-ref:[ \t]*(\S.*?)[ \t]*$", re.M)
CHILD_RESULT = re.compile(
    r"^exit=(\d+) capacity=(\S+)(?: reset='(.*)')? log=(.*)$", re.M)
LOOP_OUTCOME = re.compile(
    r"^outcome=(\S+)(?: reason='(.*?)')?(?: reset='(.*?)')? state=(\S+)$")
RUNNING_STATE = re.compile(r"^status: running state=(\S+)$", re.M)
KEY_VALUE = re.compile(r"(\w+)=(\S*)")

USAGE = """usage: task-loop.sh start <owner/repo> <n> [--project <number|owner/number|id>]
                   [--model <tier>] [--max-cycles <k>] [--spec-repo <owner/repo>]
                   [--log-dir <dir>] [--dry-run]
       task-loop.sh --wait <state-file> [--wait-max-sec <s>]"""


class Failure(Exception):
    """A read or launch failed outside the named outcomes; the state is left as it was (exit 1)."""


def usage():
    print(USAGE, file=sys.stderr)
    sys.exit(EXIT_USAGE)


def call(cmd, timeout=GH_TIMEOUT_SECONDS, cwd=None):
    """Run cmd and return the process whatever its exit code; a timeout or OSError fails."""
    cmd = [str(part) for part in cmd]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, cwd=cwd)
    except subprocess.TimeoutExpired:
        raise Failure(f"{' '.join(cmd[:3])} timed out after {timeout}s")
    except OSError as error:
        raise Failure(f"cannot run {cmd[0]}: {error}")


def run(cmd, timeout=GH_TIMEOUT_SECONDS, ok=(0,), cwd=None):
    proc = call(cmd, timeout, cwd)
    if proc.returncode not in ok:
        raise Failure(f"{' '.join(str(part) for part in cmd[:3])} exited {proc.returncode}: "
                      f"{message(proc)}")
    return proc


def message(proc):
    return proc.stderr.strip() or proc.stdout.strip()


def lib(name):
    return str(LIB / name)


def json_out(proc, what):
    try:
        return json.loads(proc.stdout)
    except ValueError as error:
        raise Failure(f"{what} printed no JSON: {error}")


def strip_fence(body):
    return HUMAN_ONLY_FENCE.sub("", body or "")


def int_arg(value, minimum):
    if not re.fullmatch(r"\d+", value or "") or int(value) < minimum:
        usage()
    return int(value)


# ---------------------------------------------------------------- state file

def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise Failure(f"cannot read the loop state {path}: {error}")


def save_state(state):
    path = Path(state["stateFile"])
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(state, indent=1) + "\n")
        tmp.replace(path)
    except OSError as error:
        raise Failure(f"cannot write the loop state {path}: {error}")


def note(state, line):
    state["reportLines"].append(line)


# ---------------------------------------------------------------- lock and notify

def lock_command(state, action):
    return [lib("run-lock.sh"), action, "--workspace", state["workspace"],
            f"{state['repoName']}-{state['issue']}"]


def release_lock(state):
    """A failed release is a report line and never changes the outcome."""
    if not state.get("lockHeld"):
        return
    state["lockHeld"] = False
    try:
        proc = call(lock_command(state, "release"))
    except Failure as error:
        note(state, f"lock release failed: {error}")
        return
    if proc.returncode != 0:
        note(state, f"lock release failed: run-lock.sh exited {proc.returncode}: {message(proc)}")


def notify_text(state, outcome, reason):
    item = f"{state['repoName']} #{state['issue']} \"{state.get('title') or ''}\""
    kind, _, target = outcome.partition(" ")
    if kind == "blocked-on-dependency":
        return f"{item}: blocked on {target} (not done) — land it first"
    if kind == "stalled-cross-milestone":
        return f"{item}: stalled on {target}, a blocker in a later milestone — {REPAIR_ADVICE}"
    if kind == "build-failed":
        return f"{item}: build failed, no PR — see {state.get('buildLog')}"
    return (f"{item}: pr-loop.sh failed ({reason}) — check it, then re-run "
            f"/kp-do-gh-task-loop {state['issue']}")


def notify(state, outcome, reason):
    """A failed send is a report line and never fails the run."""
    try:
        proc = call([SEND, notify_text(state, outcome, reason)])
    except Failure as error:
        note(state, f"notify failed: {error}")
        return
    if proc.returncode != 0:
        note(state, f"notify failed: send.sh exited {proc.returncode}")


# ---------------------------------------------------------------- outcomes

def finish(state, outcome, code, reason=""):
    release_lock(state)
    if outcome.split(" ", 1)[0] in NOTIFY_OUTCOMES:
        notify(state, outcome, reason)
    state.update(phase="done", outcome=outcome, exitCode=code, reason=reason)
    save_state(state)
    return report(state)


def report(state):
    title = f" \"{state['title']}\"" if state.get("title") else ""
    print(f"item: {state['repo']}#{state['issue']}{title}")
    print(f"project: {state['project']}")
    if state.get("modelSource"):
        print(f"model: {state['tier']} ({state['modelSource']})")
    for line in state["reportLines"]:
        print(line)
    if state.get("limitLine"):
        print("limit: " + state["limitLine"])
    line = f"outcome={state['outcome']}"
    if state.get("reason"):
        line += f" reason='{state['reason']}'"
    if state.get("reset"):
        line += f" reset='{state['reset']}'"
    print(f"{line} state={state['stateFile']}")
    return state["exitCode"]


def running(state):
    print(f"status: running state={state['stateFile']}")
    return EXIT_RUNNING


# ---------------------------------------------------------------- GitHub reads

def find_task_pr(state):
    proc = run([lib("find-task-pr.sh"), state["repo"], state["issue"]],
               timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    return json_out(proc, "find-task-pr.sh").get("pr")


def read_comments(state):
    proc = run(["gh", "issue", "view", state["issue"], "-R", state["repo"], "--json", "comments"])
    return json_out(proc, "gh issue view").get("comments") or []


def comment_decision(state, comments):
    """The lowest open human-gated issue in R that a "blocked on #<d>" comment names."""
    pattern = re.compile(rf"blocked on (?:{re.escape(state['repo'])})?#(\d+)", re.I)
    candidates = sorted({int(number) for comment in comments
                         for number in pattern.findall(comment.get("body") or "")})
    for number in candidates:
        proc = run(["gh", "issue", "view", number, "-R", state["repo"],
                    "--json", "state,labels"])
        issue = json_out(proc, "gh issue view")
        labels = {label["name"] for label in issue.get("labels") or []}
        if issue.get("state") == "OPEN" and labels & set(HUMAN_GATED_TYPES):
            return number
    return None


def blocking_decision(state, open_pr, comments):
    """The decision check: a find-blocking-decision.sh marker hit wins over a "blocked on" comment."""
    cmd = [lib("find-blocking-decision.sh"), state["repo"], "--issue", state["issue"]]
    if open_pr:
        cmd += ["--pr", open_pr]
    if state.get("specRef"):
        cmd += ["--spec-ref", state["specRef"]]
    proc = run(cmd, timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    decision = json_out(proc, "find-blocking-decision.sh").get("decision")
    return decision or comment_decision(state, comments)


def item_state(state):
    """Best effort: the report shows whether the close-out closed the item."""
    try:
        proc = call(["gh", "issue", "view", state["issue"], "-R", state["repo"],
                     "--json", "state", "-q", ".state"])
    except Failure as error:
        note(state, f"item state: unread ({error})")
        return
    note(state, f"item state: {proc.stdout.strip()}" if proc.returncode == 0
         else f"item state: unread ({message(proc)})")


def spec_repo(state):
    """--spec-repo, else specRepo in spec-sync.json, else this repo when it holds spec docs."""
    if state.get("specRepo"):
        return state["specRepo"]
    config_path = Path(state["checkout"]) / ".claude" / "spec-sync.json"
    config = {}
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text())
        except (OSError, ValueError) as error:
            raise Failure(f"cannot read {config_path}: {error}")
    if config.get("specRepo"):
        return config["specRepo"]
    checkout = Path(state["checkout"])
    globs = config.get("specGlobs") or DEFAULT_SPEC_GLOBS
    if any(next(checkout.glob(pattern), None) for pattern in globs):
        return state["repo"]
    return None


# ---------------------------------------------------------------- entry decision

def stop(outcome, reason=""):
    return {"action": "stop", "outcome": outcome, "reason": reason}


def entry_decision(state, issue, task_pr):
    """kp-gh-lib/SKILL.md § scripts/task-loop.sh: first match wins, keyed on GitHub state."""
    labels = {label["name"] for label in issue.get("labels") or []}
    pr_state = (task_pr or {}).get("state")
    if issue.get("state") == "CLOSED":
        if pr_state == "MERGED":
            return {"action": "pr", "pr": task_pr["number"],
                    "text": f"item closed, PR #{task_pr['number']} merged → close-out check"}
        return stop("closed-unmerged", "the item is closed with no merged PR")
    if "type:coding" not in labels:
        types = sorted(label for label in labels if label.startswith("type:"))
        return stop("not-coding", ", ".join(types) or "no type label")
    if "needs-contract" in labels:
        return stop("skipped: needs-contract", "the body does not meet the coding-item contract")
    blocked = blocker_decision(state)
    if blocked:
        return blocked
    open_pr = task_pr["number"] if pr_state == "OPEN" else None
    decision = blocking_decision(state, open_pr, issue.get("comments") or [])
    if decision:
        return stop(f"blocked-on-decision #{decision}", f"open human-gated issue #{decision}")
    gated = milestone_decision(state)
    if gated:
        return gated
    if task_pr:
        return {"action": "pr", "pr": task_pr["number"],
                "text": f"PR #{task_pr['number']} is {pr_state.lower()} → PR phase"}
    return {"action": "build", "text": "no PR → build"}


def blocker_decision(state):
    proc = call([lib("blocker-state.sh"), state["repo"], state["issue"]],
                timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    if proc.returncode != 0:
        return stop("milestone-gate-failed", f"blocker-state.sh: {message(proc)}")
    pending = [entry for entry in json_out(proc, "blocker-state.sh") if not entry.get("done")]
    stalled = [entry for entry in pending if entry.get("laterMilestone")]
    if stalled:
        blocker = stalled[0]["blocker"]
        note(state, f"repair: {REPAIR_ADVICE}")
        return stop(f"stalled-cross-milestone {blocker}",
                    f"{blocker} sits in a later milestone ({stalled[0].get('milestone')})")
    if pending:
        blocker = pending[0]["blocker"]
        return stop(f"blocked-on-dependency {blocker}",
                    f"{blocker} is {pending[0].get('state') or 'not done'}")
    return None


def milestone_decision(state):
    proc = call([lib("milestone-gate.sh"), "--project", state["project"], state["repo"],
                 state["issue"]], timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    if proc.returncode != 0:
        return stop("milestone-gate-failed", f"milestone-gate.sh: {message(proc)}")
    gate = json_out(proc, "milestone-gate.sh")
    for edge in gate.get("crossEdges") or []:
        note(state, f"cross-edge: {edge['issue']} ({edge.get('milestone')}) blocked by "
                    f"{edge['blockedBy']} ({edge.get('blockerMilestone')}) — stalls both milestones")
    milestone = gate.get("waitingOn")
    if not milestone:
        return None
    open_earlier = ", ".join(gate.get("openEarlier") or []) or "none"
    waiting = stop(f"waiting-on-milestone {milestone}", f"open: {open_earlier}")
    audit_needed = bool(gate.get("auditNeeded"))
    capped = (gate.get("auditRound") or 0) >= AUDIT_ROUND_CAP and (
        bool(gate.get("lastAuditFiled")) or audit_needed)
    if not (capped or audit_needed):
        return waiting
    repo = spec_repo(state)
    if not repo:
        return stop("audit: no spec repo", f"{milestone} needs an audit and no spec repo resolves")
    # The calling skill runs the audit round or files the audit-close decision from these.
    state["audit"] = {"milestone": milestone, "specRepo": repo, "round": gate.get("auditRound") or 0,
                      "lastAuditFiled": gate.get("lastAuditFiled") or []}
    if capped:
        return audit_close_decision(state, repo, milestone, waiting)
    return stop(f"audit-needed {milestone}", f"audit round {(gate.get('auditRound') or 0) + 1} "
                                             f"of {milestone} against {repo}")


def audit_close_decision(state, repo, milestone, waiting):
    """Round cap: any audit-close decision, open or closed, means it was raised already."""
    proc = run([lib("find-marker.sh"), repo, "audit-close", milestone, "--state", "all"],
               timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    hits = json_out(proc, "find-marker.sh")
    open_hits = sorted(hit["number"] for hit in hits if hit.get("state") == "OPEN")
    if open_hits:
        return stop(f"waiting-on-audit-close #{open_hits[0]}",
                    f"{repo}#{open_hits[0]} decides whether {milestone} closes")
    if not hits:
        return stop(f"audit-close-needed {milestone}",
                    f"{AUDIT_ROUND_CAP} audit rounds of {milestone}; file the audit-close decision in {repo}")
    answered = min(hit["number"] for hit in hits)
    waiting["reason"] += f"; audit-close decision {repo}#{answered} answered, items still open"
    return waiting


def describe_entry(decision):
    if decision["action"] != "stop":
        return decision["text"]
    return f"{decision['outcome']} — {decision['reason']}" if decision["reason"] else decision["outcome"]


# ---------------------------------------------------------------- build phase

def build_prompt(state):
    return f"/kp-do-gh-task {state['issue']} --project {state['project']}"


def launch_build(state):
    log = Path(state["logDir"]) / f"task-loop-{state['repoName']}-{state['issue']}-build.log"
    run([lib("run-child.sh"), "--log", log, "--cwd", state["checkout"], "--model",
         state["tier"], "--timeout-min", BUILD_TIMEOUT_MINUTES, "--", build_prompt(state)],
        ok=(EXIT_RUNNING,), cwd=state["checkout"])
    state.update(phase="build", buildLog=str(log))
    save_state(state)


def wait_child(log, budget):
    proc = run([lib("run-child.sh"), "--wait", log, "--wait-max-sec", max(budget, 1)],
               ok=(0, EXIT_RUNNING), timeout=max(budget, 1) + 60)
    if proc.returncode == EXIT_RUNNING:
        return None
    match = CHILD_RESULT.search(proc.stdout)
    if not match:
        raise Failure(f"run-child.sh --wait printed no result line: {proc.stdout.strip()}")
    return {"exit": int(match.group(1)), "capacity": match.group(2),
            "reset": match.group(3) or "", "log": match.group(4)}


def limit_line(log, reset):
    try:
        lines = Path(log).read_text(errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        if (reset and reset in line) or (not reset and "limit" in line.lower()):
            return line.strip()
    return ""


def build_done(state, result):
    """Build phase: capacity first, then the outcome from GitHub state, never from the log."""
    if result["capacity"] != "none":
        state.update(reset=result["reset"], limitLine=limit_line(state["buildLog"], result["reset"]))
        return finish(state, "capacity-limit", EXIT_CAPACITY,
                      f"{result['capacity']} in the build phase")
    state["buildExit"] = result["exit"]
    note(state, f"build: exit={result['exit']} log={state['buildLog']}")
    task_pr = find_task_pr(state)
    if task_pr:
        note_board_status(state)
        return start_pr(state, task_pr["number"])
    decision = blocking_decision(state, None, read_comments(state))
    if decision:
        return finish(state, f"blocked-on-decision #{decision}",
                      EXIT_STOPPED, f"the build raised #{decision}")
    return finish(state, "build-failed", EXIT_STOPPED, f"no PR after the build; log {state['buildLog']}")


def note_board_status(state):
    """A Status the build did not move to In review is reported; the PR is what drives on."""
    if not state.get("projectId"):
        return
    try:
        proc = call([lib("item-id.sh"), state["repo"], state["issue"], state["projectId"]],
                    timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    except Failure as error:
        note(state, f"board: Status unread ({error})")
        return
    if proc.returncode != 0:
        note(state, f"board: Status unread ({message(proc)})")
        return
    status = json_out(proc, "item-id.sh").get("status")
    if status != "In review":
        note(state, f"board: Status is {status or 'unset'}, not In review — the PR, not the board, drives the loop")


# ---------------------------------------------------------------- PR phase

def pass_through(state, stdout):
    """Keep pr-loop.sh's report lines verbatim; return its terminal outcome line."""
    outcome_line = ""
    for line in stdout.splitlines():
        if LOOP_OUTCOME.match(line):
            outcome_line = line
        elif line.startswith("limit: "):
            state["limitLine"] = line[len("limit: "):]
        elif line.strip() and not RUNNING_STATE.match(line):
            note(state, line)
    if outcome_line:
        note(state, f"pr-loop: {outcome_line}")
    return LOOP_OUTCOME.match(outcome_line) if outcome_line else None


def start_pr(state, pr):
    """PR phase start: None while the loop runs, else the exit code of the finished run."""
    state["pr"] = pr
    cmd = [lib("pr-loop.sh"), "start", state["repo"], pr, "--project", state["project"],
           "--model", state["tier"]]
    if state.get("maxCycles") is not None:
        cmd += ["--max-cycles", state["maxCycles"]]
    proc = call(cmd, timeout=PR_LOOP_START_TIMEOUT_SECONDS, cwd=state["checkout"])
    if proc.returncode == EXIT_RUNNING:
        match = RUNNING_STATE.search(proc.stdout)
        if not match:
            return finish(state, "pr-loop-failed", EXIT_STOPPED,
                          f"pr-loop.sh start printed no state file: {proc.stdout.strip()}")
        state.update(phase="pr", prLoopState=match.group(1), prLoopRetries=0)
        save_state(state)
        return None
    loop = pass_through(state, proc.stdout)
    if proc.returncode == EXIT_MERGED:
        item_state(state)
        return finish(state, "merged", EXIT_MERGED, f"PR #{pr} merged before the loop started")
    if proc.returncode == EXIT_STOPPED and loop:
        return finish(state, loop.group(1), EXIT_STOPPED, loop.group(2) or "")
    return finish(state, "pr-loop-failed", EXIT_STOPPED,
                  f"pr-loop.sh start exited {proc.returncode}: {message(proc)}")


def wait_pr(state, budget):
    """PR phase wait: the exit code, or None when a failed --wait is re-issued once."""
    proc = call([lib("pr-loop.sh"), "--wait", state["prLoopState"], "--wait-max-sec", max(budget, 1)],
                timeout=max(budget, 1) + PR_LOOP_WAIT_MARGIN_SECONDS, cwd=state["checkout"])
    if proc.returncode == EXIT_RUNNING:
        state["prLoopRetries"] = 0
        save_state(state)
        return running(state)
    if proc.returncode == EXIT_FAILED and state.get("prLoopRetries", 0) < 1:
        state["prLoopRetries"] = state.get("prLoopRetries", 0) + 1
        note(state, f"pr-loop.sh --wait exited 1, re-issued once: {message(proc)}")
        save_state(state)
        return None
    loop = pass_through(state, proc.stdout)
    if proc.returncode == EXIT_CAPACITY:
        state["reset"] = loop.group(3) if loop and loop.group(3) else ""
        return finish(state, "capacity-limit", EXIT_CAPACITY,
                      (loop.group(2) if loop else "") or "a pr-loop.sh child hit the limit")
    if proc.returncode in (EXIT_MERGED, EXIT_STOPPED):
        return pr_outcome(state)
    return finish(state, "pr-loop-failed", EXIT_STOPPED,
                  f"pr-loop.sh --wait exited {proc.returncode}: {message(proc)}")


def pr_outcome(state):
    """PR phase outcome: the outcome from GitHub state through item-outcome.sh."""
    proc = call([lib("item-outcome.sh"), state["repo"], "--pr", state["pr"]],
                timeout=HELPER_TIMEOUT_SECONDS, cwd=state["checkout"])
    if proc.returncode != 0:
        return finish(state, "outcome-read-failed", EXIT_STOPPED, f"item-outcome.sh: {message(proc)}")
    fields = dict(KEY_VALUE.findall(proc.stdout.strip()))
    outcome = fields.get("outcome")
    if outcome == "merged":
        item_state(state)
        return finish(state, "merged", EXIT_MERGED, f"PR #{state['pr']} merged")
    if outcome == "blocked-on-decision":
        return finish(state, f"blocked-on-decision #{fields.get('decision')}", EXIT_STOPPED,
                      f"PR #{state['pr']} is blocked on #{fields.get('decision')}")
    if outcome == "parked":
        return finish(state, "parked", EXIT_STOPPED,
                      f"PR #{state['pr']} mergeStateStatus={fields.get('mergeStateStatus')}")
    if outcome == "pr-closed":
        return finish(state, "pr-closed", EXIT_STOPPED, f"PR #{state['pr']} closed unmerged")
    return finish(state, "outcome-read-failed", EXIT_STOPPED,
                  f"item-outcome.sh printed {proc.stdout.strip()!r}")


# ---------------------------------------------------------------- entry points

def wait(state_file, wait_max):
    state = load_state(state_file)
    deadline = time.monotonic() + wait_max
    while True:
        if state["phase"] == "done":
            return report(state)
        budget = int(deadline - time.monotonic())
        if budget <= 0:
            return running(state)
        if state["phase"] == "build":
            result = wait_child(state["buildLog"], budget)
            if result is None:
                return running(state)
            code = build_done(state, result)
        else:
            code = wait_pr(state, budget)
        if code is not None:
            return code


def parse_start(argv):
    if len(argv) < 2:
        usage()
    repo, issue = argv[0], argv[1]
    if not REPO.fullmatch(repo) or not re.fullmatch(r"\d+", issue):
        usage()
    options = {"repo": repo, "issue": int(issue), "project": None, "model": None,
               "maxCycles": None, "specRepo": None, "logDir": str(DEFAULT_LOG_DIR),
               "dryRun": False}
    rest = argv[2:]
    while rest:
        flag = rest.pop(0)
        if flag == "--dry-run":
            options["dryRun"] = True
            continue
        if not rest:
            usage()
        value = rest.pop(0)
        if flag == "--project" and value:
            options["project"] = value
        elif flag == "--model" and value:
            options["model"] = value
        elif flag == "--max-cycles":
            options["maxCycles"] = int_arg(value, 0)
        elif flag == "--spec-repo" and REPO.fullmatch(value):
            options["specRepo"] = value
        elif flag == "--log-dir" and value:
            options["logDir"] = str(Path(value).resolve())
        else:
            usage()
    return options


def ensure_checkout():
    """The primary checkout's path, or None (stderr passed on) when this is not one."""
    proc = call([lib("ensure-checkout.sh"), "--here", "--no-fetch"])
    if proc.returncode == CHECKOUT_UNUSABLE:
        sys.stderr.write(proc.stderr)
        return None
    if proc.returncode != 0:
        raise Failure(f"ensure-checkout.sh exited {proc.returncode}: {message(proc)}")
    sys.stderr.write(proc.stderr)
    lines = proc.stdout.strip().splitlines()
    if not lines:
        raise Failure("ensure-checkout.sh printed no path")
    return Path(lines[-1])


def run_preamble(options, checkout):
    """The preamble JSON, or None (stderr passed on) on a guard or project failure."""
    cmd = [lib("preamble.sh"), "--issue", options["issue"]]
    if options["project"]:
        cmd += ["--project", options["project"]]
    proc = call(cmd, timeout=PREAMBLE_TIMEOUT_SECONDS, cwd=checkout)
    sys.stderr.write(proc.stderr)
    if proc.returncode in PREAMBLE_STOP_EXITS:
        return None
    if proc.returncode != 0:
        raise Failure(f"preamble.sh exited {proc.returncode}")
    return json_out(proc, "preamble.sh")


def board_notes(preamble):
    nulls = [name for name, value in (("project id", preamble["project"].get("id")),
                                      ("Status field", preamble.get("status")),
                                      ("board item", preamble.get("itemId"))) if not value]
    return [f"board: {', '.join(nulls)} unresolved — Status reads skipped"] if nulls else []


def take_lock(state):
    """None once the lock is held, else the exit code of already-running / lock-failed."""
    proc = call(lock_command(state, "acquire"))
    first = (proc.stdout.strip().splitlines() or [""])[0]
    if proc.returncode == 0:
        state["lockHeld"] = True
        if "takeover=" in first:
            note(state, first[first.index("takeover="):])
        return None
    if proc.returncode == LOCK_HELD:
        held = dict(KEY_VALUE.findall(first))
        where = f"log {held['log']}" if held.get("log") else f"session {held.get('session')}"
        note(state, first)
        state.update(outcome="already-running", exitCode=EXIT_STOPPED,
                     reason=f"pid {held.get('pid')} started {held.get('started')}, {where}")
    else:
        state.update(outcome="lock-failed", exitCode=EXIT_STOPPED,
                     reason=f"run-lock.sh exited {proc.returncode}: {message(proc)}")
    return report(state)


def dry_run_lock(state):
    proc = call(lock_command(state, "status"))
    line = message(proc)
    if line.startswith("held "):
        line += f" — would stop: already-running (pid {dict(KEY_VALUE.findall(line)).get('pid')})"
    note(state, f"lock: {line}")


def read_issue(state):
    proc = run(["gh", "issue", "view", state["issue"], "-R", state["repo"], "--json",
                "number,title,body,labels,state,url,comments"])
    issue = json_out(proc, "gh issue view")
    state["title"] = issue.get("title") or ""
    spec_ref = SPEC_REF.search(strip_fence(issue.get("body")))
    state["specRef"] = spec_ref.group(1) if spec_ref else None
    labels = sorted(label["name"] for label in issue.get("labels") or [])
    model_labels = [label[len("model:"):] for label in labels if label.startswith("model:")]
    if state["modelSource"]:
        return issue
    if model_labels:
        state.update(tier=model_labels[0], modelSource=f"label model:{model_labels[0]}")
    else:
        state.update(tier=DEFAULT_MODEL, modelSource="no model label")
    return issue


def would_launch(state, decision):
    if decision["action"] == "build":
        return f"would launch: build child \"{build_prompt(state)}\" at {state['tier']}"
    if decision["action"] == "pr":
        cycles = f" --max-cycles {state['maxCycles']}" if state.get("maxCycles") is not None else ""
        return (f"would launch: pr-loop.sh start {state['repo']} {decision['pr']} "
                f"--project {state['project']} --model {state['tier']}{cycles}")
    return f"would launch: nothing (would stop: {decision['outcome']})"


def start(options):
    checkout = ensure_checkout()
    if checkout is None:
        return EXIT_USAGE
    preamble = run_preamble(options, checkout)
    if preamble is None:
        return EXIT_USAGE
    if (preamble.get("repo") or "").lower() != options["repo"].lower():
        print(f"task-loop.sh: {options['repo']} is not this checkout's repo "
              f"({preamble.get('repo')}); run from its primary checkout", file=sys.stderr)
        return EXIT_USAGE
    repo_name = options["repo"].split("/")[1]
    state = {"stateFile": str(Path(options["logDir"]) /
                              f"task-loop-{repo_name}-{options['issue']}.state.json"),
             "repo": preamble["repo"], "repoName": repo_name, "issue": options["issue"],
             "project": f"{preamble['project']['owner']}/{preamble['project']['number']}",
             "projectId": preamble["project"].get("id"), "workspace": str(checkout.parent),
             "checkout": str(checkout), "tier": options["model"],
             "modelSource": "--model" if options["model"] else None, "specRepo": options["specRepo"],
             "maxCycles": options["maxCycles"], "logDir": options["logDir"], "phase": "entry",
             "reportLines": board_notes(preamble), "lockHeld": False, "prLoopRetries": 0}
    if options["dryRun"]:
        return dry_run(state)
    code = take_lock(state)
    if code is not None:
        return code
    try:
        Path(options["logDir"]).mkdir(parents=True, exist_ok=True)
        return begin(state)
    except Failure:
        release_lock(state)
        raise


def begin(state):
    issue = read_issue(state)
    decision = entry_decision(state, issue, find_task_pr(state))
    note(state, f"entry: {describe_entry(decision)}")
    if decision["action"] == "stop":
        return finish(state, decision["outcome"], EXIT_STOPPED, decision["reason"])
    if decision["action"] == "pr":
        code = start_pr(state, decision["pr"])
        return running(state) if code is None else code
    launch_build(state)
    return running(state)


def dry_run(state):
    dry_run_lock(state)
    issue = read_issue(state)
    decision = entry_decision(state, issue, find_task_pr(state))
    note(state, f"entry: {describe_entry(decision)}")
    note(state, would_launch(state, decision))
    note(state, f"state file: {state['stateFile']} (not written on --dry-run)")
    state.update(outcome="dry-run", exitCode=EXIT_MERGED,
                 reason=decision["outcome"] if decision["action"] == "stop" else decision["action"])
    return report(state)


def main(argv):
    if argv[:1] == ["start"]:
        return start(parse_start(argv[1:]))
    if argv[:1] == ["--wait"] and len(argv) in (2, 4):
        wait_max = DEFAULT_WAIT_MAX_SECONDS
        if len(argv) == 4:
            if argv[2] != "--wait-max-sec":
                usage()
            wait_max = int_arg(argv[3], 1)
        return wait(argv[1], wait_max)
    usage()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Failure as error:
        print(f"task-loop.sh: {error}", file=sys.stderr)
        sys.exit(EXIT_FAILED)
