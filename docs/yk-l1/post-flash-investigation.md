# YK-L1 刷后失败：配置错误、关联故障与协议适配分层排查

## 输入及已知事实

用户现可访问 Web/SSH；提供 HDR2 格式 `Settings_YK-L1.CFG` 与首次启动 syslog。
本次仅离线解析备份，不执行其中内容，不把完整明文 NVRAM（含凭据）保存到仓库。

HDR2 解码依照 `trunk/user/nvram/nvram.c`：3 字节 LE 长度、1 字节偏移，>=0xfd 作为 NUL，其余字节为 `(255 + rand - byte) & 255`。

关键配置：

- `sw_mode=1`, `wan_route_x=IP_Routed`, `dhcp_enable_x=1`。
- `lan_ipaddr=192.168.6.2`, `lan_proto_x=0`, `lan_dhcpd_x=0`。
- `rt_mode_x=3`, `rt_channel=3`, `rt_HT_BW=0`, `rt_sta_auto=0`, `rt_sta_wisp=0`。
- STA 为 WPA2-PSK/AES，SSID、BSSID 已进入配置，未在此记录密码。
- `ip6_service` 为空，路由通告和 DHCPv6 服务的默认开关为 0。

日志明确显示：

- 内核、根文件系统成功启动，MT7620 2.7.2.0 驱动已加载，LAN/br0 与 apcli0 已启动。
- NVRAM 初次为空；这不是错误的旧配置覆盖导致模式变化的证据。
- 本机 dnsmasq 在 br0 提供 `192.168.6.1 -- 192.168.6.254`，有线 WAN 客户端在 eth2.2 启动。
  这与目标不符，且地址池包括上游网关和本机管理地址；不能继续把它当成无 DHCP 的纯桥。
- 连续约 3 分钟重复 `AP-Client probe`，本日志未显示成功关联/认证。
  `br0 port forwarding` 只表示 Linux 桥端口状态，不证明无线链路建立。

## 确定的配置缺陷及修复

此前专用默认值仅设置 `wan_route_x=IP_Bridged`，漏设 `sw_mode=3`。
`rc.c:nvram_convert_misc_values()` 以 sw_mode 为权威；1 分支会把 wan_nat_x 设为 1、wan_route_x 改回 IP_Routed。
所以出厂模板在首次启动即被还原成网关模式。

修正：仅 `USE_YKL1_BRIDGE` 专用构建使 sw_mode 默认 3、wan_nat_x 默认 0、dhcp_enable_x 默认 0。
原板型默认值不变。新增测试编译执行 rc.c 中实际的模式转换代码，而不只断言默认值字面量。
19 项主机测试通过。此修复尚未交叉编译成新固件，也没有自动迁移设备已有 NVRAM。
已有设备升级后不会自动套用新默认值；不能靠重复刷镜像解决存量 NVRAM。

可以在保留本地 LAN 管理的前提下，经用户确认，通过 Web 的“工作模式→AP/以太网转换”修正，
或显式设置 sw_mode=3、wan_nat_x=0、dhcp_enable_x=0、lan_dhcpd_x=0、固定管理 IP 后提交重启。
但这会改变 DHCP 和 PC 的续租行为；远程仅靠下游 DHCP 维持会话时，不应未经恢复安排自动执行。
本轮不发自动改网/重启脚本。不要把“先停 DHCP”当成修好了无线。

## 无线关联问题尚未定位

重复 probe 的来源是 `apcli_ctrl.c` 的发起加入/超时重试路径，不能直接归因为缺 relayd 或 odhcpd。
驱动的匹配条件、固定 BSSID 的定向 Probe Request、RSN 校验均可能影响关联；
上游信道变化、无线接收、管理帧兼容性等也未排除。密码错误并非唯一解释。

新增 `deliverables/yk-l1/yk-l1-diagnose.sh`：只读采集指定 NVRAM、桥/地址/路由、iwconfig、
现有缓存扫描表和脱敏后的生成 AP.dat 关键项，不主动触发扫描、不改配置、不重启。
需要实际状态后再决定做什么可回退的关联 A/B 测试，不能凭日志直接取消 BSSID 锁定并固化。

## Padavan 原生能力与移植研究

### 已有路径：ApCli + bridge + MAT

本仓库 `rtsoc/2.7.X.X/rt2860v2_ap/Makefile` 在 APCLI 开启时链接
`cmm_mat.o`、`cmm_mat_iparp.o`、`cmm_mat_pppoe.o`、`cmm_mat_ipv6.o`，
并非只有文件存在而不编译。`net_wifi.c` 在非 WISP 路径将 ApCli 加入 br0。
`cmm_mat_ipv6.c` 有 IPv6/MAC 学习、组播 MAC 映射、ND 选项改写和校验和重算。
这为 IPv4/IPv6 伪桥提供实现基础，不等同于任意上游下都经过验证的完整透明二层桥。

尤其源码中 DHCPv6 专用 TX handler 调用被注释；仅凭这一点不能认定 DHCPv6 必然失败，
也不能证明 DAD、临时地址、入站、前缀变化、扩展头、分片都正常，需逐项抓包。
普通三地址 STA 无法凭用户态 relay 变成保留全部源 MAC 的四地址透明桥。

### OpenWrt 路径：relayd + odhcpd

已查询上游代码：

- https://github.com/openwrt/relayd ：main.c 使用 ARP 和 IPv4 socket，CMake 链接 libubox。
  它不是单独解决本需求公网 IPv6 的组件。
- OpenWrt 21.02.7 的 odhcpd 固定版本为 `bc9d317f2921ae6b529f2c9f8de79b75992e206f`（2021-07-18）。
  对应 CMake 依赖 resolv/libubox/libuci/libnl-tiny，UBUS 可选；发行包还启用 libubus。
  代码：https://github.com/openwrt/odhcpd/tree/bc9d317f2921ae6b529f2c9f8de79b75992e206f

移植可行性不是“复制二进制”：
1. 使用目标 MIPS/uClibc 工具链构建一致 ABI 的依赖和守护进程；不能直接安装 OpenWrt musl ipk。
2. 适配 NVRAM/配置加载、接口热插拔/重连、无 netifd/ubus 的启动和地址生命周期管理。
3. 若采用 relay 路径，应拆分 STA 上游与有线下游，不再同时将两者以当前方式并入 br0；
   明确 IPv4 DHCP/ARP relay、上游 DHCP client 和管理 IP 的角色。
4. IPv6 必须一起适配 RA、DHCPv6、NDP relay、代理邻居/主机路由及前缀变动。
   与驱动 MAT 的处理不能盲目叠加，需要定义独立模式并验证报文路径，避免重复转换/回包错误。
5. 需审核 Linux 3.4 的 netlink/IPv6 选项兼容性，建立无上游改权条件下的双向测试。

顺序：先修正确定的工作模式缺陷，再定位上游关联，随后验证原生 IPv4/IPv6。
如原生 MAT 无法满足，再以独立的实验性 relay 后端移植上述组件，不能把尚未完成的移植叫做已支持。
本轮没有移植完成上述守护进程，也没有生成新的可刷产物。

## 后续 yk-l1-diagnose.txt 的结论

- 运行 37 分钟，apcli0 的 RX/TX 数据计数均为 0；这不计算所有管理帧，不能用它断言射频完全未发包。
  与持续 probe 共同说明尚无连接成功的证据。
- br0 已有 apcli0 和 eth2.1；目前不是简单漏加桥端口的问题。
- ra0 在 ApCli-only 模式下 DOWN 是预期路径，不能直接当作故障并强行开启下行 AP。
- sw_mode=1/路由模式仍存在；不能把伪桥/IPv6问题与上游关联问题混为一谈。
- 没有默认 IPv4 路由，在当前路由模式且有线 WAN 未获租约时可解释，不能据此证明缺少 IPv6 relay。

原诊断脚本还有一处兼容性缺陷：本仓库 BusyBox 配置 `CONFIG_ASH_CMDCMD` 未启用，
导致 `command -v` 失败且错误被重定向隐藏，所有可选工具步骤被跳过。
因此空白 wireless_status/cached_survey 不是工具缺失或扫描结果为空的证据。
`iwconfig` 本来就未在 wireless_tools romfs 规则里安装；`iwpriv` 则有安装规则。
`CONFIG_LOGREAD` 也关闭，Padavan 日志应优先从 /tmp/syslog.log 读取。

新增 diagnose-v2，使用显式可执行文件路径检测、不依赖 command 内建；使用 connStatus 及站点扫描表接口。
默认只读；只有显式 --scan 才触发一次 SiteSurvey=1 并等 5 秒，匹配 HTTPD 扫描的等待策略。
该扫描会短暂影响无线流量，但不改 NVRAM、LAN 地址、DHCP 或桥成员，不启动 AP。
新增回归测试覆盖无 command 内建的查找路径、默认不扫描及日志文件回退。
建议先取得实际上游信道/可见性/安全类型，再决定信道、BSSID 或驱动兼容性 A/B 测试。

## diagnose-v2 的明确发现：目标在信道 4，客户端固定为 3

新的主动扫描表：目标 BSSID `5c:87:d8:c3:1c:05`，信道 **4**，
WPA2PSK/AES，信号指标 91%，11b/g/n，扩展信道 ABOVE。
其十六进制 SSID 是 UTF-8 显示方式，不是中文名称损坏的证据。
相同报告中 NVRAM `rt_channel=3`，生成 AP.dat `Channel=3`，`rt_sta_auto=0`。
这是已确认的信道配置不匹配，足以解释当前固定信道下反复 probe；还不能保证改正后没有其他关联问题。

下一项应为单变量运行时测试：通过现有 /bin/iwpriv 对 apcli0 设置 Channel=4 并启用 ApCli，
等待后查询数据计数、连接状态、从 br0 ping 上游网关以及邻居表。
`Set_Channel_Proc` 会调用 APStop/APStartUp 重启无线状态机；不改以太网桥地址/成员，也不写 NVRAM。
不先关本机 DHCP，不改 PC，不切 sw_mode，不刷机。失败应保存输出并可临时切回 Channel=3。
不以 AP.dat/NVRAM 仍显示 3 判定运行时切换失败，因为这一步本来不写出厂文件或持久配置。

当前明确存在两个独立问题：工作模式漏设 sw_mode=3；固定信道已与上游不符。
对无法控制上游信道的场景，继续把 4 固化也只是临时办法；后续应验证 BSSID 约束下的扫描/跟随机制，
而不是承诺锁定某个信道可长期工作。先验证无线，再安排有线管理保护下的工作模式修正，随后 IPv4/IPv6 验收。

## 运行时切到信道 4 后已证实无线连接成功

用户执行 `iwpriv apcli0 set Channel=4`、`ApCliEnable=1` 并等待后：

- 内核明确报告 `APCLI LINK UP ... WPA2PSK ... AES`，目标 BSSID 匹配。
- 从 `br0` ping 上游 `192.168.6.1` 为 4/4 成功，0% 丢包，约 0.9–2.7 ms。
- apcli0 数据计数由 0 增加到 RX 752/TX 760。

因此这次关联失败已通过单变量测试定位为固定信道与上游不匹配；
原生 ApCli 至少可连接本上游并完成本机到网关的 IPv4 通信。
尾部旧 probe 日志不代表当前仍失败；其后 probe response/link-up 和实际收发是新的状态。
仍不能据此判定下游 DHCP、公网 IPv6/入站或完整透明桥已可用。

运行时改信道不修改 NVRAM，重启/无线重建仍可能回到 3。
短期可在确认目标仍在 4 时保存 `rt_channel=4`；这只持久化当前信道，不解决未来上游自动换信道。
下一步需先记录 PC 当前 IP、默认网关、DHCP server、IPv6，以保护远程管理入口，
再修正设备持久工作模式。不能一口气关 DHCP/重启并假定 PC 续租一定成功。

## 下游 Windows 的多网卡与 IPv6 状态

用户后续提供的物理 Intel 以太网接口（索引 7）显示：
IPv4 192.168.6.206/24、DHCP server/default gateway/DNS 192.168.6.1，
且有 2409:8a3c:1560:b100::/64 的全局 IPv6 地址和上游链路本地网关。
这是下游已具有预期地址/网关信息的证据，不应把“没有配置 IPv6”当成现状；
但仅凭地址和租约记录不能证明当前 DHCP 更新、外网数据双向通信和业务入站均已成功。

该 PC 同时在 Hyper-V 外部虚拟接口（索引 2）上接入 192.168.1.0/24 和另一公网 IPv6 前缀，
并有 ZeroTier。IPv4 两条默认路由中 192.168.1.1 的 metric 25 优于 192.168.6.1 的 35。
因此普通浏览网页/不约束出口的 ping 可能绕过 YK-L1；测试时不能禁用其他网卡或全局 release 所有租约，
尤其不能据此切断远程管理的现有路径。

Padavan `br0/disable_ipv6=1` 与本机 IPv6 地址/路由为空相符。
`net6.c:init_ipv6()` 依据 ip6_service disabled 关闭本机 IPv6。
这控制的是本机 IPv6 协议栈，不等于 Linux 二层桥禁止转发 EtherType 0x86dd，
不能仅凭该值就认定下游 IPv6 被禁用或贸然打开路由器 RA/DHCPv6/NAT。
先验证从物理接口 IPv6 源地址到上游及公网的通信，再决定是否需要为管理面启用 IPv6。

下一步可在备份及确认管理路径后修正存量 NVRAM 的 sw_mode=3、wan_nat_x=0、
dhcp_enable_x=0、lan_dhcpd_x=0，并保持 lan_proto_x=0/192.168.6.2 和当前可用信道 4。
配置提交后需要受控重启/重建网络方可使当前守护进程采用新模式，不能只改 NVRAM 就声称已停 DHCP。
不要动 PC 的其他网卡、Hyper-V、ZeroTier，不恢复出厂设置。

## 重启后验收与自动跟随审计

用户已确认重启后 uptime 9 分钟：sw_mode=3、IP_Bridged、wan_nat_x=0、
dhcp_enable_x=0、管理 IP 192.168.6.2、rt_channel=4；br0 到网关 4/4 成功；
ra0/ra1 均 DOWN 且无数据计数。Windows 指定上游前缀 IPv6 源地址到公网
2606:4700:4700::1111 为 4/4 成功；IPv4 从上游续租后到期时间延长。
这确认基本桥接业务链路；未证明任意协议透明、外部主动业务入站、AP 无信标的空口抓包或信道变更自愈。

继续审计发现不可直接把 rt_sta_auto 改 1：

- rc/net_wifi.c 已有 ApCliAutoConnect 入口与启动触发，驱动已有全信道扫描和换信道；
- ap/ap_apcli.c:ApCliAutoConnectExec 候选仅按 SSID/加密筛选，按信号排序，
  然后 ApCliSetBssid 会覆盖 CfgApCliBssid，未保留用户锁定的 BSSID；
- 原筛选仅比较 CfgSsidLen 字节且要求扫描 SSID 非空，会将同前缀长名称纳入候选。
  已修正为非空且长度完全相同，并新增 host 编译实际表达式的回归测试（22 项总测试通过）。

下一阶段驱动设计必须把“用户配置的锁定 BSSID”与“当前选中 BSSID”分开，
覆盖 profile 载入、运行时设置及清除、重试和候选切换路径，保持空 BSSID 的原有漫游语义。
在此之前不启用自动连接、不将 rt_sta_auto=1 固化到私有默认值，不部署这个仅修正 SSID 的中间版本。
需要针对同 SSID 不同 BSSID、目标缺席/重现、跨信道重连做回归，再构建固件。

## 自动连接 BSSID 隔离实现（尚未交叉编译/部署）

已为 2.7 驱动 APCLI_AUTO_CONNECT_SUPPORT 增加独立 AutoConnectBssid 用户约束字段：
初始化清零，profile 的 ApCliBssid 载入时复制；运行时 ApCliBssid 修改时同时更新约束和当前值，
空串或全零明确清除约束。SSID 修改保持原来的清除 BSSID 语义，同时清除新约束。
SSID/BSSID 修改均清空旧候选表，避免重试旧约束下筛选的热点。
候选筛选先检查非零用户约束，再检查精确 SSID 和现有加密匹配；
自动选网的 ApCliSetBssid 继续仅更新当前 CfgApCliBssid，不会修改约束。
未配置锁时仍按原有 RSSI 候选选择，不会因首次选网就永久锁住某个热点。

同时修正运行时 BSSID setter：先完整验证长度/十六进制/冒号和单播属性，
再断开接口并应用，避免无效输入使接口停用或留下部分 BSSID；输入字符串不再被 rstrtok 修改。

Host 测试共 24 项通过，包括实际 SSID 与 BSSID 过滤表达式的编译执行、
锁匹配/不匹配、无锁及生命周期源码接线断言。
这些不是无线硬件测试，不证明真实掉线重连和换信道已通过；
本地无已安装的 MIPS 交叉工具链，尚未完成新驱动/完整固件构建。
当前保持 rt_sta_auto 默认 0，不让升级后未经硬件验证就自动改变远程设备行为。
下一步需交叉编译，并在明确回滚方案下测试 rt_sta_auto=1 的启动和失联恢复；
同 BSSID 从信道 4 迁移到其他信道的实际恢复仍须可控 AP/实验硬件验证。

## revision 2 首启现场：关联成功但用户报告网关不可达

用户已刷入 3.4.3.9L-102_e629f32。启动迁移结果 sw_mode=3、NAT0、DHCP0、
rt_sta_auto=1、ykl1_bridge_rev=2 均正确。ra0/ra1 DOWN 符合客户端模式。
用户贴出的 br0 到 192.168.6.1 ping 为 0/4，执行时刻未给出，不能判定是在关联前还是关联后。
系统日志 04:27:52 创建桥接/启用 apcli0，04:27:55 开始 probe，
04:28:29 明确报告目标 BSSID 的 probe response 及 APCLI LINK UP / WPA2PSK AES。
04:32:57 下游 PC 仍能经有线 SSH 登录管理地址。日志没有后续掉线记录，
但不能据此证明此时仍关联或数据转发正常。NTP 失败也不等于 STA 失败：
固定管理地址的本机路由/DNS和下游桥接转发是独立验收项。

下一步先在当前状态重测并收集 connStatus、apcli0 前后计数、brctl show/showmacs、
route、ARP 和过滤规则。不主动扫描，不先切换固定信道，不重启，不重新刷机。
若证实关联后仍不通，进一步用受限 ARP/ICMP 抓包定位无线/MAT/桥接路径，
而不是把旧 probe 行解释为始终未关联，或将 Link Up 当成业务验收成功。

### 关联后的定点测试仍失败

04:37（启动约 9 分钟）用户重新测试：本机 br0 到网关 0/4；下游 Windows
指定 192.168.6.206 源地址也不能到网关（Destination host unreachable/timeout）。
Windows 的“收到 3”是本机 ICMP 错误，不是网关回应。
本机已有默认路由经 br0/192.168.6.1；ARP 表有网关 MAC 5c:87:d8:c3:1c:04，
FDB 网关在无线端口、PC 在有线端口。apcli0 RX 447→452、TX10763→10928，
说明并非完全没有收发，但不能证明 ping 报文/回应实际到达。
因此不是单纯管理面缺少默认路由，也不是仅在关联之前测试。

下一步：保存当前缓存 survey（不触发新扫描），仅运行时禁用自动连接，
ApCliEnable0→Channel4→ApCliEnable1，在相同新固件/桥接配置下重测本机和PC。
这是隔离自动连接路径的 A/B 实验，不是已确认的修复；不写 NVRAM、不改管理入口/IPv6/DHCP。
若仍失败，抓 ARP/ICMP 双接口以定位 MAT/无线收发，不急于重建固件。

### 固定连接对比恢复成功（新镜像无需回退）

用户缓存扫描中没有首选 BSSID 5c:87:d8:c3:1c:05 或所配置的同名 SSID。
不能据缓存断言 AP 实际不存在/已换信道，后续在信道 4 成功连接同 BSSID。
运行时禁用 AutoConnect、关闭客户端、设置 Channel4、重新启用后，15 秒首次 ping 仍失败，
随后出现新的目标 probe response / LINK UP；本机和 PC 到网关均 4/4 成功。
apcli0 RX596→1689，数据收发恢复。

这是同一新固件上重新初始化固定连接恢复业务的证据，显著收窄到自动扫描/初始化状态路径；
但同时执行了关闭 AutoConnect 和无线重建，且恢复有延迟，不能把单一代码分支宣布为已证实根因。
不支持“新驱动完全无法转发”或“必须回退旧固件”的结论。
当前可用运行态建议临时保存 rt_sta_auto=0、rt_channel=4 并 commit（已有 revision2 标志随之保存），
不重启验证以免无谓中断；这明确暂停自动跟随/同名回退，不是功能完成。
保留桥接/NAT0/DHCP0/IPv6/USB/AP关闭，后续修复必须对比扫描状态恢复和无匹配候选路径，
并用真实首启、收发而非 LINK UP 作为验收。
