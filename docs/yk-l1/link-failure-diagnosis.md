# YK-L1 断连定位：其他设备可连、本机无法复连

工具：`deliverables/yk-l1/yk-l1-diagnose-link.sh`（上传到设备后
`sh yk-l1-diagnose-link.sh ...` 执行；`--classify` 模式可在任何主机上
对已保存的证据目录重新出结论）。目标场景：**断连、无法复连、而其他设备
能连同一上游热点**——此时上游可达性、密码（他机在用）、信道（他机在用）
等公共因素已被排除，差分空间收敛到本机侧六类原因，逐一用证据切开。

## 证据阶梯（工具按此采集）

1. **配置快照**（只读 nvram + 生成的 AP.dat）：射频开关、存储信道、
   首选 BSSID、安全参数、恢复开关/暂停、ApCliEnable。**从不读取或输出
   WPA 预共享密钥**（源码断言 `rt_sta_wpa_psk`/`ApCliWpaPsk` 零引用）。
2. **恢复 worker 状态**：进程在否、`/tmp/ykl1-recovery.status`
   （state/arp/age）、最近 40 条 `YK-L1 recovery` 事件
   （scan-not-started、no-eligible-candidate、radio-restart-requested…）。
3. **站点扫描**（`--scan` 触发一次，固定列格式由驱动
   `RTMPCommSiteSurveyData` 决定，工具按列解析）：目标 SSID 是否可见、
   出现于哪些信道、安全串、首选 BSSID 是否在场、总 BSS 数。
4. **受控入网尝试**（`--join`）：暂停恢复（RAM 级 `ykl1_recovery_paused`，
   trap 恢复）→ `set Debug=3` 提升驱动日志级别（默认
   `RT_DEBUG_ERROR`，auth/握手阶段全是 TRACE 级；退出时恢复为 1）→
   弹跳 `ApCliEnable` → 最多等 20 秒 → 截取 syslog 增量。
   阶段判据全部锚定驱动源码中的真实字符串：
   - `APCLI AUTH - AuthTimeout` → AUTH 发出无响应；
   - `Receive AUTH_RSP seq#2 to me (Alg=…, Status=…)` → 上游有应答，
     `Status≠0` 即**上游主动拒绝**（准入类）；
   - `ApCliValidateRSNIE - Validate RSIE Failure` / `authentication mode
     doesn't match` → 安全参数漂移（ERROR 级，默认即可见）；
   - `MIC Different in pairwise msg` / `Replay Counter Different` →
     4-way 握手 PTK 推导失败 → **存储密码不匹配**；
   - `!!! APCLI LINK UP/DOWN`（printk，始终可见）→ 关联结果。
5. **身份 A/B**（`--mac-ab`）：入网失败后 touch
   `/tmp/rc_notification/restart_wifi_rt`（与 notify_rc 完全同协议，
   rc.c:1443 处理）→ 全量无线重启触发隐私模块的**每次重启随机身份轮换**
   → 第二次入网。新 MAC 连上 → **上游按 MAC 拦截本机确认**。

## 判定决策树（分类器规则，`--classify` 输出 F 行）

| 证据组合 | 结论 | 置信度 |
|---|---|---|
| rt_radio_x=0 / ApCliEnable=0 | 配置阻断 | CONFIRMED |
| 活动扫描 total_bss=0（他机可见） | 本机接收/射频/驱动状态 | CONFIRMED |
| 目标可见但信道 ≠ 存储信道 | 信道漂移（join 同时失败即因果） | CONFIRMED |
| 目标安全串 ≠ 配置 / RSN 校验失败 | 安全参数漂移 | CONFIRMED |
| AUTH 收到 Status≠0 | 上游主动拒绝本机身份（准入控制） | CONFIRMED |
| join1 AUTH 无响应 + 轮换身份后连上 | **MAC 过滤确认** | CONFIRMED |
| join1 AUTH 无响应 + 轮换后仍无声 | 白名单式准入 vs 本机发射通路 | NEEDS-EXTERNAL |
| 4-way MIC/Replay 失败 | 存储 PSK 与上游不一致 | LIKELY |
| 目标不可见但有其他 BSS | 上游或在 5GHz（本机仅 2.4G）/ 隐藏 SSID / AP 真不在 | NEEDS-EXTERNAL |
| 关联成功但网关 ARP 失败 | 数据路径（MAT/桥接/上游侧），非关联问题 | CONFIRMED |
| 首选 BSSID 缺席、同名他 BSSID 在场 | 陈旧 BSSID 锁定（需 3 次扫描回退 + worker 存活） | LIKELY |
| 恢复已开但 worker 进程不在 | 恢复未运行，断连状态会持续 | LIKELY |
| worker 日志有 scan-not-started/ABI 错误 | 驱动扫描状态缺陷类 | CONFIRMED→LIKELY |
| 调试未提级 / 日志为空 / 提级仍零输出 | 证据不足，给出重跑指引 | INCONCLUSIVE |

每条结论都带 `E1–E6` 原始证据行；`L1–L3` 固定输出能力边界。

## 用法（设备侧，经 LAN 管理入口，与上游是否在线无关）

前置：管理 PC 用网线接 YK-L1 的 LAN 口（静态或上游 DHCP 均可，管理地址
`192.168.6.2`）；若设备未开 SSH，在 Web 界面「系统管理→服务」启用后使用。
脚本在仓库 `deliverables/yk-l1/yk-l1-diagnose-link.sh`。

**0) 传上设备（PC 端执行一次）**

```sh
scp deliverables/yk-l1/yk-l1-diagnose-link.sh admin@192.168.6.2:/tmp/
```

**1–4) 在设备 SSH 会话里逐级加档（每档都会打印证据目录与 F 结论）**

```sh
# 1) 只读盘点（默认档，零射频操作）：先看 worker 活着没、配置漂移没、
#    最近事件。若 F 行已给出 CONFIRMED（如 recovery-disabled、radio-off、
#    channel-drift），到此为止，不必加档。
sh /tmp/yk-l1-diagnose-link.sh --read-only

# 2) 目标可见性未知时：加一次显式扫描（短暂占用空口）。
#    total_bss=0 → rx-deaf；目标缺席 → band-or-hidden（去能连的设备上
#    核对频段/SSID）；信道或安全串不符 → 直接 CONFIRMED。
sh /tmp/yk-l1-diagnose-link.sh --scan

# 3) 仍无结论且怀疑入网阶段：受控入网尝试（RAM 级暂停恢复、提驱动日志级、
#    弹跳 ApCliEnable，≤20 秒，结束自动恢复现场）。
#    AuthTimeout → silent-auth(NEEDS-AB)；Status≠0 → auth-rejected；
#    MIC/Replay → psk-mismatch；RSN 失败 → security-mismatch；
#    LINK UP 但 ARP 不通 → data-path。
sh /tmp/yk-l1-diagnose-link.sh --join

# 4) 上一步为 silent-auth 时做身份 A/B（确认/排除 MAC 过滤，全程 ≤90 秒）：
#    换身份后连上 → mac-filter CONFIRMED；仍无声 → NEEDS-EXTERNAL。
sh /tmp/yk-l1-diagnose-link.sh --mac-ab
```

**5) 取回证据（PC 端执行）**

```sh
scp -r admin@192.168.6.2:/tmp/yk-l1-link-diag-* .
```

证据目录（默认 `/tmp/yk-l1-link-diag-<时间>/`，**不含预共享密钥**）里的
`config.txt`、`survey.txt`、`joinN.log`、`worker_events.txt` 等随时可在
任何主机上重新出结论，不依赖设备在线：

```sh
sh deliverables/yk-l1/yk-l1-diagnose-link.sh --classify yk-l1-link-diag-20261220-120000
```

**输出格式**：`E1–E6` 为原始证据行（worker/配置/扫描/入网阶段/身份轮换），
`F<n> <置信度> <规则>: <依据>` 为结论（如 `F2 CONFIRMED channel-drift:
configured channel 4, target visible on 7`），`L1–L3` 为固定边界声明。
`INCONCLUSIVE` 行会直接给出下一步（补 `--scan`、重跑 `--join` 等）。

## 安全边界

- 不写 flash、不 commit NVRAM、不动桥/DHCP/管理地址/LAN/IPv6；
  `ykl1_recovery_paused` 与驱动 Debug 级别均为运行态，trap 恢复，重启即清。
- 每次入网上限 20 秒，`--mac-ab` 全程约 90 秒封顶；管理走有线，不受射频
  操作影响；单次扫描与客户端弹跳与恢复 worker 日常行为同路径。
- A/B 的身份轮换就是固件既有的“每次全无线重启换身份”，不引入新能力。

## 明确边界（与 inventory 同口径）

- 本机 2.4GHz-only：“他机能连”必须在同频段同 SSID 上核对，否则
  band-or-hidden 只能给 NEEDS-EXTERNAL。
- 白名单式 MAC 准入与本机发射通路故障，设备侧在身份轮换后仍同貌，
  无法进一步区分；需要上游侧日志或换硬件对照。
- 结论收窄的是本机侧原因空间，不构成对上游策略的证明。
- 主机回归 22 项覆盖全部判定规则（含判别性场景），不替代一次真实设备
  运行；首次设备运行建议从 `--read-only` 开始逐级加档。
