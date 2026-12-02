<!-- 公共仓库 README。英文版：../README.md -->

# GhostControl

**一个无需代理的软件 KVM，像真人一样操作你自己的电脑。**

它在你的第二台电脑上完成真实的操作：**读取屏幕、判断当前所处的状态，然后打字和点击**——
在目标机看来，这就是一套真实的物理键盘和鼠标。目标机上不安装任何东西。

而且，和其他任何软件 KVM 都不同，它**在每次操作前都会核对屏幕，拒绝在错误的窗口里动手**：
因此任务绝不会落到锁屏上，也不会跑进不相干的应用。

> **用于你自己的电脑。** 你的两台电脑、两根线，再加上你本人。适用范围与威胁模型见
> [SECURITY.md](../SECURITY.md)。

🌐 [English](../../README.md) · [Português](README.pt-BR.md) · [Español](README.es.md) · **中文** · [Français](README.fr.md) · [Русский](README.ru.md)

MIT · 基于 CH9329 USB-HID 桥接器 + 一块 HDMI 采集卡

---

## 它能帮你自动化什么

GhostControl 帮你省下盯着第二台电脑的时间。你用 JSON 写好小任务（或直接套用示例），它就会
替你完成日常和工作中最常见的那类桌面操作——而且只在屏幕确实是任务所预期的那一个时才动手：

- **回复聊天和消息**——WhatsApp Web、Telegram、Slack、Teams：发现新消息、打出回复、发送。
- **让电脑保持活动，不自动关机**——在长任务期间阻止它休眠、锁屏或进入空闲，无需改动电源设置。
- **回复和整理邮件**——打开客户端、读取屏幕内容、打出回复、归档。
- **编辑电子表格**——打开 Excel 或 Google Sheets、录入数据、触发重新计算、保存。
- **填写表单、录入数据**——面向没有 API 的网页或桌面应用做重复性输入。
- **操作那些屏蔽机器人和宏的应用**——由于输入是真实的 USB-HID，连拒绝脚本的软件也照样接受。
- **深夜无人值守地批量运行**——把任务排成队列；它会先核对每一个屏幕，所以绝不会在错误的
  窗口里触发。
- **远程操作第二台（或无显示器的）电脑**——那台机器上不装代理、驱动或远程桌面软件。

一句话：**面向第二台电脑的、无需代理的桌面自动化（RPA）**，靠屏幕核对确保任务永远不会
打字到不该打的地方。

## 为什么选它

其他软件 KVM 都在盲目地转发你的按键：它不知道哪个窗口在焦点上，屏幕一旦重新锁定就会把
你的输入吞掉，而且哪怕什么都没发生，它也照样报告"已发送"。GhostControl 则像坐在键盘前的人一样
把整个过程闭环：

1. **读取屏幕。** 采集 HDMI 画面，判别屏幕上真正显示的是什么——桌面、正确的应用、锁屏、
   对话框。
2. **判断状态。** 如果屏幕不是任务所预期的，它会整批放弃，而不是打字到错误的地方。
3. **在真实硬件上动作。** 通过 CH9329 打字和点击，再回读屏幕，确认操作确实生效了。

这正是硬件 KVM 和软件 KVM 两边都跳过的一步——它们只管转发输入，从不需要去相信一张截图。

## 它是什么——又不是什么

**它是**一个系统级的自动化与远程控制工具，面向操作系统已经运行起来的电脑。无代理、无驱动、
目标机上也没有远程桌面软件——它看起来就是一个坐在键盘前的人。

**它不是**硬件 KVM。**没有电源控制、没有 BIOS/UEFI 访问、没有虚拟介质。** 如果你需要
开机前的控制，请改用基于树莓派的 IP-KVM（PiKVM、TinyPilot）。老实交代的边界见
[HARDWARE.md](../HARDWARE.md)。

## 特性

- **故障即停（fail-closed）的核对**——每次操作前先给屏幕分类，拒绝错误状态，并靠回读确认
  每一步操作。
- **真实 HID 输入**——一个 CH9329 桥接器，目标机无法把它和物理键鼠区分开。无代理。
- **国际键盘**——可插拔布局（US、ABNT2 等）。当前布局打不出来的字符会被拒绝，而不会以
  错误的字形输出。
- **实测，而非拍脑袋**——一份[硬件指南](../HARDWARE.md)，记录了我们实测到的各种坑，外加
  一本[工程日志](../LEARNINGS.md)，写清楚什么出了问题、为什么。

## 怎么连接

```
[ 目标机 ] --HDMI out--> [ 采集棒 ]            --USB--> [ 控制机 ]
[ 目标机 ] <--USB HID--- [ CH9329 + CH340 ]  <--USB-- [ 控制机 ]
```

两台电脑、两根线。控制机写出 JSON 任务文件；守护进程在目标机上执行它们，并回读屏幕。
配件清单（约 US$15–25）见 [HARDWARE.md](../HARDWARE.md)。

## 快速上手

```bash
git clone https://github.com/bittricks/ghostcontrol
cd ghostcontrol
pip install -r requirements.txt

# 启动守护进程（自动识别串口；--layout 指定目标机键盘布局，默认 abnt2）
python src/agent_daemon.py --layout us
```

完整的安装、接线与校准见 [`docs/`](..)。

## Backends（后端）

GhostControl 通过两道接缝——输入与屏幕——驱动目标，并在其后提供三种后端。默认是
**ghost**；其他两种以可见性换取无需硬件。

| 后端 | 输入 | 屏幕 | 硬件 | 在目标上 |
|---|---|---|---|---|
| `ghost`（默认） | CH9329 HID 芯片 | HDMI 采集卡 | 需要 | 不安装任何东西 |
| `local` | 操作系统（Win32 SendInput） | 操作系统截屏 | 无 | 在本机上运行 |
| `remote` | 通过网络的代理 | 通过网络的代理 | 无 | 一个小的代理进程 |

**Local** —— 驱动你运行它的这台机器，无需硬件：

```bash
python src/agent_daemon.py --backend local --layout us
```

**Remote（远程）** —— 控制端驱动另一台运行代理的机器。在**目标机**上（会话必须已解锁）：

```bash
set GHOSTCONTROL_REMOTE_TOKEN=change-me        # 共享密钥；用 setx 持久化
python src/remote_backend.py --host 0.0.0.0 --port 48329
```

在**控制端**，让守护进程指向它：

```bash
set GHOSTCONTROL_REMOTE_TOKEN=change-me
python src/agent_daemon.py --backend remote --remote-host 192.168.0.42 --layout us
```

令牌只来自环境变量，绝不来自 `config.json`。

**加密（TLS）。** 纯 TCP 不加密——令牌控制访问，但不隐藏流量。请在 SSH 隧道/VPN 后绑定
`127.0.0.1`，或启用 TLS。生成自签名证书：

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout agent.key -out agent.crt -subj "/CN=ghostcontrol-agent"
```

在代理上提供它，并在控制端启用 TLS：

```bash
# 目标机
python src/remote_backend.py --host 0.0.0.0 --cert agent.crt --key agent.key
# 控制端：config.json -> "remote_tls": true，然后提供 CA
# ("remote_cafile": "agent.crt")，或在可信局域网用 "remote_insecure": true
```

**发现。** 加上 `--discovery`，代理便会回应局域网探测，控制端无需手动输入 IP 即可找到它：

```bash
python src/remote_backend.py --discovery --name office-pc
```
```python
from remote_discovery import discover
print(discover(timeout=1.0))
# [{'name': 'office-pc', 'host': '192.168.0.42', 'port': 48329, 'tls': False}, ...]
```

**开机自启（Windows）。** 将代理注册为登录时启动（按用户，无需管理员）；`--discovery`/`--cert`/`--key`
等参数会被保留：

```bash
python src/remote_backend.py --install-autostart --discovery
python src/remote_backend.py --uninstall-autostart
```

> `local` 与 `remote` 后端**不是 ghost**：进程可见，可能被杀毒/反作弊拦截，且无法在登录前
> 或锁屏时操作。它们的存在是为了让你在没有 CH9329、没有采集卡的情况下也能使用 GhostControl。

## 状态

验证核心由一套测试（400+）覆盖，其中包括一个架构边界测试，确保引擎里不混入特定于
应用的代码。

## 安全

它用你的凭据，控制你自己的一台电脑。**默认不开放任何网络端口**——它只跟硬件打交道，
不跟网络。在对外暴露任何东西之前，以及想报告漏洞时，请先读 [SECURITY.md](../SECURITY.md)。

## 许可证

MIT——见 [LICENSE](../../LICENSE)。

## 支持

GhostControl 的存在只为一件事：让人**驾驭机器，而不是被机器取代**。我们以开源方式开发，
并始终保持免费——没有订阅、没有广告、没有锁定。如果它为你省下了时间，请帮忙让它继续活下去。

### 最简单的方式 —— GitHub Sponsors（信用卡或 PayPal）

→ **https://github.com/sponsors/bittricks**

每月或一次性，随时取消。无需加密货币——用信用卡或 PayPal 付款，其余交给 GitHub。

### 链上（On-chain）

更想用加密货币？**每种资产只在所列网络上发送——发错网络，钱就没了。**

**Bitcoin（比特币）**
```
bc1qp8auny76nc73x5kepej2dsyl54x06nvxgrwjy6
```

**Ethereum 与 EVM** — ETH、USDC、USDT（Ethereum、Base、Arbitrum、Optimism、Polygon、BNB Chain）
```
0x935D040a03cb94B3cD1736b1f0813A6A0Ab0BE72
```

**Solana** — SOL 及 SPL 代币
```
24LvX1XQ7xF6SGeRwx3NmbPMAaaqHF2FJp7rEM9GMjpS
```

**Tron（波场）** — TRX 与 TRC-20（如 USDT-TRC20）
```
TRxSPc5tNmgHvr4t9bPtnG6U7iApKedX8n
```

**Monero（门罗币）** — XMR
```
86oP1vf2TucfxGQDkXyBJeJnf5yeC7uzperQsnFdmS3EYHP4zYt3DdeYyP12Qo69w6AEuGYfMTSeKZHDrC8fzECm2c8GRii
```

每一笔捐赠都让这个项目继续活下去——维护、我们用来测试的硬件，以及清晰的文档——同时也
帮助我们以同样的精神资助新项目：让人驾驭机器、而非被机器驾驭的工具。**不要指望：** 有保证的功能或时间表；不承诺任何结果。
