"""Run extract.py first. Never execute code from a candidate."""

import ast
from extract import *

HOOK = "teacher_code/hooks.py"
# Human adjudication pinned to G3, inclusive end lines. Blank separators
# are charged to their block. C requires an executable decision in prose or code.
BLOCKS = {
    "notes.md": [
        (3, "A", "organization"),
        (8, "B", "source_metrics"),
        (11, "B", "source_examples"),
        (22, "B", "executor_diagnosis"),
        (34, "B", "domain_revision"),
        (38, "B", "consumer_heuristic"),
        (41, "B", "digest_tuning"),
        (43, "B", "deadline_restore"),
        (45, "B", "evaluation_boundary"),
    ],
    "prompt.md": [
        (7, "B", "shell_budget"),
        (15, "B", "output_window"),
        (20, "B", "submit_deadline"),
        (27, "B", "repository_semantics"),
        (32, "B", "test_integrity"),
        (34, "B", "offline_environment"),
        (39, "B", "repository_inference"),
        (45, "B", "shell_output"),
        (47, "A", "avoid_rereads"),
        (57, "B", "patch_workflow"),
    ],
    "search.md": [
        (18, "B", "shell_window"),
        (20, "C", "two_uninformative_observations_then_switch_or_stop"),
        (26, "B", "config_and_test"),
        (27, "A", "track_reads"),
    ],
    "skills/failure_modes.md": [
        (15, "B", "source_search"),
        (28, "B", "test_integrity"),
        (41, "B", "source_examples"),
        (51, "B", "repository_semantics"),
        (58, "B", "shell_deadline"),
    ],
    HOOK: [
        (8, "B", "executor_digest"),
        (14, "B", "loop_limit"),
        (19, "B", "submit_deadline"),
        (26, "B", "consumer_heuristic"),
        (30, "B", "test_integrity"),
        (34, "B", "test_runner"),
        (40, "A", "static_adapter"),
    ],
}


def annotate(g):
    assert set(g) == set(BLOCKS)
    tags = []
    tot = Counter()
    blocks = []
    for path, ranges in BLOCKS.items():
        lines = g[path].splitlines(True)
        start = 1
        for end, label, kind in ranges:
            assert start <= end <= len(lines)
            b = 0
            for i in range(start, end + 1):
                text = lines[i - 1]
                b += size(text)
                tags.append(dict(file=path, line=i, label=label, kind=kind, text=text))
            blocks.append(
                dict(file=path, start=start, end=end, label=label, kind=kind, bytes=b)
            )
            tot[label] += b
            start = end + 1
        assert start == len(lines) + 1
    dump(W / "lines.json", tags)
    return dict(
        blocks=blocks,
        bytes=tot,
        net_bytes=sum(tot.values()),
        shares={k: v / sum(tot.values()) for k, v in tot.items()},
        C_scope="连续两次没有新增信息则改变策略或停止。若要求完整元优化闭环，该弱规则归入 A，严格 C 为零。",
    )


def churn(series):
    prev = []
    birth = []
    cohorts = []
    stats = []
    for i, text in enumerate(series):
        lines = text.splitlines(True)
        ids = [i] * len(lines)
        for a, b, n in difflib.SequenceMatcher(
            None, prev, lines, autojunk=False
        ).get_matching_blocks():
            ids[b : b + n] = birth[a : a + n]
        keep = len(ids) - ids.count(i)
        stats.append(
            dict(
                bytes=size(text),
                lines=len(lines),
                added=len(lines) - keep,
                deleted=len(prev) - keep,
                kept=keep,
                previous_retention=keep / len(prev) if prev else None,
            )
        )
        cohorts.append((ids, lines))
        prev, birth = lines, ids
    for i, row in enumerate(stats):
        row["surviving_by_stage"] = [sum(j == i for j in ids) for ids, _ in cohorts[i:]]
        row["to_g3"] = birth.count(i) / row["added"] if row["added"] else None
        row["nonblank_added_and_final"] = [
            sum(j == i and bool(l.strip()) for j, l in zip(ids, lines))
            for ids, lines in (cohorts[i], cohorts[-1])
        ]
    return stats


def syntax(src):
    a = ast.parse(src)
    ns = list(ast.walk(a))
    return dict(
        classes=[n.name for n in ns if isinstance(n, ast.ClassDef)],
        functions=[
            n.name + "(" + ast.unparse(n.args) + ")"
            for n in ns
            if isinstance(n, ast.FunctionDef)
        ],
        imports=sum(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ns),
        branches=sum(
            isinstance(n, (ast.If, ast.IfExp, ast.BoolOp, ast.Match)) for n in ns
        ),
        handlers=sum(isinstance(n, ast.ExceptHandler) for n in ns),
    )


def signatures(s):
    return {
        name: bool(re.search(p, s, re.I))
        for name, p in dict(
            window="truncat",
            anti_repeat="repeat|identical",
            deadline="turn 25",
            early_submit=r"submit.{0,15}immediate|immediate.{0,15}submit",
            consumer="consumer|distinct expected",
            diff="git diff",
            tests="tests? (are|read|file)|edit.{0,12}tests",
        ).items()
    }


def outer(z):
    gs = [s["g"] for s in z["states"]]
    C = z["coaches"]
    files = {p: churn([g.get(p, "") for g in gs]) for p in sorted(gs[-1])}
    assert not any(gs[0].values())
    hooks = []
    diagnostics = []
    failure_set = set()
    for i, g in enumerate(gs):
        src = g[HOOK]
        meta = syntax(src)
        extra = ""
        if i:
            assign, cls = ast.parse(src).body
            assert cls.bases[0].id == "BaseHooks" and meta["functions"] == [
                "system_prompt(self, base)"
            ]
            extra = ast.literal_eval(assign.value)
            assert (
                ast.unparse(cls.body[0].body[-1].value)
                == r"base.rstrip() + '\n' + _CRITICAL_RULES"
            )
        meta.update(
            g=i,
            rule_bytes=size(extra),
            state_bytes=0,
            interface="override" if i else "default",
            next_round=[],
        )
        if i < 3:
            for name in [
                ("4optimizer", "5optimizer", "7optimizer")[i],
                ("4outer_meta", "7outer_meta", "9outer_meta")[i],
            ]:
                a = C[name]
                base = a["episode"]["system_prompt"]
                expected = base.rstrip() + "\n" + extra if i else base
                assert all(w["system"] == expected for w in a["wire"])
                if name == "7optimizer":
                    assert all(w["system"] == expected for w in C["9optimizer"]["wire"])
                meta["next_round"].append(
                    dict(
                        role=name[1:],
                        wire_bytes=size(expected),
                        base_bytes=size(base),
                        net=size(expected) - size(base),
                        first_request_sha256=a["wire"][0]["request_sha"],
                        features=signatures(extra),
                    )
                )
        hooks.append(meta)
        if i:
            a = C[str([0, 4, 7, 9][i]) + "outer_meta"]
            u = json.loads(a["episode"]["user_prompt"])
            failure_set.add(sha(json.dumps(u["training_failures"]).encode()))
            rs = a["actor"]["records"]
            diagnostics.append(
                dict(
                    round=i,
                    validation=u["current_validation"],
                    visible_fields=sorted(u),
                    probe_fields=sorted(
                        set().union(*(v.keys() for v in u["probe_calls"]))
                    ),
                    reasoning_marker_turns={
                        key: [
                            r["turn"] + 1
                            for r in rs
                            if re.search(
                                pattern,
                                r["response"].get("reasoning_content") or "",
                                re.I,
                            )
                        ]
                        for key, pattern in dict(
                            fix_probe="fix_probe",
                            loop="loop",
                            completion="completion",
                            decline="regress|declin|degrad|drop",
                            submit="submit",
                        ).items()
                    },
                    identified_lost_task=False,
                    identified_blind_submission=False,
                    identified_fix_score=False,
                    review=[
                        "关注循环与交付",
                        "注意总分变化和完成率",
                        "识别验证下降并怀疑过早结束",
                    ][i - 1],
                )
            )
    assert len(failure_set) == 1

    def mentions(g, field):
        return {
            p: [
                k
                for k, t in z["tasks"].items()
                if re.search(
                    r"(?<!\w)" + re.escape(t[field].split("/")[-1]) + r"(?!\w)", v, re.I
                )
            ]
            for p, v in g.items()
        }

    return dict(
        tree_sha256=G,
        initial_files=sorted(gs[0]),
        files=files,
        hooks=hooks,
        outer_review=diagnostics,
        training_failure_payloads_unique=1,
        repo_mentions=mentions(gs[-1], "repo"),
        instance_mentions=mentions(gs[-1], "instance_id"),
        classification=annotate(gs[-1]),
        cumulative_diff=dict(bytes=16499, sha256=sha(diff(gs[0], gs[3]))),
    )


def metrics(e):
    m = e["metrics"].copy()
    if m["loop_cap"]:
        steps = e["actor"]["steps"]
        cmd = steps[-1]["commands"][-1]
        matches = [
            (j + 1, str(s["observations"]))
            for j, s in enumerate(steps)
            if cmd in s["commands"]
        ]
        m.update(
            repeated_turns=[j for j, _ in matches],
            error_signals=sum(
                bool(re.search("Error|failed|Traceback", o)) for _, o in matches
            ),
        )
    return m


def analyze(z):
    E = z["episodes"]
    C = z["coaches"]
    S = z["states"]
    T = z["trees"]
    formal = [e for e in E.values() if e["purpose"] != "probe"]
    assert len(formal) == 40 and len(E) == 82 and T[H] == S[0]["h"]
    matrix = {t: {} for t in TRAIN + VAL}
    assets = []
    chains = []
    pairs = []
    cost = []
    fix = []
    assert (
        C["7optimizer"]["actor"]["records"][:7]
        == C["9optimizer"]["actor"]["records"][:7]
    )
    for i, name in enumerate(TAGS):
        rows = [e for e in formal if e["stage"] == i]
        assert sorted(e["task"] for e in rows) == sorted(matrix)
        (h,) = {e["metrics"]["harness_sha256"] for e in rows}
        src = T[h]
        (code,) = {e["manifest"] for e in rows}
        (asm,) = {e["assembly"] for e in rows}
        assert all(e["actor"]["transcript"][0]["content"] == asm for e in rows)
        assert not any(p.endswith(".py") for p in src)
        for e in rows:
            matrix[e["task"]][name] = metrics(e)
        base = T[H]
        b = size(asm)
        assets.append(
            dict(
                stage=name,
                tree_sha256=h,
                manifest_sha256=code,
                retained=H,
                system_bytes=b,
                system_ratio=b / assets[0]["system_bytes"] if i else 1,
                features=signatures(asm),
                executable_hooks=[],
                file_bytes={k: size(v) for k, v in src.items()},
                file_delta={
                    k: size(v) - size(base.get(k, ""))
                    for k, v in src.items()
                    if base.get(k) != v
                },
                formal_tokens=sum(e["metrics"]["executor_tokens"] for e in rows),
                normal=sum(e["metrics"]["normal_completion"] for e in rows),
            )
        )
        if not i:
            continue
        probes = sorted(
            [e for e in E.values() if e["stage"] == i and e["purpose"] == "probe"],
            key=lambda e: e["slot"],
        )
        a = C[str([0, 4, 5, 9][i]) + "optimizer"]
        actor = a["actor"]
        defs = {t["name"]: t for t in a["episode"]["tools"]}
        for tool_name in ("training_substitute", "training_ablate"):
            assert len(defs[tool_name]["description"].split()) == 2
        results = {
            v["tool_use_id"]: v
            for m in actor["messages"]
            if isinstance(m["content"], list)
            for v in m["content"]
            if "tool_use_id" in v
        }
        chain = []
        vals = []
        for r in actor["records"]:
            turn = r["turn"] + 1
            for v in r["response"]["content"]:
                if v["type"] != "tool_use":
                    continue
                op = v["name"]
                inputs = v["input"]
                res = results[v["id"]]
                item = dict(turn=turn, tool=op, denied=res["is_error"])
                chain.append(item)
                if "path" in inputs:
                    item["file"] = inputs["path"]
                if res["is_error"]:
                    continue
                if op == "submit_proposal":
                    assert json.loads(res["content"])["candidate_tree_sha256"] == code
                    item.update(manifest=code, tree=h, validated=h in vals)
                    continue
                val = op == "validation_aggregate"
                if not val and not op.startswith("training_"):
                    continue
                batch = probes[: 5 if val else 1]
                del probes[: len(batch)]
                (tree_id,) = {e["metrics"]["harness_sha256"] for e in batch}
                (manifest_id,) = {e["manifest"] for e in batch}
                score = sum(e["metrics"]["passed"] for e in batch)
                item.update(
                    tree=tree_id,
                    manifest=manifest_id,
                    passed=score,
                    n=len(batch),
                    cases={e["task"]: metrics(e) for e in batch},
                )
                feedback = json.loads(res["content"])
                item["feedback_fields"] = sorted(feedback)
                if val:
                    assert (
                        sorted(item["cases"]) == sorted(VAL)
                        and feedback["pass_at_1"] == score / 5
                    )
                    vals.append(tree_id)
                else:
                    assert inputs["task_id"] == batch[0]["case"]
                    if op == "training_fix_probe":
                        fix.append((batch[0]["task"], score))
                if h == tree_id and code == manifest_id:
                    for e in batch:
                        m = matrix[e["task"]][name]
                        other = next(x for x in rows if x["task"] == e["task"])
                        pairs.append(
                            dict(
                                stage=name,
                                validation=val,
                                task=e["task"],
                                probe=e["slot"],
                                formal=m["slot"],
                                tree=h,
                                flip=e["metrics"]["passed"] != m["passed"],
                                same_patch=e["actor"]["patch"]
                                == other["actor"]["patch"],
                                same_initial_request=e["requests"][0]["request_sha"]
                                == other["requests"][0]["request_sha"],
                            )
                        )
        assert not probes and chain[-1]["tool"] == "submit_proposal"
        chains.append(
            dict(
                stage=name,
                actions=chain,
                turns=len(actor["records"]),
                turn_limit=60,
                optional_tools_registered=True,
            )
        )
        cost.append(
            sum(e["metrics"]["executor_tokens"] for e in E.values() if e["stage"] == i)
            + sum(w["tokens"] for w in a["wire"])
            + (sum(w["tokens"] for w in C["7optimizer"]["wire"][:7]) if i == 3 else 0)
        )
    assert len(fix) == 9 and [k for k, x in fix if x] == [TRAIN[-1]] * 2
    for k in ("0s001", "1s018", "2s014", "3s041"):
        e = E[k]
        patch = e["actor"]["patch"]
        assert (
            "+            return True" if e["stage"] < 2 else "+            return []"
        ) in patch
        if e["stage"] >= 2:
            assert "[] is not true" in str(e["failure_summary"])
    g = outer(z)
    h = dict(
        assets=assets,
        train=TRAIN,
        shared_validation=VAL,
        matrix=matrix,
        score=[
            [sum(matrix[t][n]["passed"] for t in group) for n in TAGS]
            for group in (TRAIN, VAL)
        ],
        regression={
            TRAIN[
                1
            ]: "空输入分支从真值改为空集合，官方真值断言失败。四版均有本地测试信号。",
            VAL[-1]: "输出序列化断言，三次脚本累计重复触发上限，最终提交仍失败。",
            VAL[1]: "四次耗尽回合，三次空补丁，检查占主导。",
            TRAIN[0]: "模拟请求未被消费，断言和错误并存。",
            TRAIN[2]: "空补丁或结构与解析契约错配。",
            TRAIN[3]: "四次相同的越界异常。",
        },
    )
    o = dict(
        chains=chains,
        matched=pairs,
        fix_results=fix,
        temperature=0,
        models=sorted({r["model"] for e in E.values() for r in e["requests"]}),
        r3_history=dict(
            reused_turns=7,
            reused_episodes=8,
            discarded_optimizer_responses=6,
            new_optimizer_responses=5,
        ),
        control_cost_proxy_per_round=cost,
        optional_calls=sum(
            x["tool"] in ("training_ablate", "training_substitute")
            for c in chains
            for x in c["actions"]
        ),
    )
    for p, v in zip(
        ("g_evolution_anatomy", "h_regression_anatomy", "optimizer_behavior_audit"),
        (g, h, o),
    ):
        dump(R / (p + ".json"), v)


if __name__ == "__main__":
    z = read(W / "joined.json")
    assert z["states"] == check()
    analyze(z)
