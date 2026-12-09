# YK-L1 离线操作清单：OpenWrt → Padavan

仅适用于本次已核验的 YK-L1 和本次迁移包。此清单可提前保存在操作 PC 上。

## 必须先接受的边界

- 固件、迁移脚本未实机验证；IPv6、下游 DHCP、首次启动仍有不确定性。
- 下游 PC 断网会中断远程控制；没有已验证的自动回滚或独立救援通道。
- Breed 存在不等于远程能进入 Breed。若无人能现场恢复，最低风险选择是暂不刷写。
- 本次迁移清除 OpenWrt 系统、overlay 和固件尾部旧数据；脚本不直接写 Bootloader、Config、Factory。
  Padavan 启动后会正常使用自己的 Config/Storage 保存配置。
- 不是 LuCI 升级包，不要在 LuCI 上传 .zip、.tar.gz 或 .bin，不要手动对镜像运行裸 mtd 或强制 sysupgrade。
- 任何检查失败就停止。无法在线咨询时，不修改检查逻辑，不临时寻找强刷命令。

## A. 现在先下载到 PC

下载附件（登录 GitHub，保留期 1 天；过期就停止并重新获取，不使用其他镜像替代）：
https://github.com/sdzbzyh/padavan/actions/runs/48038716810/artifacts/16157906679

附件名：yk-l1-one-time-migration-EXPERIMENTAL。
在 PC 解压 ZIP，再解压里面的 yk-l1-one-time-migration.tar.gz。
得到 yk-l1-one-time-migration 目录，应含：

- migrate.sh
- YK-L1-migration.bin
- manifest.json
- SHA256SUMS
- README.md

**使用附件生成的 migrate.sh，不是仓库中带 @PAYLOAD_SHA256@ 占位符的模板。**

镜像长度：33,226,752 字节。
镜像 SHA256：
1e508d9f3267ec6b16ea51d4fc53d8d27d7d5c079cbbea1b1ee5da4a030c18e4

Windows 可使用 7-Zip 解压，PowerShell 检查镜像：

```powershell
(Get-Item .\YK-L1-migration.bin).Length
(Get-FileHash .\YK-L1-migration.bin -Algorithm SHA256).Hash
```

Linux/macOS 可用 `wc -c` 和 `sha256sum`（macOS 为 `shasum -a 256`）。
保存本清单、README 和校验清单到 PC。包和备份包含敏感配置，不要转发。

## B. 操作前准备

1. 确认仍可从下游 PC 访问当前 OpenWrt，并知道当前 SSH 登录地址；不要假定当前 SSH 地址一定是 192.168.6.2。
2. 保持 YK-L1 与 PC 的 LAN 网线不变。不要改上游 Wi-Fi、BSSID、密码和信道。
3. 尽可能暂停下游 PCDN/大流量任务，避免长时间升级时无线不稳定；不要关闭维持你远程控制 PC 所需的程序。
4. 保证供电稳定；不要并行运行其他升级、整机重启或定时断电。
5. 终端开启“保存全部会话日志”，日志保存到 PC。不要靠 `| tee` 判断升级成功（可能掩盖退出状态）。
6. 文件传输使用原有工具，保持脚本 LF 换行、二进制原样传输。旧 OpenWrt 没有 SFTP 时可用 WinSCP 的 SCP 协议。

## C. 先做完整备份：此时不要上传大镜像

只把 PC 解压目录中的小文件 migrate.sh 上传为：
/tmp/yk-l1-migrate.sh

在 **OpenWrt SSH 终端** 运行：

```sh
sh /tmp/yk-l1-migrate.sh --backup
```

成功应看到 `Saved /tmp/yk-l1-original.`。若出现 REFUSED、报错或备份中断，立即停止，不刷写。
备份目录已存在时，先下载并验证原目录，不为重试而直接删除唯一备份。

随后运行：

```sh
sysupgrade -b /tmp/yk-l1-openwrt-config.tar.gz
ls -lh /tmp/yk-l1-openwrt-config.tar.gz
```

若配置备份命令报错或文件为空，停止。

将整个 `/tmp/yk-l1-original/` 目录及 `/tmp/yk-l1-openwrt-config.tar.gz` 下载到 **PC 本地磁盘**。
目录应含四个 .bin、SHA256SUMS、proc-mtd.txt、platform.sh、common.sh。
四个 .bin 长度应为：

| 文件 | 字节 |
|---|---:|
| u-boot.bin | 196608 |
| u-boot-env.bin | 65536 |
| factory.bin | 65536 |
| openwrt-firmware.bin | 33226752 |

在 PC 进入下载的备份目录，验证四个文件与 SHA256SUMS 相符。
Linux：`sha256sum -c SHA256SUMS`；macOS：`shasum -a 256 -c SHA256SUMS`。
Windows PowerShell 可执行以下整个代码块（目录必须是 PC 上下载的备份目录）：

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $lines = @(Get-Content .\SHA256SUMS | Where-Object { $_.Trim() })
    if ($lines.Count -ne 4) { throw 'Expected four backup hashes' }
    foreach ($line in $lines) {
        $parts = $line -split '\s+', 2
        if ($parts.Count -ne 2) { throw 'Invalid checksum line' }
        $name = $parts[1].TrimStart('*')
        $actual = (Get-FileHash -LiteralPath $name -Algorithm SHA256).Hash
        if ($actual -ine $parts[0]) { throw "SHA256 mismatch: $name" }
        Write-Host "$name OK"
    }
}
```

必须四个都是 OK，并确认配置备份也已下载、可打开归档列表。
运行中的 firmware 原始备份不保证 overlay 的原子一致性，不能代替配置备份。
这些备份不能在断网后自动回滚，也不能保证没有现场操作就能恢复。

**仅在 PC 副本全部完整、校验通过后**，在 OpenWrt 删除临时原始备份以腾出 RAM：

```sh
rm -r /tmp/yk-l1-original
```

不要删除 PC 上的备份。不要把尚未下载的唯一副本删除。

## D. 上传迁移目录并只读检查

从 PC 把已解压的整个目录上传为：
/tmp/yk-l1-one-time-migration/

不要把压缩包和大镜像一起留在路由器，也不要把目录传到 /overlay 或 /root。
目录层次必须如下，不能多套一层：
/tmp/yk-l1-one-time-migration/migrate.sh
/tmp/yk-l1-one-time-migration/YK-L1-migration.bin

在 **OpenWrt SSH 终端**：

```sh
cd /tmp/yk-l1-one-time-migration
sha256sum -c SHA256SUMS
```

只有清单中每一项都是 OK 才执行下一条：

```sh
sh migrate.sh --check
```

成功输出最后应含：

```text
Device hashes, geometry, payload SHA256 and reviewed upgrade path match.
...
CHECK ONLY: no flash writes, erase or reboot performed.
```

警告 DHCP/IPv6/启动未经实机验证是正常风险提示，不是可以忽略的故障。
任何 REFUSED、missing、mismatch、内存不足或没有成功结束都必须停止。
不要手动更改文件哈希、升级函数、设备校验或启动器。
如果 --check 失败，设备此时尚未被脚本刷写，保留原 OpenWrt，带回日志后再处理。

## E. 最后一次确认与不可逆刷写

再次确认：PC 上完整备份及配置备份已经保存并校验；D 阶段全通过；电源稳定；无其他升级；
你接受失败后可能需要现场进入 Breed 或串口恢复、远程 PC 可能永久离线。
如不接受，停在这里，不执行以下命令。

在相同 OpenWrt SSH 终端执行一次：

```sh
cd /tmp/yk-l1-one-time-migration
sh migrate.sh --flash --backups-saved-off-device --accept-no-remote-rollback
```

此模式会重新检查条件，再调用系统自己的 RAM/procd 升级流程。
两个确认参数只是你的声明，脚本无法验证备份真的已离机。
- 不要添加管道、后台 `&` 或自行更改命令。
- SSH 和远程 PC 会断线，这是预期现象；断线本身不能证明升级成功。
- 不要重复执行，不要反复重启或断电；首次启动至少留出 10–15 分钟观察窗口。
- 如果写入开始后出现错误，不能假定原 OpenWrt 仍完整；保留日志，不要盲目重启或重试。
- `Image check failed but --force given` 可能是缺失 OpenWrt metadata 的预期提示；它只在本脚本先通过独立校验后才被允许。
  其他写入/校验错误不能按此解释。

## F. 连接恢复与验收

不要在远程 PC 尚未恢复连接时假定它可以由你继续操作。
恢复后：
1. PC 的网卡保持自动获取 IPv4/DNS；Windows 用 `ipconfig /all` 查看。
2. 网关/DNS应是上游，IPv4仍在 192.168.6.0/24，而不是另开一个 NAT 网段。
3. 浏览器明确输入 `http://192.168.6.2`，避免强制 HTTPS/旧缓存干扰。
4. 初始管理账户/密码为 admin/admin，马上修改强密码。旧 OpenWrt SSH 会话/账户不沿用；Padavan SSH 默认未启用，可通过 Web 开启。
5. 无线只作 STA，不发射下游 AP。确认关联、下游 DHCP、IPv4，再验证 PCDN 公网 IPv6（包括需要的入站）。
6. 检查 USB 和负载稳定性，逐步恢复 PCDN，不在首次上线时同时调整大量参数。

## G. 失败时的离线决策

- **刷写前检查失败**：停止，不改检查、不强刷，保存日志。可继续使用原 OpenWrt。
- **远程 PC 仍在线但管理页打不开**：先检查它的 IP/网关；显式访问 HTTP；不要恢复出厂或刷第二次。
- **10–15 分钟后远程 PC仍离线**：这是故障排查时间点，不是可安全强制断电的证明。可能是无线、DHCP、启动或上游问题，远程无法据此区分。
- **人在现场、可以实际操作下游 PC 时**：可记录当前网络设置后，将有线网卡临时设为 192.168.6.10/24，不设置网关和 DNS，再试 http://192.168.6.2。
  这只能诊断 LAN 管理，不会修好无线；结束后恢复自动获取。
  **若只是通过网络远程控制该 PC，不要这样改它的网卡，否则可能自行切断剩余远程入口。**
- **需要 Breed/串口恢复**：必须有现场操作能力。此清单不猜测按键时序、Breed 地址或 raw Flash 恢复方法，也不要把备份直接乱刷到不明分区。

结论：本流程提供可执行迁移路径和严格停止条件，不提供“无人值守且保证恢复”的能力。
