# Phase 2B-Rev2：2B-0 失败止损

本目录保留本轮实际提交的实现与只读交付工具。正式离线验收仅执行一次（v3）；51 项历史回归、12 项基础契约及 9 项 IMO 契约通过，完整合成循环最终 PID namespace 断言失败。不得自动修改或重跑，也不得读取模型密钥、进入 2B-1/2/3、Phase 2C、Stage 1C 或评测封存集。

当前实现中的失败断言有意保持不变。诊断基于已验 SHA 的原始失败归档，不构成修复后的验收。两个早期包在测试开始前撤回，全部快照与撤回记录纳入独立 Rev2 私有 OSS 交付归档。

`write_stop_report.py` 仅复算既有回执并生成轻量报告；`inspect_failure.py` 仅分析既有失败归档；history / archive / cleanup 工具仅承担指导书第六章的只读历史校验、归档及精确清理工作。它们不授权新实验。

正式结果见 `results/round2_verse/phase2b_rev2/PHASE2B_REV2_REPORT.md`。新的实验必须重新获得明确人工审阅放行，并使用新的独立运行路径；已封存的 Stage 1A–1B-v2、Phase 2A、98bad00 及本轮失败证据均不可覆写。
