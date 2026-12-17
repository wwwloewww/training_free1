"""Public, non-pooled supplement report. Run only after delivery verification."""
from .history import PUBLIC, ROOT, read
from .deliver import public_check, REPORT
from .policy import AUTH, CLOSED, V13_NAME


def main():
    final = read(PUBLIC / 'final_process_shutdown.json')
    checks = read(PUBLIC / 'delivery_archive.json')
    token = read(PUBLIC / 'token_summary.json')
    scores = read(PUBLIC / 'cell3a_swe_kimi_source3.json')
    startup = read(PUBLIC / 'rock_startup_telemetry.json')
    old = read(PUBLIC.parent / V13_NAME / 'cell3a_swe_kimi_source3.json')['source_cases']
    assert old[1]['passed'] and old[1]['pytest_counts'] == {'passed': 317}
    assert final['authorizations'] == CLOSED and final['terminal']
    assert all(final[n] == 0 for n in ('active_nebula_jobs', 'remaining_rock_instances',
                'remaining_encrypted_objects', 'remaining_work_files', 'remaining_keychain_items'))
    assert checks['oss_cli_full_readback_verified'] and checks['nested_worker_members_verified']
    assert scores['pass_at_1'] is scores['normal_completion_rate'] is None
    assert scores['supplemental_only'] and [r['index'] for r in scores['source_cases']] == [2, 0]
    assert final['verified_worker_sha256'] == 'e5dbc490b9ad0cd25414a6c88c7c99450263244ce7a16306be5f96fa8966f253'
    assert token['cumulative_confirmed_tokens'] == token['confirmed_tokens'] + AUTH['prior_confirmed_tokens']
    names = {2: 'aeye-lab__pymovements-1408', 0: 'stellarmesh__stellarmesh-51'}
    rows, outcomes = [], []
    proofs = []
    for row in scores['source_cases']:
        i = row['index']
        name = names[i]
        counts = row.get('pytest_counts') or {}
        status = ('通过' if row['passed'] else '未通过') if row['scored'] else '未评分'
        if row['scored']:
            assert row['grader_log_sha256_verified']
            proofs += [f"### {name}", '', f"- 判分日志 SHA-256 `{row['grader_log_sha256']}`",
                       f"- 补丁 SHA-256 `{row['patch_sha256']}`",
                       f"- 判分回执 SHA-256 `{row['checkpoint_sha256']}`",
                       f"- OSS 独立回读核验 {row.get('oss_checkpoint_cli_verified', False)}", '']
        if i == 2:
            assert row['calls'] == row['tokens'] == 0
        outcome = '，'.join(f'{k} {n}' for k, n in counts.items()) or '—'
        rows.append(f"| {name} | {status} | {outcome} | {row['calls']} | {row['tokens']:,} | "
                    f"{row['elapsed_seconds']} | {row.get('cleanup', '—')} |")
        outcomes.append(name + ' ' + status)
    lines = [
        '# Phase 2C-P3 v14 两题补测', '',
        f"星云作业 `{final['task_id']}`，终态 `{final['nebula_status']}`。使用 nebula_dev 的 12 CPU，0 GPU。"
        "ROCK 使用 my_project 的 vpc-sg-a，磁盘 20g。沿用 v6 隔离门控和 v13 的 Stage A，未重跑合成对话。", '',
        '第三题在新沙箱只判 v13 已提交的原补丁。第一题使用 kimi-k3 重新求解，单次输出上限 16,384，'
        '温度 0。第二题 pyinaturalist-643 沿用 v13 官方 317/317 记录，本轮未执行。'
        '两次求解配置不同，且第一题是获知中断后的补测，不合并计算三题 Pass@1，不变更模型准入。', '',
        '| 任务 | 官方判分 | pytest 摘要 | 请求 | Token | 秒 | 清理 |',
        '| --- | --- | --- | ---: | ---: | ---: | --- |', *rows, '',
        '## 未通过的原因', '',
        '第三题的绘图测试出现断言失败。第一题两项测试均报 TypeError，Geometry 构造函数不接受 surfaces 参数。'
        '这两项属于 pytest 错误，单列的 9 条警告不计入测试数。第一题 45 次请求的 max_tokens 均为 16,384，'
        '本次实际最大 completion_tokens 为 3,898。不能据此将正常提交归因于放宽上限。', '',
        '## 证据与回收', '',
        'ROCK 输出按 stdout、stderr 分别核对 SHA，再将日志和判分回执原子写入私有目录。'
        '在关闭沙箱前，独立上传每题检查点并核验。收集时再用 OSS CLI 比对字节，按官方脚本复核分数。'
        '判分异常和清理异常分开记录。', '',
        f"沙箱启动尝试 {startup['total_attempts']} 次，stop 异常 {len(startup.get('stop_errors', []))} 次。"
        '活动星云作业、活动沙箱、加密信封、本轮工作副本及本轮新增钥匙串项均为 0。四项授权保持关闭。', '',
        *proofs, '## 账本与归档', '',
        f"本次 {token['calls']} 次请求，确认 {token['confirmed_tokens']:,} Token。"
        f"与 v13 合计 {token['cumulative_confirmed_tokens']:,} / 3,000,000。未释放预留 {token['retained_reservations']}，"
        f"未知请求 {token['unknown_requests']}，越界 {token['bound_violations']}，模型身份不符 {token['response_identity_mismatches']}。"
        f"核验 {token['verified_intervals']} 个请求间隔，最短 {token['observed_min_interval']} 秒。", '',
        f"离线测试 {checks['offline_tests_passed']} 项、打包测试 {checks['bundled_tests_passed']} 项、"
        f"归档前复验 {checks['postrun_offline_tests_passed']} 项通过，均为零模型调用。"
        f"OSS 全量回读外层 {checks['members']} 个成员，嵌套工作包 {checks['worker_members']} 个成员。", '',
        '星云列表的 successful 与详情的 SUCCESS 指向同一作业。终态核验在作业结束后兼容该拼写，'
        '原提交包仍按提交前的清单和控制器哈希核验。', '',
        f"交付 SHA-256 `{checks['sha256']}`。", '']
    REPORT.write_text('\n'.join(lines))
    public_check(REPORT)
    log = ROOT / 'LOG.md'
    if checks['sha256'] not in log.read_text():
        with log.open('a') as f:
            f.write('- 2026-12-17 Phase 2C-P3 v14 两题补测，' + '，'.join(outcomes)
                    + f"。新增 {token['confirmed_tokens']:,} Token。第三题只重判，第二题未运行。"
                    + f"不合并计算 Pass@1，未启动 Phase 2C-1。交付 `{checks['sha256']}`。"
                    + f"见 [补测报告]({REPORT.relative_to(ROOT)})。\n")


if __name__ == '__main__':
    main()
