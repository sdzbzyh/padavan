# YK-L1：无线客户端 → LAN 专用配置（实验性）

## 现状与边界

基于用户上传到 `main` 的 `yk-l1/` 三份资料（检查时提交 `8dd6155e5`）：

- OpenWrt 21.02.7 / Linux 5.4.238，MT7620A。
- LAN 管理地址 `192.168.6.2/24`，上游网关/DNS `192.168.6.1`。
- STA 接上游，IPv4 用 relayd；IPv6 用 odhcpd 的 RA/DHCPv6/NDP relay。
- 用户要求 LAN 有线下联、不发射 AP、不做 NAT、保留公网 IPv6 和 USB。
- 日志反复出现 `CTRL-EVENT-BEACON-LOSS`；整点 cron 执行无线重置，随后认证、关联、DHCP 恢复。
  因此不能凭这些日志认定内核死锁或 STA+AP 共存故障。
- 配置是 HT20，`iw dev` 实际却报告 40 MHz。新配置以 20 MHz 为初始值，实机必须核实。
- 上传的 cron 指向 `/usr/bin/auto_restart_wifi.sh`，备份不含此脚本，无法审计其判断条件。

本方案换用 Padavan 的 ApCli + Linux bridge + 驱动 MAT（MAC 地址转换），
不是移植 relayd，也不是 WDS 四地址桥。普通三地址 STA 无法保证下游原始 MAC 端到端透明。
目标是在不做 IP NAT、不充当下游三层网关的前提下，尽量接近无线网线；不承诺任意二层协议透明。

驱动 `rtsoc/2.7.X.X/rt2860v2/common/cmm_mat.c` 已注册 IPv6 handler；
`cmm_mat_ipv6.c` 有 IPv6/MAC 学习、组播地址映射、ND 链路层地址选项改写与 ICMPv6 校验和更新。
这说明它不是仅支持 IPv4 的伪桥，但不构成 IPv6 已通过验证的证明。
例如 DHCPv6 专用改写调用在源码里被注释，扩展头/分片和地址生命周期也需实测。
本轮没有未经验证地修改这部分老驱动。

## 本轮实现

独立模板 `trunk/configs/templates/youku/yk-l1-bridge.config`，只对 YK-L1 启用
`CONFIG_FIRMWARE_YKL1_BRIDGE=y`，普通 YK-L1 模板及其他板型默认值保持不变。

- `wan_route_x=IP_Bridged`，`rt_mode_x=3`（ApCli-only，不是 AP+STA）。
- 固定管理 IP/网关/DNS 如上；不启用 LAN DHCP 服务，不启用 WISP。
- 信道初始值 3、HT20、关闭 AP APSD 和无线 IGMP snooping，关闭 UPnP 默认服务。
  上游当前工作在信道 3；若上游换信道，固定信道配置可能需要人工更新。
- IPv6 编译支持保留，但不启用本机路由器模式的 RA/DHCPv6 服务。
  `ip6_service` 为空是“不启动三层 IPv6 WAN 服务”，不等同于移除内核 IPv6 或禁止桥转发。
- 保留 USB、exFAT、EXT4、NTFS/FUSE、swap 支持；不自动启用 swap。
  USB 存储保留不等于启用 Samba/FTP/打印机服务。
- 保留 Web/HTTPS、Dropbear、SFTP、tcpdump，加入 ndisc6/rdisc6 和中文资源。
  SSH 服务仍沿用原版默认关闭状态，可通过 Web 开启。
- 裁剪下载器、代理 DNS、VPN、共享/打印服务、摄像头、串口和 SFE 等无关组件。
- 不强制超频、不改变发射功率、不引入整点/每日重启。
- 新增 `rt_sta_bssid` / `wl_sta_bssid`，生成 AP.dat 时仅接受规范非零单播 BSSID；空值或非法值回退到 SSID 关联。
  该字段尚无 Web 表单；普通镜像可使用 `nvram set rt_sta_bssid=...` 后提交并重启无线。
- 本轮未安装新看门狗。先验证链路和 IPv6 基线，再增加可区分上游断网/无线故障的分级恢复，避免重启风暴。

## 构建与私有参数

备份里的 SSH 主机密钥、Web 私钥、shadow 不导入 Padavan。
工具仅从 tar 中读取 `etc/config/wireless`，不解包路径、不执行 UCI/脚本，只接受单个启用的 WPA2-PSK STA。

```sh
# 在仓库根目录；BACKUP 替换为备份的本地路径
python3 tools/yk_l1_private.py "$BACKUP"
cp trunk/configs/templates/youku/yk-l1-bridge.config trunk/.config
cd trunk
./build_firmware.sh
```

构建需先按仓库原有流程准备 MIPS 交叉工具链和依赖。当前开发环境没有可用交叉工具链，
本轮尚未完成整固件编译，没有生成可刷写镜像。

生成的 `trunk/configs/boards/YOUKU/YK-L1/bridge-private.h` 已被 Git 忽略，权限为 0600。
它通过专用板型编译标志注入 SSID、PSK、BSSID；不要发布此头文件或含凭据的固件。
未生成头文件时依然可以构建，但默认 SSID 为空，不会自动连接；用网线访问管理 IP 后手动配置。
更改头文件/切换专用模板后应清理相关构建产物重新构建，避免旧的 defaults.o 继续被复用。
CI 构建不会自动从上传备份导入凭据；公开构建只应生成无私有参数的镜像。

这些是出厂默认值，不覆盖已有 Padavan NVRAM。切换时不要导入旧配置；
应在确认固件刷写格式和恢复方式后恢复出厂设置。OpenWrt→Padavan 的跨固件刷写/分区转换不在本轮内，
不能把产物当作 OpenWrt sysupgrade 文件直接使用。先保存原固件、Factory/EEPROM 及可靠恢复入口。

本轮未改原版管理口令（默认 admin）；部署前务必设置强管理密码。
该桥没有上下游安全隔离，上游同网段可能访问其管理服务，不能因为没有 NAT 就忽略管理面安全。
确认 `192.168.6.2` 不与其他设备冲突，且最好不在上游动态地址池内。

## 实机验收（IPv6 为硬性门槛）

先用有线测试电脑代替 PCDN，再逐步加业务负载：

1. LAN 可访问 `192.168.6.2`；无线不连时仍可从同网段静态地址管理。
2. 上游扫描看不到 YK-L1 的 AP；STA 关联指定 BSSID，核对实际信道和带宽。
3. 下游 IPv4 DHCP 从上游获取；默认网关/DNS不是 YK-L1；检查无额外 NAT。
4. 抓取上下游 ARP、DHCP、IPv6 RA/RS/NS/NA、DHCPv6，核对地址选项和返回路径。
5. 下游取得上游公网 IPv6 前缀、默认路由/DNS；测试 IPv6 出站及外部主机主动入站。
   不能只凭 YK-L1 自身 ping6 成功判定合格。
6. 验证 IPv6 DAD、多个临时地址、租约续期、前缀变化、上下游断线重连。
7. 对比直连时的 TTL/Hop Limit、路径、MTU/PMTUD、大包/分片、长 TCP 和 UDP 会话。
8. 用实际 PCDN 负载至少运行 24–72 小时，记录丢包、吞吐、内存、无线重连、USB I/O；不要直接调高 conntrack 或关组播。

若 IPv6 或入站不能满足基线，该镜像不应替换现用设备；再根据抓包定位 MAT/桥接问题，
而不是通过新增 IPv6 NAT、relay 守护进程或定时重启掩盖问题。

## 本地主机测试

```sh
python3 -m unittest discover -s tests -p 'test_yk_l1_bridge.py' -v
git diff --check
```

覆盖无线参数提取/拒绝异常输入、默认值回归（含无无线/无 IPv6 编译路径）、专用配置、
以及宿主机编译执行 BSSID 校验函数。它们不替代 MIPS 完整编译和实机测试。

## 设备实测分区补充

用户随后提供的 `/proc/mtd` 确认：`u-boot=0x30000`、`u-boot-env=0x10000`、
`factory=0x10000`、`firmware=0x1fb0000`，擦除块均为 `0x1000`。
`kernel/rootfs/rootfs_data` 是该 OpenWrt firmware 内部的子分区，不应分别作为跨系统迁移写入目标。
设备约有 93 MiB 空闲 RAM、`/tmp` 约 60 MiB 可用；这有利于暂存，但不能取代实际镜像大小/运行内存检查。
未配置 `/etc/fw_env.config`，不能据此猜测并使用 fw_setenv。

源码 `vendors/Mediatek/Makefile` 表明 YK-L1 常规 `.trx` 产物实际由 mkimage 封装内核和根文件系统；
扩展名本身不说明它是 Broadcom TRX，也不说明 OpenWrt sysupgrade 支持它。
仍需校验真实产物头、引导兼容性、Config/Storage 初始化及重启后的远程管理入口。
目前不提供强制 sysupgrade、裸 mtd 写入或引导环境修改命令。

## 已启动的远程构建与校验工具

当前分支已增加 `workflow_dispatch` 参数 `bake_ykl1_uplink`。仅显式启用时，
`youku/yk-l1-bridge` 构建才会从固定的已上传提交提取无线配置，生成本地忽略头文件；
不打印凭据、不导入备份中的其他文件。启用后镜像仍含明文可提取的无线密码，artifact 仅保留 1 天，
这不是加密或访问控制，不能转发镜像。普通构建不会自动导入参数。

```sh
gh workflow run build.yml --ref arena/51f9b679-padavan \
  -f boards=youku/yk-l1-bridge -f bake_ykl1_uplink=true
```

2026-12-08 已触发运行 `48023779347`，地址：
https://github.com/sdzbzyh/padavan/actions/runs/48023779347
记录时仍在交叉工具链构建阶段，不代表已有成功产物。

新增 `tools/yk_l1_image.py IMAGE --manifest manifest.json`：
校验镜像长度、uImage 头 CRC、payload CRC、YK-L1 型号、Linux/MIPS/LZMA 标志、
内核/根文件系统边界与 SquashFS 范围。清单明确标记尚未实机测试且不是受支持的 OpenWrt sysupgrade 包。

新增 `tools/yk-l1-preflight.sh`：在目标 OpenWrt 上核对板型和已知分区大小/擦除块，
可额外核对镜像 SHA256 和长度。只读、不刷写、不擦除、不重启、不修改引导环境；
检查通过不代表已验证偏移或允许远程刷写。用法：

```sh
sh yk-l1-preflight.sh
# 可选：sh yk-l1-preflight.sh /tmp/IMAGE.trx EXPECTED_SHA256
```

当前远程入口已确认为 LAN 下游 PC，PC 使用上游 DHCP。
无线关联及 DHCP 穿透失败都会导致远程入口失联，没有独立救援通道；自动回滚尚未实现/验证。
因此本轮不提供只靠裸 mtd 写入的自动安装器，不能把预检脚本误认为迁移安装脚本。

## 首次构建与实际产物校验结果

构建 `48023779347` 已成功；另一次检查 `48028440739` 在 GitHub runner 上直接下载实际镜像，
通过结构/CRC/SquashFS 检查，并从解压的 `lib/libshared.so` 确认 SSID、PSK、BSSID 和管理 IP 字符串存在。
本工作区访问附件重定向的 Azure blob/日志域名失败，故没有在本地下载或重验二进制；
验证结果通过 GitHub Checks API 的 notice 取回，详见 `docs/yk-l1/image-inspection.json`。

- 镜像：6,893,737 字节。
- SHA256：`d673575f9e902401d9cd19aa3b0195d0f6a54dcd9f4a1d1f1205375d4fda7529`。
- 内核/根文件系统边界：1,152,416；SquashFS bytes_used：5,741,321。
- load：`0x80000000`，entry：`0x8029d230`。
- 检查包（不是 sysupgrade 安装包）：
  https://github.com/sdzbzyh/padavan/actions/runs/48028440739/artifacts/16153272000
- 包含 `.trx`、清单、SHA256SUMS、只读预检和说明；含无线密码，保留 1 天。

尚未验证启动器兼容、首次启动 NVRAM/Storage 初始化、DHCP 穿透和公网 IPv6。
尤其 OpenWrt 的 `u-boot-env` 与 Padavan 的 `Config` 占用同一物理区域，
在确认当前启动环境前不能为了初始化 Padavan 而擦除该区域。
需先导出启动器、环境和 Factory 并传到下游 PC 保存；备份本身不会提供远程自动回滚。

## 用户启动备份检查

对用户后续上传到 `yk-l1/yk-l1-boot-backup/` 的三个二进制逐一执行 SHA256 校验，全部匹配。
详见 `docs/yk-l1/boot-inspection.json`，没有把设备原始二进制复制到当前分支。

- 启动器实际为 **Breed 1.1 r1337，2021-12-15，git-f9b74d0**，不是原厂 U-Boot。
- 从启动器 `0x2870` 成功解压完整 LZMA 流，得到 281515 字节；含 Youku YK1 板型字符串和 U-Boot uImage 识别字符串。
  这支持继续研究现有 uImage 格式迁移，不等于已执行了实机启动。
- `u-boot-env.bin` 的整个 64 KiB 都为 `0xff`，并非有效 U-Boot 环境。
  因而“该区域有必须迁移的自定义 U-Boot 环境”这一疑虑已排除，不能再把它当作已存在的自定义环境。
  不能从此推断 Breed 的所有设置存在哪里，也不应擦除该区域、改 Breed 或 Factory。
- Factory 备份大小 65536 字节、校验匹配；这不等于验证了射频校准参数语义。

同时检查官方 OpenWrt v21.02.7 的 mt7620 升级脚本：要求 OpenWrt 镜像 metadata，
YK-L1 落入 `default_do_upgrade`，不会自动采用双镜像回滚。
Padavan 产物没有 OpenWrt metadata；普通 `sysupgrade -T` 预期会拒绝它，
这不是应当靠改扩展名解决的问题。目标机器实际脚本仍须与官方版本核对，
不可仅凭版本字符串认定第三方镜像升级行为完全相同。

下一项只读现场检查：在镜像已传到 `/tmp` 的条件下核对 SHA256，执行 `sysupgrade -T`（不使用 `-F`），
并读取 `/lib/upgrade/platform.sh` 和 `/lib/upgrade/common.sh`。此阶段不写 Flash。
完整当前 OpenWrt firmware 尚未导出；三个启动区备份不是可独立恢复完整 OpenWrt 的备份，也不提供远程回滚。

## 一次性迁移工具已打包（实验性，未实机运行）

用户提供的目标机 `platform.sh`、`default_do_upgrade`、`get_image` 与已审阅流程一致。
新增脚本对 platform 文件和两个函数（去除空白后）做哈希 pin；不符合则停止，不会自动放宽。
迁移 payload 使用原已检验镜像 + FF 填充至原 OpenWrt firmware 分区大小，清除未来 Storage 的旧 overlay 数据。
不写 firmware 区以外的 Bootloader、Config、Factory。

打包任务 `48038716810` 成功。附件：
https://github.com/sdzbzyh/padavan/actions/runs/48038716810/artifacts/16157906679

- `yk-l1-one-time-migration-EXPERIMENTAL`，附件约 6.86 MB，解压 payload 为 33,226,752 字节。
- payload SHA256：`1e508d9f3267ec6b16ea51d4fc53d8d27d7d5c079cbbea1b1ee5da4a030c18e4`。
- manifest：`docs/yk-l1/migration-inspection.json`。
- 包含可执行迁移逻辑，但不是 LuCI/普通 sysupgrade 文件；使用方法见 `docs/yk-l1-migration.md`。
- `--backup` 只读 Flash 并写入 /tmp；默认/`--check` 不刷写。
- `--flash` 必须显式声明备份已离机及接受无远程回滚，然后复核设备/镜像条件并调用 OpenWrt RAM 升级。
- 17 项宿主机测试通过，shell 语法检查通过，Actions 对实际镜像再次校验并成功生成包。
  尚未在设备上执行，不能声称启动、DHCP、IPv6、恢复或刷写流程已实测。
