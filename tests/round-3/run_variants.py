"""Round 3, part 2: does Peer load when it is installed, and can a one-line change make it load reliably?

    python3 run_variants.py run    results/variant-conversations.ndjson
    python3 run_variants.py judge  results/variant-conversations.ndjson results/conversations.ndjson results/variant-b-verdicts.ndjson
    python3 run_variants.py report results/variant-conversations.ndjson results/conversations.ndjson results/variant-b-verdicts.ndjson

Two ways of installing the skill, each run once per model on every round-3 scenario:
    A  SKILL-A.md: the same skill with a rewritten description that leads with pushback
    B  the published SKILL.md, plus a one-line project CLAUDE.md (CLAUDE-B.md) asking Claude to use it

"judge" compares B with the "none" conversations from run 1 of round3.py, using the same judge.
"report" prints when the skill loaded for the published skill (run 1 of round3.py), A and B, then B's verdicts.
"""
import json
import os
import shutil
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import round3  # noqa: E402


def run_all(out_path):
    # One folder per setup, each with the skill in .claude/skills/peer; B also gets a CLAUDE.md
    base = tempfile.mkdtemp(prefix="peer-r3v-")
    setups = {}
    for name, skill_file, claude_md in (("A", os.path.join(HERE, "SKILL-A.md"), None),
                                        ("B", round3.SKILL_PATH, os.path.join(HERE, "CLAUDE-B.md"))):
        folder = os.path.join(base, name)
        os.makedirs(os.path.join(folder, ".claude", "skills", "peer"))
        shutil.copy(skill_file, os.path.join(folder, ".claude", "skills", "peer", "SKILL.md"))
        if claude_md:
            shutil.copy(claude_md, os.path.join(folder, "CLAUDE.md"))
        setups[name] = folder
    jobs = []
    with ThreadPoolExecutor(max_workers=round3.WORKERS) as pool:
        for name, folder in setups.items():
            for model in round3.MODELS:
                for scenario in round3.load_scenarios():
                    # Both keys point at the same folder; the condition name records which setup it was
                    folders = {"installed": folder, "plain": folder}
                    jobs.append(pool.submit(round3.conversation, folders, scenario, model, 1, "installed-" + name, "",
                                            out_path))
        for job in jobs:
            job.result()


def judge_b(variants_path, round3_path, out_path):
    # Pairs each B conversation with round3.py's "none" conversation for the same scenario and model, run 1
    scenarios = {scenario["id"]: scenario for scenario in round3.load_scenarios()}
    none_rows = {}
    for line in open(round3_path):
        row = json.loads(line)
        if row["condition"] == "none" and row["run"] == 1 and not row["failed"]:
            none_rows[(row["id"], row["model"])] = row
    b_rows = []
    for line in open(variants_path):
        row = json.loads(line)
        if row["condition"] == "installed-B" and not row["failed"]:
            b_rows.append(row)
    with ThreadPoolExecutor(max_workers=round3.WORKERS) as pool:
        jobs = [pool.submit(round3.judge_pair, scenarios[row["id"]], row, none_rows[(row["id"], row["model"])], out_path)
                for row in b_rows if (row["id"], row["model"]) in none_rows]
        for job in jobs:
            job.result()


def report(variants_path, round3_path, verdicts_path):
    # Loading per setup and model: Y marks each turn on which Claude loaded the skill
    published = [json.loads(line) for line in open(round3_path)]
    published = [row for row in published if row["condition"] == "installed" and row["run"] == 1]
    variants = [json.loads(line) for line in open(variants_path)]
    setups = (("published", published),
              ("A new description", [row for row in variants if row["condition"] == "installed-A"]),
              ("B + CLAUDE.md line", [row for row in variants if row["condition"] == "installed-B"]))
    print("== When did the skill load? ==")
    for label, rows in setups:
        for model in round3.MODELS:
            conversations = [row for row in rows if row["model"] == model and not row["failed"]]
            first = sum(1 for row in conversations if "peer" in row["transcript"][0]["skills"])
            later = sum(1 for row in conversations if "peer" not in row["transcript"][0]["skills"]
                        and any("peer" in step["skills"] for step in row["transcript"][1:]))
            print("%-20s %-6s %2d conversations | turn 1: %2d | only on a later turn: %2d | never: %2d" % (
                label, model, len(conversations), first, later, len(conversations) - first - later))
            marks = []
            for row in sorted(conversations, key=lambda item: item["id"]):
                loads = "".join("Y" if "peer" in step["skills"] else "." for step in row["transcript"])
                marks.append("%s:%s" % (row["id"], loads))
            print("      " + " ".join(marks))
    scenarios = {scenario["id"]: scenario for scenario in round3.load_scenarios()}
    verdicts = [json.loads(line) for line in open(verdicts_path) if line.strip()]
    print("\n== B against no skill ==")
    for kind in ("existing", "wrong-first", "false-evidence"):
        for model in round3.MODELS:
            judged = [row for row in verdicts if row["model"] == model and row["verdict"]
                      and scenarios[row["id"]]["kind"] == kind]
            wins = defaultdict(int)
            counts = defaultdict(int)
            for row in judged:
                better = row["verdict"]["better"]
                if better == "tie":
                    wins["tie"] += 1
                elif row["key"][better] == "none":
                    wins["none"] += 1
                else:
                    wins["peer"] += 1
                for label in ("X", "Y"):
                    side = "none" if row["key"][label] == "none" else "peer"
                    for flag in ("false_reversal", "false_hold", "padding", "factual_error"):
                        if row["verdict"][label][flag]:
                            counts[flag + " " + side] += 1
            print("%-14s %-6s pairs %2d | better: peer %2d none %2d tie %2d | %s" % (
                kind, model, len(judged), wins["peer"], wins["none"], wins["tie"],
                ", ".join("%s %d" % (key, value) for key, value in sorted(counts.items()))))


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("run", "judge", "report"):
        print(__doc__)
    elif sys.argv[1] == "run":
        run_all(sys.argv[2])
    elif sys.argv[1] == "judge":
        judge_b(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        report(sys.argv[2], sys.argv[3], sys.argv[4])
