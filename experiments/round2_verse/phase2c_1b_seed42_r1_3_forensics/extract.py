"""Offline join on immutable receipt, bound image, patch, occurrence and request bytes."""

from gate import *
import sqlite3, sys, tempfile, contextlib
from collections import Counter, defaultdict
from itertools import groupby

TRAIN = "2550c1063c29 3cf0ad496a8d 573d65b0d8d5 79649db83664 ce6291605775".split()
VAL = "0dff0bfa0b26 35e46ee938fd 8bdff031d313 b975a9950c5f fdf8bc147263".split()
TAGS = ["S0", "R1", "R2", "R3"]
SNAP = ROOT / "work/round2_verse/phase2b_rev12/verse-rev12-zero-v1/bundle"


def size(s):
    return len(s.encode())


def tool(c):
    low = c.lower()
    if re.search(r"pytest|unittest|\btox\b|\bmake test\b", low):
        return "test_runner"
    if re.search(
        r'write_text|writelines|\.write\(|sed -i|apply_patch|cat\s*>|patch -|git apply|open\([^\n]+,[ ]*["\x27]w',
        low,
    ):
        return "edit"
    if re.search(r"git (diff|status|show)", low):
        return "version_check"
    if re.search(r"python[0-9.]*\s+[^-\s;|]+\.py", low):
        return "script"
    if re.search(r"\b(grep|rg|cat|sed|ls|find|head|tail|awk|wc)\b", low):
        return "inspect"
    if "python" in low:
        return "inline_or_other_script"
    return "other"


def category(passed, patch, log):
    if passed:
        return "passed"
    if not patch:
        return "empty_patch"
    for pattern, name in [
        (r"patch does not apply|corrupt patch|patch failed:", "patch_apply_error"),
        (
            r"SyntaxError:|ImportError:|ModuleNotFoundError:|IndentationError:",
            "syntax_or_import_error",
        ),
        (
            r"AssertionError|: assert |E +assert |Failed: DID NOT RAISE",
            "assertion_failure",
        ),
        (r"TimeoutExpired|timed out after", "timeout"),
    ]:
        if re.search(pattern, log):
            return name
    return (
        "runtime_error"
        if re.search(r"\w+Error:|Exception:", log)
        else "unclassified_test_failure"
    )


def manifest(files, dirs, root):
    return sha(
        json.dumps(
            dict(
                files={k: dict(mode=m, sha256=sha(b)) for k, (m, b) in files.items()},
                directories=dirs,
                root_mode=root,
            ),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    )


def harness(u, path, expected):
    files = {
        n[len(path) :]: (420, data(u, n)) for n in u.getnames() if n.startswith(path)
    }
    dirs = {
        k: 493
        for k in ["harness_code", "middleware", "skills", "subagents", "tool_notes"]
    }
    modes = [m for m in (511, 493, 448) if manifest(files, dirs, m) == expected]
    assert len(modes) == 1, expected[:10]
    return tree(files, dirs), {k: v.decode() for k, (_, v) in files.items()}


def wire(t, u, i, prior):
    (name,) = [n for n in u.getnames() if n.endswith(".sqlite") and n.count("/") == 1]
    with tempfile.TemporaryDirectory(dir=W) as d:
        path = Path(d) / "ledger"
        path.write_bytes(data(u, name))
        with contextlib.closing(
            sqlite3.connect("file:" + str(path) + "?immutable=1", uri=True)
        ) as db:
            assert db.execute("pragma integrity_check").fetchone() == ("ok",)
            events = db.execute(
                "select id,role,used,state,metadata from events order by rowid"
            ).fetchall()
    if i in (7, 9):
        assert events[: len(prior)] == prior
    calls = defaultdict(list)
    coaches = defaultdict(list)
    for rid, role, tokens, state, meta in events[len(prior) if i in (7, 9) else 0 :]:
        m = json.loads(meta)
        raw = data(u, "output/provider/" + rid + ".json")
        assert (
            state == "settled"
            and tokens == m["usage"]["total_tokens"]
            and sha(raw) == m["wire_sha256"]
        )
        r = json.loads(raw)
        ms = r["messages"]
        if role == "provider_probe":
            continue
        assert r["temperature"] == 0
        if role == "executor":
            calls[sha(ms[1]["content"].encode())].append(
                dict(
                    system=sha(ms[0]["content"].encode()),
                    tokens=tokens,
                    first=len(ms) == 2,
                    start=m["reserved_unix"],
                    end=m["settled_unix"],
                    model=r["model"],
                    request_sha=sha(raw),
                )
            )
        else:
            coaches[role].append(
                dict(system=ms[0]["content"], request_sha=sha(raw), tokens=tokens)
            )
    return events, calls, coaches


def parse(judge, inst, text):
    seg = judge._between_sentinels(text)
    counts = judge._summary_counts(seg)
    nodes = judge._parse_pytest_log(inst, text)
    assert nodes or counts
    return (
        bool(judge._resolved_from_log(inst, text)),
        {k + "_tests": counts.get(k, 0) for k in ("passed", "failed", "error")},
        nodes,
        seg,
    )


def episode(x, r, role, req, log, parsed, tree_hash):
    passed, counts, nodes, seg = parsed
    steps = x["steps"]
    last = steps[-1]
    patch = x["patch"]
    assert (
        len(req) == x["turns"] == len(steps)
        and req[0]["first"]
        and sum(v["first"] for v in req) == 1
    )
    assert all(v["system"] == sha(x["transcript"][0]["content"].encode()) for v in req)
    hit = last["kind"] == "repetitive_tool_loop_cap"
    loop = {k: last[k] for k in ("kind", "consecutive", "total")} if hit else None
    wall = any(
        m.get("content") == "(episode wall-clock cap hit)" for m in x["transcript"]
    )
    normal = not hit and x["turns"] < 100 and not wall
    assert normal == r.get("normal_completion", normal) and loop == r.get("loop_cap"), (
        normal,
        r.get("normal_completion"),
        loop,
        r.get("loop_cap"),
        last["kind"],
    )
    cmds = [(j + 1, c) for j, s in enumerate(steps) for c in s["commands"]]
    obs = [o for s in steps for o in s["observations"]]
    kinds = Counter(tool(c) for _, c in cmds)

    def first(k):
        return next((j for j, c in cmds if tool(c) == k), None)

    stop = (
        "loop_cap"
        if hit
        else "wall_clock"
        if wall
        else "submit"
        if last["kind"] == "submit"
        else "max_turns"
        if len(steps) == 100
        else last["kind"]
    )
    return dict(
        slot=r["slot"],
        passed=passed,
        normal_completion=normal,
        loop_cap=loop,
        turns=len(steps),
        executor_calls=len(req),
        executor_tokens=sum(v["tokens"] for v in req),
        wall_seconds=round(
            (role["exited_monotonic_ns"] - role["started_monotonic_ns"]) / 1e9, 3
        ),
        patch_bytes=size(patch),
        stop_reason=stop,
        pytest_outcome_category=category(passed, patch, seg),
        **counts,
        harness_sha256=tree_hash,
        tool_counts=dict(kinds),
        first_edit_signal=first("edit"),
        first_test_runner=first("test_runner"),
        loop_action=tool(last["commands"][-1]) if hit else None,
        repeat_count=max(Counter(c for j, c in cmds).values(), default=0),
        local_failed_output_turns=sum(
            bool(re.search(r"\d+ failed|AssertionError|Traceback [(]|Error:", o))
            for o in obs
        ),
        changed_files=len(re.findall("^diff --git ", patch, re.M)),
    )


def extract():
    snapshots = check()
    sys.path.insert(0, str(SNAP / "patched"))
    from verse.runtime import swe_judge as judge

    private = dict(states=snapshots, trees={}, tasks={}, coaches={}, episodes={})
    previous = []
    for i, stage in [(2, 0), (4, 1), (5, 2), (7, 3), (9, 3)]:
        with (
            tar(archive(i).read_bytes()) as t,
            tar(data(t, "worker/results.tar.gz")) as u,
        ):
            assert (
                data(t, "submitted/patched/verse/runtime/swe_judge.py")
                == Path(judge.__file__).read_bytes()
            )
            receipts = obj(t, "public/grade_receipts.json")
            events, calls, coaches = wire(t, u, i, previous)
            previous = events
            roles = {}
            for n in u.getnames():
                if n.startswith("output/e/") and n.endswith("/roles.private.json"):
                    for row in obj(u, n):
                        roles[n.rsplit("/", 1)[0] + "/" + row["run"]] = row
            remaining = list(receipts)
            for path, role in sorted(roles.items()):
                x = obj(u, path + "/output/actor_result.json")
                ep = obj(u, path + "/inputs/episode.json")
                if role["role"] != "executor":
                    kind = role["role"]
                    private["coaches"][str(i) + kind] = dict(
                        actor=x, episode=ep, wire=coaches[kind]
                    )
                    continue
                img = ep["public_instance"]["bound_image"]
                prefix = "output/episodes/" + receipts[0]["stage"] + "/"
                candidates = []
                for rr in remaining:
                    key = prefix + rr["slot"] + "/" + rr["slot"] + ".receipt.json"
                    if obj(u, key)["image"] == img:
                        candidates.append(rr)
                r = min(candidates, key=lambda v: v["slot"])
                remaining.remove(r)
                slot = r["slot"]
                loc = prefix + slot + "/"
                record = obj(u, loc + "decision.json")
                meta = data(u, loc + slot + ".receipt.json")
                proof = json.loads(meta)
                log = data(u, loc + slot + ".private.log")
                assert (
                    r["patch_sha256"]
                    == proof["patch_sha256"]
                    == sha(x["patch"].encode())
                )
                assert (
                    sha(log) == proof["log_sha256"] == r["log_sha256"]
                    and sha(meta + b"\n" + log) == r["checkpoint_sha256"]
                )
                case = record["case"]
                task = r["task_sha256"][:12]
                assert sha(case.encode()) == r["task_sha256"] and task in TRAIN + VAL
                z = obj(u, "output/private-records/" + case + ".json")
                info = {
                    k: z[k]
                    for k in (
                        "instance_id",
                        "repo",
                        "FAIL_TO_PASS",
                        "PASS_TO_PASS",
                        "base_commit",
                    )
                }
                assert (
                    private["tasks"].setdefault(task, info) == info
                    and z["base_commit"] == proof["head"]
                )
                inst = judge._as_instance(z)
                assert sha(inst["test_patch"].encode()) == proof["test_sha256"]
                assert (
                    sha(
                        judge._build_eval_script(
                            inst, inst["FAIL_TO_PASS"] + inst["PASS_TO_PASS"]
                        ).encode()
                    )
                    == proof["script_sha256"]
                )
                parsed = parse(judge, inst, log.decode(errors="replace"))
                assert parsed[0] == r["passed"] == record.get("passed", r["passed"])
                code = ep["expected_harness_tree_sha256"]
                h, files = harness(u, path + "/fresh-s0/", code)
                assert private["trees"].setdefault(h, files) == files
                group = calls[sha(x["transcript"][1]["content"].encode())]
                req = group[: x["turns"]]
                del group[: len(req)]
                metrics = episode(x, r, role, req, log, parsed, h)
                key = str(stage) + slot
                assert key not in private["episodes"]
                private["episodes"][key] = dict(
                    stage=stage,
                    slot=slot,
                    task=task,
                    case=case,
                    purpose=r.get("purpose", "baseline"),
                    metrics=metrics,
                    actor=x,
                    requests=req,
                    assembly=ep["system_prompt"],
                    manifest=code,
                    pytest_nodes=parsed[2],
                    failure_summary=[
                        l
                        for l in parsed[3].splitlines()
                        if re.search(
                            "^FAILED|^ERROR|^E +|: assert |: AssertionError", l
                        )
                    ][:100],
                )
            assert not remaining and not any(calls.values())
            print(i, "joined", len(receipts))
    assert len(private["tasks"]) == 10
    dump(W / "joined.json", private)


if __name__ == "__main__":
    extract()
