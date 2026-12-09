# YK-L1 一次性 OpenWrt → Padavan 迁移（实验性）

**不是 LuCI 升级包，不要上传 LuCI，不要直接对 .bin 执行 sysupgrade。**
仅适用于本次已核验的那一台 YK-L1：OpenWrt 21.02.7、已备份的 Breed/Factory/空环境，
和 SHA256 为 `d673575f9e902401d9cd19aa3b0195d0f6a54dcd9f4a1d1f1205375d4fda7529` 的 Padavan 镜像。
含上游无线密码，不要转发；该固件尚未实机验证。默认 Padavan 管理账户/密码为 admin/admin，
恢复连接后立即修改。下游 AP 关闭，LAN 管理地址 192.168.6.2；PC 继续使用上游 DHCP。

## 风险与实现

- 这不是双系统，**没有已验证的自动回滚**。Breed 存在不代表能从互联网远程进入救援。
- 远程 PC 会断网；若无线连接、DHCP、启动失败，可能必须现场恢复。
- IPv6、DHCP 穿透、USB 和负载稳定性仍需实机验收；不能把编译/CRC 成功当成业务可用证明。
- payload 是完整 0x1FB0000（33,226,752）字节的 OpenWrt firmware 区：
  原 Padavan uImage + 0xff 填充。将清除旧 OpenWrt 系统、overlay 以及未来 Padavan Storage 的旧内容。
  不写 Bootloader、u-boot-env/Config、Factory；不调整 Breed 环境。
- updater 核验板型、版本、分区编号/大小、三个已备份分区 SHA256、完整 payload SHA256、已审阅升级函数及内存。
- 唯一刷写入口是 OpenWrt `/sbin/sysupgrade -n -F` 的 RAM/procd 流程。
  `-n` 不保留不兼容的旧配置；`-F` 绕过缺失 OpenWrt 元数据的检查，不是通用刷机建议。
  本包通过严格独立校验来限制该操作，但不消除断电/启动/硬件兼容风险。

## 1. PC 上准备与备份（先不要在路由器解压大 payload）

在 PC 解开 Actions 附件，再解开其中的 tar.gz。验证 SHA256SUMS。
只把小文件 `migrate.sh` 上传为路由器 `/tmp/yk-l1-migrate.sh`，然后在 OpenWrt：

```sh
sh /tmp/yk-l1-migrate.sh --backup
sysupgrade -b /tmp/yk-l1-openwrt-config.tar.gz
```

此模式只读 Flash，向 `/tmp/yk-l1-original/` 保存完整 firmware 和三个关键区。
这是运行中快照，不保证可写 overlay 的文件系统原子一致性，因此还要保存上述配置备份。
把整个目录和配置包下载到 **PC**，在 PC 验证目录内 SHA256SUMS，确保文件可读。
firmware 原始备份应为 33,226,752 字节。不要只把备份留在路由器。

确认 PC 副本已完整保存后，删除路由器 `/tmp/yk-l1-original/` 临时副本以释放 RAM。
不要为了腾空间删除唯一备份。备份不是自动回滚。

## 2. 将迁移目录传到路由器 /tmp，再只读检查

推荐从 PC 直接上传已解压目录，避免路由器同时保留压缩包和解压后的 33 MB payload。
最终路径应为 `/tmp/yk-l1-one-time-migration/`，内含 migrate.sh、.bin、清单及说明。

```sh
cd /tmp/yk-l1-one-time-migration
sha256sum -c SHA256SUMS
sh migrate.sh --check
```

**先保存并检查完整输出。** 检查失败就停止；不要修改哈希、关掉检查或自行执行强刷。
检查通过只表示已知条件匹配，不代表已验证硬件启动或具有远程恢复手段。
脚本 pin 住官方 platform.sh 和已审阅的 get_image/default_do_upgrade；若本机有差异会拒绝。
`--check` 不写 Flash、不重启。

## 3. 不可逆刷写（先不要跳过检查直接执行）

仅当备份已保存到 PC、`--check` 全部通过、电源稳定、且接受失败后需要现场恢复时：

```sh
cd /tmp/yk-l1-one-time-migration
sh migrate.sh --flash --backups-saved-off-device --accept-no-remote-rollback
```

两个参数仅是人的声明，脚本不能证明你真的将备份带离设备。
随后 SSH 和 PC 的网络连接会中断；不要在写入或启动时断电，不要并行运行其他升级。
若命令报错，保留完整输出，不要直接重试或擦除分区。锁目录用于阻止并发，不是回滚机制。

## 4. 恢复后

确认 PC 重新获得上游 DHCP、默认网关/DNS正确，访问 `192.168.6.2` 修改管理密码。
验证 IPv4 与公网 IPv6（包括实际需要的入站）、无线只 STA、USB，再逐步恢复 PCDN 负载。
若无法恢复远程连接，没有可从此断网 PC 执行的自动救援步骤。
