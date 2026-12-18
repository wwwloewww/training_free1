import pytest
from analyze import *


def result(p):
    return read(R / (p + ".json"))


def test_gate():
    states = check()
    assert (
        len(states) == 4
        and len([p for p in pins["frozen"] if p.endswith(".py") and "resume" in p]) == 5
    )
    assert states == read(W / "joined.json")["states"]
    assert result("authorization") == AUTH and all(
        v is False or type(v) == int and v == 0 for v in AUTH.values()
    )


def test_parser():
    assert category(False, "", "") == "empty_patch"
    assert category(False, "a", "x: assert 1") == "assertion_failure"
    assert category(False, "a", "IndexError:") == "runtime_error"
    assert category(False, "a", "ImportError:") == "syntax_or_import_error"
    assert category(True, "", "") == "passed"
    assert tool("python3 dummy.py") == "script"
    assert tool("grep x") == "inspect"


def test_retention():
    rows = churn(["", "a\na\nb\n", "a\nb\n", "a\na\nb\n"])
    assert rows[1]["surviving_by_stage"] == [3, 2, 2]
    assert rows[3]["added"] == 1 and rows[1]["to_g3"] == 2 / 3


def test_ast():
    sample = "import math\nclass Demo:\n def f(self,x):return x if x else 1"
    s = syntax(sample)
    assert s["imports"] == s["branches"] == 1 and s["functions"] == ["f(self, x)"]
    g = result("g_evolution_anatomy")
    assert [x["rule_bytes"] for x in g["hooks"]] == [0, 1524, 2372, 2231]
    assert sum(x[1]["surviving_by_stage"][-1] for x in g["files"].values()) == 59
    assert g["classification"]["bytes"] == dict(A=403, B=15361, C=168)
    assert (
        not any(g["instance_mentions"].values())
        and sum(map(len, g["repo_mentions"].values())) == 6
    )
    for p, body in check()[3]["g"].items():
        assert (
            "".join(l["text"] for l in read(W / "lines.json") if l["file"] == p) == body
        )


def flips(xs, ys):
    assert xs.keys() == ys.keys()
    return {k for k in xs if xs[k] != ys[k]}


def test_matrix():
    assert flips({"a": 0, "b": 1}, {"a": 1, "b": 1}) == {"a"}
    h = result("h_regression_anatomy")
    o = result("optimizer_behavior_audit")
    assert h["score"] == [[2, 2, 1, 1], [1, 1, 1, 0]]
    rows = [{k: v[n]["passed"] for k, v in h["matrix"].items()} for n in TAGS]
    assert [flips(a, b) for a, b in zip(rows, rows[1:])] == [
        set(),
        {TRAIN[1]},
        {VAL[-1]},
    ]
    assert all(x["retained"] == H for x in h["assets"])
    assert all(v["stop_reason"] == "max_turns" for v in h["matrix"][VAL[1]].values())
    assert [a["actions"][-1]["validated"] for a in o["chains"]] == [True, True, False]
    pairs = [p for p in o["matched"] if p["validation"]]
    assert len(pairs) == 10 and all(
        p["same_initial_request"] and not p["flip"] for p in pairs
    )
    assert sum(not p["same_patch"] for p in pairs) == 9
    assert (
        o["optional_calls"] == 0 and sum(o["control_cost_proxy_per_round"]) == 64533298
    )


def test_reconstruction():
    z = read(W / "joined.json")
    E = z["episodes"]
    assert len(E) == 82 and sum(e["purpose"] == "probe" for e in E.values()) == 42
    assert [
        sum(e["metrics"]["turns"] for e in E.values() if e["stage"] == i)
        for i in range(4)
    ] == [558, 903, 1114, 984]
    cases = [E[k] for k in ("2s005", "3s031", "3s034", "3s045")]
    assert (
        len(
            set.intersection(
                *[
                    {
                        n
                        for n, status in e["pytest_nodes"].items()
                        if "FAIL" in str(status)
                    }
                    for e in cases
                ]
            )
        )
        == 1
    )
    assert (
        len(
            {
                e["actor"]["patch"].splitlines()[0]
                for e in E.values()
                if e["task"] == TRAIN[1]
            }
        )
        == 1
    )
    for i in range(1, 4):
        a = result("optimizer_behavior_audit")["chains"][i - 1]
        assert sum(x.get("n", 0) for x in a["actions"]) == 14
        assert all(TRAIN[1] not in x.get("cases", {}) for x in a["actions"])
    assert result("g_evolution_anatomy")["tree_sha256"] == G


def blacklist(z):
    root = "/" + "testbed"
    banned = {
        "internal": {root},
        "repo": set(),
        "instance": set(),
        "node": set(),
        "path": set(),
        "case": set(),
    }
    for t in z["tasks"].values():
        banned["repo"].update((t["repo"], t["repo"].split("/")[-1]))
        banned["instance"].add(t["instance_id"])
        for n in t["FAIL_TO_PASS"] + t["PASS_TO_PASS"]:
            banned["node"].update(re.findall(r"\btest_[A-Za-z0-9_]+", n))
    for e in z["episodes"].values():
        banned["case"].add(e["case"])
        for n in e["pytest_nodes"]:
            banned["node"].update(re.findall(r"\btest_[A-Za-z0-9_]+", n))
            if "/" in n:
                banned["path"].add(n.split("::")[0])
        text = json.dumps(e["actor"])
        banned["path"].update(
            re.findall(re.escape(root) + r"/([\w./-]+/[\w.-]+\.py)\b", text)
        )
        banned["node"].update(
            re.findall(r"(?m)^\+\s*(?:async )?def\s+(\w{7,})\(", e["actor"]["patch"])
        )
    assert len(z["tasks"]) == len(banned["instance"]) == len(
        banned["case"]
    ) == 10 and all(banned.values())
    return banned


CREDENTIAL = re.compile(
    r"(?i)(?:\b(?:sk-|gh[pousr]_|github_pat_|AKIA|LTAI|t-)[a-z0-9_-]{16,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|bearer\s+[\w.-]{12,}|(?:api[_-]?key|access[_-]?key(?:secret|id)?|password|secret|token)\W{1,6}[a-zA-Z0-9_+/=-]{16,}|https?://[^\s/]+:[^\s/]+@|(?:signature|security-token)=\S{8,})"
)


def scan(text, banned):
    out = [
        kind
        for kind, values in banned.items()
        if any(x.lower() in text.lower() for x in values)
    ]
    if CREDENTIAL.search(text):
        out.append("credential")
    return out


def public():
    for folder in (D, R):
        for p in sorted(folder.rglob("*")):
            assert not p.is_symlink()
            if p.is_file():
                yield p.name, p.name + "\n" + p.read_text()
    old = subprocess.check_output(["git", "show", BASE + ":LOG.md"])
    now = (ROOT / "LOG.md").read_bytes()
    assert now.startswith(old)
    yield "log_delta", now[len(old) :].decode()


def test_privacy():
    b = blacklist(read(W / "joined.json"))
    assert scan("sk-" + "x" * 22, b)
    for k, v in b.items():
        assert k in scan(next(iter(v)), b)
    problems = [(p, v) for p, s in public() if (v := scan(s, b))]
    assert not problems


def test_private_delivery():
    from delivery import PACK, verify_bytes, collect

    files = collect()
    assert len(files["g/base-3.diff"]) == 16499
    assert all(files["retained_h/base-" + str(i) + ".diff"] == b"" for i in range(1, 4))
    assert all(files["h/base-" + str(i) + ".diff"] for i in range(1, 4))
    if PACK.exists():
        verdict = verify_bytes(PACK.read_bytes())
        if (R / "delivery_archive.json").exists():
            rec = result("delivery_archive")
            assert all(rec[k] == v for k, v in verdict.items())
            assert rec["readback_sha256"] == sha(PACK.read_bytes()) == rec["sha256"]
