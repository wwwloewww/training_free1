# Phase 2C-P3 v14 两题补测

星云作业 `01a282518e2422ca5568a1594429932a`，终态 `SUCCESS`。使用 nebula_dev 的 12 CPU，0 GPU。ROCK 使用 my_project 的 vpc-sg-a，磁盘 20g。沿用 v6 隔离门控和 v13 的 Stage A，未重跑合成对话。

第三题在新沙箱只判 v13 已提交的原补丁。第一题使用 kimi-k3 重新求解，单次输出上限 16,384，温度 0。第二题 pyinaturalist-643 沿用 v13 官方 317/317 记录，本轮未执行。两次求解配置不同，且第一题是获知中断后的补测，不合并计算三题 Pass@1，不变更模型准入。

| 任务 | 官方判分 | pytest 摘要 | 请求 | Token | 秒 | 清理 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| aeye-lab__pymovements-1408 | 未通过 | failed 1，passed 10 | 0 | 0 | 185.258 | verified |
| stellarmesh__stellarmesh-51 | 未通过 | passed 19，warning 9，error 2 | 45 | 1,500,780 | 1130.389 | verified |

## 未通过的原因

第三题的绘图测试出现断言失败。第一题两项测试均报 TypeError，Geometry 构造函数不接受 surfaces 参数。这两项属于 pytest 错误，单列的 9 条警告不计入测试数。第一题 45 次请求的 max_tokens 均为 16,384，本次实际最大 completion_tokens 为 3,898。不能据此将正常提交归因于放宽上限。

## 证据与回收

ROCK 输出按 stdout、stderr 分别核对 SHA，再将日志和判分回执原子写入私有目录。在关闭沙箱前，独立上传每题检查点并核验。收集时再用 OSS CLI 比对字节，按官方脚本复核分数。判分异常和清理异常分开记录。

沙箱启动尝试 3 次，stop 异常 0 次。活动星云作业、活动沙箱、加密信封、本轮工作副本及本轮新增钥匙串项均为 0。四项授权保持关闭。

### aeye-lab__pymovements-1408

- 判分日志 SHA-256 `9e8bf43b985cda4490718bf11a46bfed09b1afa62ee20c6bea23cd1ac024c29b`
- 补丁 SHA-256 `2a55f6f26e30a424c9be24bd196bda8886c67ef22c0991ecf1992f61b718ded8`
- 判分回执 SHA-256 `697b070fc1d370803f14c0ed2dc3e184ae146f5493aa2fb552d748e0c18a9543`
- OSS 独立回读核验 True

### stellarmesh__stellarmesh-51

- 判分日志 SHA-256 `d9cd587b6be4bcf1392337775ddf348b0c6cc6d8bcbbb7a48d39f45df629a2c2`
- 补丁 SHA-256 `82f93eceb5e1455ba318981dd29879b86424b2bbbda6777d70f33ac846f2324b`
- 判分回执 SHA-256 `953fb652002251abc41454ad6df13e61f2e140f4fd7e17e48b28bc9921eed1cf`
- OSS 独立回读核验 True

## 账本与归档

本次 45 次请求，确认 1,500,780 Token。与 v13 合计 1,862,917 / 3,000,000。未释放预留 0，未知请求 0，越界 0，模型身份不符 0。核验 44 个请求间隔，最短 5.001528579741716 秒。

离线测试 96 项、打包测试 92 项、归档前复验 92 项通过，均为零模型调用。OSS 全量回读外层 355 个成员，嵌套工作包 196 个成员。

星云列表的 successful 与详情的 SUCCESS 指向同一作业。终态核验在作业结束后兼容该拼写，原提交包仍按提交前的清单和控制器哈希核验。

交付 SHA-256 `6069600c0d56be39d26669320fc5a3f3ec126f456984a4a3833ae5a68804ea5f`。
