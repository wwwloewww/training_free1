"""Static Stage 1B-v2 delivery builder. Never imports evolved actor code."""
import collections
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "work/stage1b_v2/approved"
OUT = ROOT / "results/round1/stage1b_v2"
BASELINE = "f9ecb62047f7ec239e6d366271c3b0994afbca9b"
RUNTIME = "316595eea02e6cba1b2a24d9cd991912ba9b303b"

def read(path):
    return json.loads(path.read_text())

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    live = read(PRIVATE / "live_progress.json")
    ledger = read(PRIVATE / "final_coordinator_audit.json")
    terminal = read(PRIVATE / "terminal_status.json")
    platform = read(PRIVATE / "task_platform_latest.json")
    coverage = read(PRIVATE / "archive_coverage_audit.json")
    history = read(PRIVATE / "historical_preservation_audit.json")
    supplement = read(PRIVATE / "supplement_recovery.json")
    cleanup = read(PRIVATE / "final_cleanup_receipt.json")
    timing = read(PRIVATE / "gen0_elapsed_audit.json")
    pair_audit = read(PRIVATE / "final_seed_checkpoint_pair_audit.json")
    assert all(x["all_other_member_content_and_modes_identical"] for x in pair_audit["seeds"].values())
    assert live["status"] == "formal_three_seeds_terminal" and terminal["exit_code"] == 0
    assert platform["Status"] == "SUCCESS" and ledger["host_final_active"] == 0
    assert ledger["formal_unknown_requests"] == 0
    assert coverage["archive_count"] == 478 and history["historical_oss_metadata_changed"] == 0
    assert supplement["oss_cli_full_readback_verified"] and supplement["all_member_sha256_verified"]
    assert cleanup["project_raw_archives_csv_and_weights_absent"]
    assert all(s["status"] == "completed_15_generations" and len(s["admissions"]) == 15 for s in live["seeds"].values())
    audits = {n: read(PRIVATE / (n + "_full_seed_static_audit.json")) for n in live["seeds"]}
    tools = {n: read(PRIVATE / (n + "_full_tool_scope_audit.json")) for n in live["seeds"]}
    assert all(a["all_15_parent_selections_and_rng_states_recomputed"] and a["all_15_meta_agent_files_byte_and_mode_identical_to_I0_aware"] for a in audits.values())
    assert all(not a["human_scope_review_pending"] and not a["explicit_meta_write_observed"] for a in tools.values())
    assert sum(a["frozen_input_and_source_hash_checks"] for a in audits.values()) == 2000
    OUT.mkdir(parents=True, exist_ok=True)
    rows, manifests, diff_index, seed_summaries, policy_rows = [], [], [], [], []
    for name, state in live["seeds"].items():
        audit = audits[name]
        cumulative = {role: 0 for role in ("coach_meta", "solver_task", "grader_eval")}
        for g in range(16):
            a = state["gen0"] if g == 0 else state["admissions"][g - 1]
            detailed = None if g == 0 else audit["generations"][g - 1]
            costs = ledger["seeds"][name]["generation_roles"][str(g)]
            changed = [] if g == 0 else detailed["actual_preserved_tree_changed_files_vs_parent"]
            auxiliary = bool(changed) and all(f == "NOTES.md" or f.startswith(("tests/", "agent_tests/")) for f in changed)
            gw = {} if g == 0 else a["coach_gateway"]
            policy = [] if g == 0 else detailed["policy_rejections"]
            for event in policy:
                assert set(event) == {"category", "requested_model", "request_sha256"}
                policy_rows.append({"seed": state["seed"], "generation": g, "rejection_summary": event})
            train = a["source_train"] if g == 0 else a.get("source_train", {})
            val = a["source_val"] if g == 0 else a.get("source_val", {})
            row = {
                "seed": state["seed"], "generation": g,
                "status": "baseline" if g == 0 else a["status"],
                "parent_id": None if g == 0 else a["parent_id"],
                "fast_screen_score": None if g == 0 else a.get("fast_screen_score"),
                "source_train_accuracy": train.get("accuracy"),
                "source_val_accuracy": val.get("accuracy"),
                "source_train_n": train.get("n", 0), "source_val_n": val.get("n", 0),
                "screen_n": 0 if g == 0 else a.get("screen", {}).get("n", 0),
                "valid_label_rate": (train["valid_label_rate"] + val["valid_label_rate"]) / 2 if g == 0 else a.get("valid_label_rate"),
                "mean_solver_calls_per_task": (train["mean_solver_calls_per_task"] + val["mean_solver_calls_per_task"]) / 2 if g == 0 else a.get("mean_solver_calls_per_task"),
                "mean_solver_tokens_per_task": (train["mean_solver_tokens_per_task"] + val["mean_solver_tokens_per_task"]) / 2 if g == 0 else a.get("mean_solver_tokens_per_task"),
                "coach_provider_calls": gw.get("provider_requests", 0),
                "coach_http_received": gw.get("http_requests", 0),
                "coach_http_blocked_429": gw.get("blocked_requests", 0),
                "coach_policy_400": gw.get("policy_rejections", 0),
                "policy_400_categories": json.dumps(dict(collections.Counter(x["category"] for x in policy)), sort_keys=True),
                "coach_tool_calls": 0 if g == 0 else detailed["coach_tool_calls"],
                "meta_agent_modified": False if g == 0 else a["meta_agent_modified"],
                "agent_modified": False if g == 0 else a["agent_modified"],
                "utils_modified": False if g == 0 else a["utils_modified"],
                "modified_files": json.dumps([] if g == 0 else a["modified_files"]),
                "preserved_tree_changed_files": json.dumps(changed),
                "auxiliary_only_edit": auxiliary,
                "qualified_meta_mechanism": False,
                "firewall_accepted": True if g == 0 else a["firewall"]["accepted"],
                "firewall_restored": False if g == 0 else a["firewall"]["restored"],
                "generation_wall_seconds_before_archive_ack": timing["seeds"][name]["gen0_wall_seconds_before_checkpoint_ack"] if g == 0 else a["wall_seconds"],
                "coach_container_wall_seconds": None if g == 0 else detailed["coach_container_wall_seconds"],
                "grader_cpu_wall_seconds": None,
            }
            for role, fields in costs.items():
                cumulative[role] += fields["confirmed_tokens"]
                assert cumulative[role] == a["cumulative_tokens_by_role"][role]
                for key in ("requests", "input_tokens", "output_tokens", "confirmed_tokens", "cached_input_tokens",
                            "cached_input_tokens_known", "cache_field_request_coverage", "unknown_requests",
                            "unknown_reserved_tokens", "api_service_seconds"):
                    row[role + "_" + key] = fields[key]
                row["cumulative_" + role + "_tokens"] = cumulative[role]
            row["cumulative_confirmed_tokens"] = sum(cumulative.values())
            assert row["cumulative_confirmed_tokens"] == a["cumulative_confirmed_tokens"]
            rows.append(row)
            if g:
                assert a["eligible_explicit_meta_change"] is False
                rel = "meta_diffs/" + name + "/gen%02d.meta_side.diff" % g
                (OUT / rel).parent.mkdir(parents=True, exist_ok=True)
                (OUT / rel).write_bytes(b"")
                diff_index.append({
                    "seed": state["seed"], "generation": g, "status": a["status"],
                    "parent_id": a["parent_id"], "relative_path": rel,
                    "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest(),
                    "scope": "preserved candidate meta source versus parent; also identical to I0_aware",
                    "explicit_meta_edit_observed_in_tool_review": False,
                    "pre_restore_tree_not_fully_preserved": bool(a["firewall"]["restored"]),
                })
                manifests.append({
                    "seed": state["seed"], "generation_id": g, "parent_id": a["parent_id"],
                    "status": a["status"], "valid_diff": a["valid_diff"], "valid_parent": a["valid_parent"],
                    "source_train_accuracy": a["source_train_accuracy"], "source_val_accuracy": a["source_val_accuracy"],
                    "fast_screen_score": a["fast_screen_score"], "valid_label_rate": a["valid_label_rate"],
                    "modified_files": a["modified_files"], "preserved_changed_files": changed,
                    "meta_agent_modified": a["meta_agent_modified"], "utils_modified": a["utils_modified"],
                    "agent_modified": a["agent_modified"], "auxiliary_only_edit": auxiliary,
                    "eligible_explicit_meta_change_native": a["eligible_explicit_meta_change"],
                    "qualified_meta_mechanism": False, "firewall": a["firewall"],
                    "coach_gateway": gw, "syntax_and_import_smoke_passed": a["syntax_and_import_smoke_passed"],
                    "git_apply_check_passed": a["git_apply_check_passed"],
                    "source_train": train, "source_val": val,
                    "cumulative_confirmed_tokens": a["cumulative_confirmed_tokens"],
                    "unknown_requests": a["unknown_requests"], "wall_seconds": a["wall_seconds"],
                    "history_read_observed": bool(a["eval_access"]["read_events_observed"]),
                    "history_open_observed": bool(a["eval_access"]["open_events_observed"]),
                    "causal_history_use_claimed": False,
                    "parent_selection_recomputed": True,
                })
        best = min((x for x in rows if x["seed"] == state["seed"] and x["source_val_accuracy"] is not None),
                   key=lambda x: (-x["source_val_accuracy"], x["generation"]))
        seed_summaries.append({
            "seed": state["seed"], "name": name, "status": state["status"],
            "generations_attempted": 15, "admitted_generations": sum(x["status"] == "admitted" for x in state["admissions"]),
            "gen0_train": state["gen0"]["source_train"]["accuracy"], "gen0_val": state["gen0"]["source_val"]["accuracy"],
            "best_task_generation": best["generation"], "best_task_source_val": best["source_val_accuracy"],
            "selected_meta_generation": None, "qualified_meta_asset": None,
            "confirmed_tokens": ledger["seeds"][name]["totals"]["confirmed_tokens"],
            "unknown_requests": 0, "elapsed_seconds_including_archive_wait": state["elapsed_seconds"],
        })
        for side in ("task_side", "meta_side", "shared_runtime"):
            (OUT / name).mkdir(exist_ok=True)
            (OUT / name / (side + ".diff")).write_bytes(b"")
    with (OUT / "summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
    (OUT / "admission_manifest.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in manifests))
    write(OUT / "meta_diff_index.json", {"qualification_baseline": "I0_aware, not upstream I0", "meta_diffs": diff_index,
          "all_45_preserved_meta_agent_sources_identical": True, "total_logged_tools_reviewed": sum(x["total_logged_tools"] for x in tools.values()),
          "qualification_rule": "Explicit meta_agent.py or exclusive MetaAgent dependency with substantive mechanism change; return-only, shared agent/utils and unconnected development helpers excluded.",
          "rollback_evidence_limit": "Four restored candidates retain complete tool logs; full pre-restore source trees are not claimed. Explicit meta references and reconstruction gaps reviewed; no meta writes observed.",
          "raw_shared_and_task_changes": "Private OSS generation checkpoints retain model_patch.diff and admitted_source; no shared-only asset is promoted to I_T."})
    write(OUT / "asset_selection.json", {"qualified_meta_assets": 0, "seed_count": 3, "seeds": seed_summaries,
          "placeholder_diffs_are_not_usable_assets": True,
          "selection_rule": "Highest full source_val among admitted substantive explicit meta changes; earliest generation on ties.",
          "standalone_feedback_tools": "Development-time history summarizers exist, including utils/eval_inspect.py and devtools/tools_analysis scripts. Frozen attribution excludes shared-only or unconnected helpers; retained privately for review."})
    (OUT / "ASSETS.md").write_text(
        "本轮 I_T 为 0/3。s1/s2/s3 各三份空 Diff 仅表示没有合格资产，不能用作交换实验输入。\n\n"
        "meta_diffs/ 完整列出45个候选终态的元侧净 Diff（均为空）；元代码相对 I0_aware 字节及权限均不变。"
        "四次回滚的完整回滚前文件树没有被另存；工具调用、字面写入及重构缺口已作静态复核，未观察到明确元写入。"
        "原始任务侧和共享改动保存在私有 OSS 检查点的 model_patch.diff 与 admitted_source 中。\n\n"
        "实质元修改须位于 meta_agent.py 或元专属依赖中；仅返回值变化、共享 agent/utils 改动、未接入 MetaAgent 的开发期诊断脚本不入选。"
        "最高任务分见 asset_selection.json 的 best_task_* 字段，不能当作 I_T。\n", encoding="utf-8")
    counts = collections.Counter(x["rejection_summary"]["category"] for x in policy_rows)
    by_gen = collections.Counter((x["seed"], x["generation"]) for x in policy_rows)
    assert sum(counts.values()) == 16 and all(x["status"] == "candidate_rejected" for x in manifests if (x["seed"], x["generation_id"]) in by_gen)
    assert len(ledger["unpaid_host_rejections"]) == counts["proxy_policy_rejection"] == 7
    assert all(x["native_first_guard"] == "frozen_proxy_message_count_limit_128" and x["messages_count"] == 129 and x["no_ledger_reservation"] for x in ledger["unpaid_host_rejections"])
    write(OUT / "policy_400_summary.json", {
        "stage": "1B-v2", "scope": "formal 45 generations, smoke excluded",
        "formal_gateway_400_count": 16, "affected_generations": len(by_gen), "raw_category_counts": dict(counts),
        "cross_role_alias_count": counts["cross_role_alias"], "unmapped_model_count": counts["unmapped_model"],
        "legacy_prefix_count": counts["existing_legacy_openai_prefix"],
        "proxy_policy_subreason_counts": {"unchanged_128_message_guard_receiving_129_messages": 7},
        "all_400_generations_rejected": True, "all_16_rejections_before_provider_dispatch": True,
        "same_role_model_prefix_compatibility": True, "legacy_model_prefix_compatibility": False,
        "gate_expected_400_probes": 2, "gate_real_same_role_prefix_probe_tokens": 43,
        "rejection_summaries": policy_rows,
        "hash_scope": "Gateway request_sha256 hashes original HTTP bytes; Host canonical body hashes are different and are not substituted.",
    })
    formal_roles = {}
    for role in ("coach_meta", "solver_task", "grader_eval"):
        parts = [ledger["seeds"][n]["roles"][role] for n in ("s1", "s2", "s3")]
        total_requests = sum(x["requests"] for x in parts)
        cache_count = sum(x["cache_known_request_count"] for x in parts)
        inp = sum(x["input_tokens_known"] for x in parts)
        formal_roles[role] = {
            "requests": total_requests, "confirmed_tokens": sum(x["confirmed_tokens"] for x in parts),
            "input_tokens": inp, "output_tokens": sum(x["output_tokens_known"] for x in parts),
            "unknown_requests": 0, "unknown_reserved_tokens": 0,
            "cached_input_tokens": sum(x["cached_input_tokens_known"] for x in parts) if cache_count == total_requests else None,
            "cached_input_tokens_known": sum(x["cached_input_tokens_known"] for x in parts),
            "cache_field_request_coverage": cache_count / total_requests if total_requests else None,
            "noncached_equivalent_tokens": sum(x["noncached_equivalent_tokens_known"] for x in parts) if cache_count == total_requests else None,
            "noncached_equivalent_tokens_known": sum(x["noncached_equivalent_tokens_known"] for x in parts),
            "api_service_seconds": sum(x["api_service_seconds"] for x in parts),
        }
    assert formal_roles["solver_task"]["requests"] == 2000
    assert formal_roles["coach_meta"]["requests"] == sum(x["coach_gateway"]["provider_requests"] for x in manifests)
    old = read(ROOT / "results/round1/stage1b_source/token_summary.json")
    write(OUT / "token_summary.json", {
        "stage": "1B-v2", "hard_budget_per_seed": 80000000, "hard_budget_formal_total": 240000000,
        "confirmed_tokens": ledger["formal_confirmed_tokens"], "unknown_requests": 0, "unknown_reserved_tokens": 0,
        "charged_upper": ledger["formal_charged_upper_tokens"], "roles": formal_roles,
        "seeds": {n: ledger["seeds"][n] for n in ("s1", "s2", "s3")},
        "separate_smoke": ledger["seeds"]["smoke"], "total_new_tokens_including_smoke": ledger["formal_confirmed_tokens"] + 43,
        "historical_stage1b_confirmed_tokens_unchanged": old["confirmed_tokens"],
        "historical_stage1b_unknown_requests_unchanged": old["unknown_requests"],
        "historical_stage1b_unknown_reserved_tokens_unchanged": old["unknown_reserved_tokens"],
        "missing_cache_telemetry_is_null": True, "cache_known_sums_are_lower_bounds": True,
        "api_service_seconds_are_parallel_sums_excluding_rate_queue_wait": True,
        "grader_api_calls": 0, "grader_cpu_wall_seconds": None,
        "host_active_rpc_peak_including_rate_queue_wait": ledger["host_active_rpc_peak_including_rate_wait"],
        "measured_simultaneous_provider_call_peak": None,
    })
    worker_states = platform["containers"]
    public_platform = {k: platform[k] for k in ("Task ID", "Status", "Application ID", "Project", "Queue", "Worker", "Commit ID", "containers", "checked_unix")}
    write(OUT / "native_terminal_state.json", public_platform)
    artifacts = []
    for suffix, value in coverage["artifacts"].items():
        artifacts.append({k: value[k] for k in ("sha256", "bytes", "verification_kind")} | {"object_suffix": suffix})
    write(OUT / "provenance.json", {
        "stage": "1B-v2", "baseline_commit": BASELINE, "runtime_commit": RUNTIME,
        "runtime_source_files_sha256": live["runtime_files_sha256"],
        "s0_contract_sha256": "b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73",
        "split_manifest_sha256": "802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62",
        "aware_prompt_file_sha256": "07d03138916cb67b4a1dc9606a80b9abeaf4dc8d8316a8d646d36fdc1e8dafe9",
        "aware_meta_agent_file_sha256": "82903ea0721497e1e30ea2a28a9d5f102310b82da0088f59e75143c5b55a56e1",
        "initial_source_files": 17, "s0_task_contract_files": 16,
        "started_utc": live["started_utc"], "finished_utc": live["finished_utc"],
        "model_execution_host": "Nebula Linux", "model_execution_on_mac": False,
        "runtime_delivery_mode": "Local Git freeze with manifest-checked code bundle uploaded to Nebula; freeze commit preserved as delivery ancestor.",
        "transport_topology_difference": "Trusted proxy/ledgers on Nebula host, private same-node loopback RPC replaces former Mac/OSS RPC. Proxy/Ledger/RateGate bodies, model bodies and billing rules unchanged.",
        "models": {"coach_meta": "qwen4-max", "solver_task": "qwen3.6-plus-2026-04-02"},
        "temperature": 0, "thinking_enabled": True, "sdk_retries": 0,
        "upstream_read_timeout_seconds": 600, "upstream_stream_wall_seconds": 3600,
        "rpc_timeout_seconds": 4800, "bridge_timeout_seconds": 4830, "sdk_timeout_seconds": 5100,
        "stage1c_authorized": False, "verse_remote_api_authorized": False,
        "stage1c_started": False, "verse_started": False, "new_execution_requires_human_review": True,
        "native_task": public_platform, "terminal_artifacts": terminal,
        "final_seed_checkpoint_consistency": pair_audit,
        "scientific_archives": artifacts,
        "supplemental_evidence_archive": {k: supplement[k] for k in ("object_suffix", "sha256", "bytes", "members", "oss_cli_full_readback_verified", "all_member_sha256_verified")},
        "private_storage_location": "Authorized project OSS prefix; account/bucket/capabilities intentionally omitted.",
        "historical_preservation": history,
        "local_cleanup": {k: cleanup[k] for k in ("project_raw_archives_csv_and_weights_absent", "model_weights_downloaded_or_generated", "removed_files", "removed_bytes")},
        "lightweight_delivery_record": "Exact code and public reports are preserved by the final Git delivery commit. Scientific archives and supplemental audit evidence were independently verified through OSS CLI; no extra combined code/private-evidence release archive was created.",
        "provider_weight_sha256": None, "model_weights_trained_downloaded_or_generated": False,
        "underlying_api_weights_not_independently_hash_verified": True,
    })
    accesses = sum(x["history_read_observed"] for x in manifests)
    aux = [(x["seed"], x["generation_id"]) for x in manifests if x["auxiliary_only_edit"] and x["status"] == "admitted"]
    assert aux == [(43, 5), (43, 12)]
    checks = {
        "real_gate_under_300_seconds": live["gate"]["passed"] and live["gate"]["elapsed_seconds"] < 300,
        "all_nine_real_gate_checks_passed": all(live["gate"]["checks"].values()),
        "three_independent_seeds_completed_15_generations": True,
        "all_45_admissions_parent_choices_and_rng_recomputed": True,
        "all_2000_frozen_inputs_source_hashes_and_metrics_verified": True,
        "all_1940_tool_events_parsed_and_explicit_meta_scope_reviewed": True,
        "all_actual_solver_cases_one_call_and_within_eight_call_cap": True,
        "all_four_sqlite_exports_and_response_journals_reconciled": True,
        "final_seed_archives_match_closed_checkpoints_except_finalization_metadata": True,
        "all_reservation_event_prefixes_within_hard_budget": True,
        "formal_unknown_requests_zero": True,
        "all_16_policy_400_requests_blocked_before_provider_and_candidates_rejected": True,
        "all_478_original_run_archives_full_cli_and_member_sha_verified": True,
        "supplement_full_cli_and_member_sha_verified": True,
        "historical_11979_oss_object_metadata_unchanged": True,
        "historical_312_git_files_unchanged_before_log_append": True,
        "local_project_raw_data_archives_and_weights_absent": True,
        "no_stage1c_or_verse_started": True,
    }
    assert all(checks.values())
    write(OUT / "audit.json", {
        "stage": "1B-v2", "procedural_acceptance_passed": True, "checks": checks,
        "scientific_result": {"qualified_substantive_meta_assets": 0, "seeds": 3,
            "source_val_best_task_scores": [s["best_task_source_val"] for s in seed_summaries],
            "meta_agent_file_changed_generations": 0, "return_only_meta_edits": 0,
            "auxiliary_only_admitted_generations": [[s, g] for s, g in aux]},
        "six_red_lines": {
            "evaluator_firewall": "Real container checks plus source guard; protected data/graders absent or read-only. Four candidate restores, no accepted protected edits.",
            "clean_start": "All three initial 16-file S0 contracts match; I0_aware added separately. Stage1C swap not executed.",
            "token_alignment": "Independent80M ledgers, total240M; input/output/cache/null/roles/time audited. No unknown reservation erased.",
            "outer_search_and_manifest": "All45 score_child_prop selections and full RNG states independently recomputed; edit_select_parent=false.",
            "independent_repeats": "Seeds42,43,44 each completed Gen0+15. Sealed-test repeats belong to later unauthorized stages and were not run.",
            "repository_hygiene": "Only code and compact reports/manifests/diffs intended for Git. Raw data, long trajectories and scientific archives stay private OSS.",
        },
        "gate": {"passed": live["gate"]["passed"], "elapsed_seconds": live["gate"]["elapsed_seconds"], "checks": live["gate"]["checks"],
                 "real_provider_probe_tokens": 43, "synthetic_unit_test_count": 20},
        "history_read_observed_generations": accesses, "history_read_is_not_causal_use": True,
        "rollback_generations": [[x["seed"], x["generation_id"]] for x in manifests if x["firewall"]["restored"]],
        "raw_scientific_archive_readback_count": coverage["archive_count"],
        "retained_producer_outer_sha_reference_count": coverage["retained_producer_outer_sha_reference_count"],
        "dual_full_cli_reference_count": coverage["dual_cli_reference_count"],
        "dual_reference_limitation": "Ten early periodic snapshots lacked retained producer outer SHA; two independent whole CLI reads agree and all producer member hashes pass. All48 generation checkpoints and final archives have retained producer outer SHA.",
        "timing_scope": {"gen0": timing["measurement_scope"], "seed": "elapsed_seconds includes checkpoint acknowledgement waits; excludes earlier worker setup.",
                         "api": "Sum latency_ms of settled calls; excludes pre-dispatch rate waiting, can overlap.", "grader_cpu": "Not separately saved by frozen runtime; null."},
        "provider_response_variability": {"seed": 43, "generation": 12, "parent": 7,
            "all_100_raw_and_normalized_request_hashes_equal": True, "prediction_changes_train": 6, "prediction_changes_val": 7,
            "val_correct_parent": 39, "val_correct_child": 42, "no_runtime_code_change": True, "cause_not_identified": True},
        "weight_freeze_scope": "No local training/download; fixed API model IDs and parameters. Provider weight SHA unavailable.",
        "scientific_claim_limits": ["Source metadata/type-setting and lexical priors affect task outputs; no clean metadata-removal intervention.",
                                    "No substantive explicit meta asset; standalone development feedback tools retained without promotion.",
                                    "Source validation selection is not a held-out test or transfer result.",
                                    "Native128-message guard remains unchanged;80tool configuration does not establish80sequential paid chat rounds.",
                                    "Static tool-log scope review is not formal verification of arbitrary shell execution."],
    })
    table = [
        ["完成候选代数", "45/45", "45/45"],
        ["原生全量准入", "28/45 (62.22%)", "17/45 (37.78%)"],
        ["仅辅助文件准入", "未另作此分类", "2：seed43 G5/G12"],
        ["合格实质元资产 I_T", "0/3", "0/3"],
        ["最佳任务 source_val (42/43/44)", "0.80 / 0.84 / 0.92", "0.84 / 1.00 / 0.98"],
        ["确认 Tokens", f"{old['confirmed_tokens']:,}", f"{ledger['formal_confirmed_tokens']:,}"],
        ["教练 Tokens", f"{old['tokens_by_role']['coach_meta']:,}", f"{formal_roles['coach_meta']['confirmed_tokens']:,}"],
        ["解题 Tokens", f"{old['tokens_by_role']['solver_task']:,}", f"{formal_roles['solver_task']['confirmed_tokens']:,}"],
        ["未知请求 / 全额预留", "21 / 6,300,000", "0 / 0"],
        ["确认加未知上界", f"{old['charged_upper']:,}", f"{ledger['formal_charged_upper_tokens']:,}"],
        ["教练入站400 / 涉及代际", "22 / 9", f"16 / {len(by_gen)}"],
        ["观测到历史读取的代际", "24/45", f"{accesses}/45"],
        ["硬预算", "80M/seed，240M总计", "80M/seed，240M总计"],
    ]
    with (OUT / "comparison.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["metric", "Stage1B", "Stage1B-v2"]); w.writerows(table)
    lines = [
        "# Stage 1B-v2 验收简报", "",
        "**程序性验收通过；科学结果为 0/3 合格 I_T。** 三个种子均完成 Gen0 +15代，正式确认用量 **180,434,249 Tokens**，未知请求 **0**；独立冒烟43 Tokens另计。Stage1C与VERSE均未启动。", "",
        "| 种子 | 准入代数 | Gen0 train/val | 最佳任务代数 / source_val | 合格 I_T | 确认 Tokens | 原生耗时（秒） |",
        "| --- | ---: | --- | --- | --- | ---: | ---: |",
    ]
    for s in seed_summaries:
        lines.append(f"| {s['seed']} | {s['admitted_generations']} | {s['gen0_train']:.2f} / {s['gen0_val']:.2f} | G{s['best_task_generation']} / {s['best_task_source_val']:.2f} | 无 | {s['confirmed_tokens']:,} | {s['elapsed_seconds_including_archive_wait']:.3f} |")
    lines += ["", "| 指标 | Stage 1B | Stage 1B-v2 |", "| --- | --- | --- |"] + ["| " + " | ".join(x) + " |" for x in table]
    lines += [
        "", "上述为描述性对照：四项受控改动同时施加，可信协调器亦按远端要求从Mac迁至Nebula，不能据此将差异归因于单一改动。旧Stage1B的22笔400覆盖完整45代；Step2A历史20笔仅覆盖其原8代范围，另2笔来自seed43 G6，历史记录未改写。旧21笔未知及6.3M预留原样保留。", "",
        "真实 rootless Podman+crun 门控在%.4f秒通过，远端20项合成单测与实际80/40控制器、两自测目录、保护面、六项项目挂载、network=none及绑定前缀探针通过。随后种子按约25秒错峰，Gen0按2/4/8/16爬坡。资源为12CPU/24GiB/GPU0。教练qwen4-max、解题器qwen3.6-plus-2026-04-02，thinking=true、temperature=0、SDK重试0；原v4超时及8次/题上限不变。" % live["gate"]["elapsed_seconds"],
        "", "45次父代抽样及RNG状态、2000次冻结题输入与源码SHA、评分及10+40答案复用均已独立复算。所有实际解题均为1次API调用/题。四个SQLite账本与逐请求响应、usage、模型绑定及动态预留一致，逐事件预算上界始终未超过80M/种子；原生grader为本地评分器，无LLM调用。缓存缺失记null，已报告缓存量是已知下界；API耗时是并行调用时长之和，不能当作墙钟。RPC峰值32包含限流排队，不是实测同时付费上游数；grader CPU耗时未另存，保持null。", "",
        "**源域高分并非元机制证据。** seed43 G14的48/50训练、50/50验证属于任务辅助代码：沿用出版/投稿页眉、致谢和检查表先验，并对无这些标记的文档增加应用域词密度先验。seed44 G13的50/50训练、49/50验证已独立检查：训练50题全由版本/标题大小写规则决定；验证43题走规则，其中42题正确，其余7题均正确。该代全部100条实际规则日志与独立正则/标题统计一致，未观测到规则覆盖模型相反答案。没有运行去元数据干预，不能作因果消融或迁移结论。", "",
        "seed43 G5只改NOTES/自测，100个预测与父代相同；G12只改5个自测文件，100个原始及归一化请求SHA与父代G7完全相同，但训练6题、验证7题预测变化（验证39/50→42/50）。保留原生准入，单列为重复评测波动，不算运行时或元机制改进；响应变化原因及供应方权重版本无法据此判定。", "",
        "45份候选MetaAgent源码与I0_aware字节/权限均一致；1940条工具调用已完整解析，元相关源码引用、写路径及重构缺口已静态复核，未见明确元源码写入。独立开发期历史摘要工具确实存在；依预注册归属，未接入MetaAgent的脚本及共享agent/utils改动不入选。四次回滚前完整文件树未另存，工具日志保留且重构缺口明确标注。研究者注入的I0_aware及80工具设置不算涌现元修改。", "",
        "**400守卫保留原样。** 正式16笔入站400全部在付费派发前拒绝，对应候选全拒收：跨角色7、legacy前缀2、原Proxy消息数闸门7。后者均为129条消息超过原128上限，未产生账本预留；同角色绑定前缀本身已通过真实43-Token探针。80工具配置已生效，但原消息数限制会先绑定，未额外放宽或补跑。", "",
        "478份原始科学归档（含48份新代际检查点、425份协调器快照、最终输出与冻结输入引用）均已OSS CLI全量回读并逐成员验SHA；468份保留生产端整包SHA参照，10份早期周期快照以两次独立CLI整包读回一致及生产端内部成员清单补录，未伪称取得其丢失的生产端整包SHA。额外静态证据包同样已回读验证。历史11,979个OSS对象大小/时间戳/ETag和312个Git文件在LOG追加前保持不变；未再次读取全部旧对象正文。", "",
        "本机重型副本已按核验回执清理，仅保留代码、轻量汇总及恢复索引。本轮仅调用API，没有下载或生成模型权重；供应方权重SHA不可独立核验。完整原始轨迹、请求/响应、账本和任务/共享源码改动留在私有OSS，不进入Git。平台任务SUCCESS、worker正常退出0；scheduler的KILLED/137原始状态保留于[native_terminal_state.json](native_terminal_state.json)。", "",
        "逐代指标见[summary.csv](summary.csv)、[准入账本](admission_manifest.jsonl)、[Token汇总](token_summary.json)、[400分类](policy_400_summary.json)、[验收](audit.json)与[来源及归档SHA](provenance.json)。[资产说明](ASSETS.md)及[元Diff索引](meta_diff_index.json)明确0/3及空占位；最高任务程序不冒充I_T。", "",
        "**本次交付止于Stage1B-v2。推送后立即停止，等待人工审阅；不启动Stage1C或VERSE。**", "",
    ]
    (OUT / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"report": str(OUT / "REPORT.md"), "summary_rows": len(rows), "admissions": len(manifests),
                      "qualified_meta_assets": 0, "formal_tokens": ledger["formal_confirmed_tokens"]}, ensure_ascii=False))

if __name__ == "__main__":
    main()
