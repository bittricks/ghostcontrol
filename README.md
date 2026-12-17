<!-- Public-repo README. PT version: README.pt-BR.md -->

<p align="center"><img src="docs/brand/banner.png" alt="GhostControl: the machine works, the human decides" width="100%"></p>

# GhostControl

**An agentless software KVM that operates your own machine like a human.**
*The machine works. The human decides.*

It performs real tasks on your second machine: it **reads the screen,
understands what state it's in, then types and clicks** — on hardware the
target sees as a real physical keyboard and mouse. Nothing is installed on
the target.

And unlike every other software KVM, it **verifies the screen before every
action and refuses to act in the wrong window** — so a task never lands in
the lock screen or the wrong app.

> **For your own machines.** Two machines of yours, two cables, and you.
> See [SECURITY.md](docs/SECURITY.md) for the scope and threat model.

🌐 **English** · [Português](docs/i18n/README.pt-BR.md) · [Español](docs/i18n/README.es.md) · [中文](docs/i18n/README.zh.md) · [Français](docs/i18n/README.fr.md) · [Русский](docs/i18n/README.ru.md)

MIT · built on a CH9329 USB-HID bridge + an HDMI capture card

<p align="center">
  <img src="docs/brand/demo.gif" alt="GhostControl demo: unlocks Windows and builds a DCF in Excel, typed by the device (3x speed)" width="270"><br>
  <sub><i><a href="https://youtube.com/shorts/GbreYu3WqBw">Full 90s uncut demo on YouTube</a></i></sub>
</p>

---

## What you can automate

GhostControl saves you the hours you'd spend babysitting a second computer. You
write small JSON tasks (or reuse the examples), and it carries out the
everyday and at-work desktop work people automate most — always acting only
when the screen is the one the task expects:

- **Reply to chats and messages** — WhatsApp Web, Telegram, Slack, Teams:
  spot a new message, type the answer, hit send.
- **Babysit long, unattended jobs** — watch a long install, render or batch
  run and click through the prompts when they appear.
- **Answer and triage email** — open the client, read what's on screen, type
  the reply, file the message.
- **Edit spreadsheets** — open Excel or Google Sheets, enter rows, trigger a
  recalculation, save.
- **Fill forms and do data entry** — repetitive typing into web or desktop
  apps that have no API.
- **Drive apps that reject bots and macros** — because the input is real
  USB-HID, software that blocks scripts still accepts it.
- **Run unattended batches overnight** — queue a list of tasks; it verifies
  every screen first, so nothing fires in the wrong window.
- **Operate a second or headless PC remotely** — no agent, driver or
  remote-desktop software installed on that machine.

In short: **agentless desktop automation (RPA) for a second computer**, with
screen verification so a task never types into the wrong place.

## Why this one

Every other software KVM forwards your keystrokes blindly — it has no idea
which window has focus, a re-locked screen eats your input, and it reports
"sent OK" even when nothing happened. GhostControl closes the loop the way a
person at the keyboard does:

1. **Reads the screen.** Captures the HDMI feed and classifies what's really
   on screen — desktop, the right app, a lock screen, a dialog.
2. **Decides the state.** If the screen isn't what the task expects, it
   refuses the whole batch instead of typing into the wrong place.
3. **Acts on real hardware.** Types and clicks through the CH9329, then reads
   the screen back to confirm the action actually landed.

This is the one thing the hardware-KVM and software-KVM crowds both skip,
because they forward input and never have to trust a screenshot.

## What it is — and isn't

**It is** an OS-level automation and remote-control tool for a machine whose
OS is running. No agent, no driver, no remote-desktop software on the target
— it looks like a human at the keyboard.

**It is not** a hardware KVM. There is **no power control, no BIOS/UEFI
access, no virtual media.** If you need pre-boot control, use a Pi-based
IP-KVM (PiKVM, TinyPilot). See [HARDWARE.md](docs/HARDWARE.md) for the honest
limits.

## Features

- **Fail-closed verification** — classifies the screen before each action,
  refuses the wrong state, and confirms every action by reading back.
- **Real HID input** — a CH9329 bridge the target can't distinguish from a
  physical keyboard and mouse. Agentless.
- **International keyboards** — pluggable layouts (US, ABNT2, more). A
  character the active layout can't produce is refused, never emitted as the
  wrong glyph.
- **Measured, not guessed** — a [hardware guide](docs/HARDWARE.md) with the quirks
  we measured, and an [engineering log](docs/LEARNINGS.md) of what broke and why.

## How it connects

```
[ TARGET ] --HDMI out--> [ capture dongle ] --USB--> [ CONTROLLER ]
[ TARGET ] <--USB HID--- [ CH9329 + CH340 ] <--USB-- [ CONTROLLER ]
```

Two machines, two cables. The controller writes JSON task files; the daemon
executes them on the target and reads the screen back. See
[HARDWARE.md](docs/HARDWARE.md) for the parts list (~US$15–25).

## Getting started

```bash
git clone https://github.com/bittricks/ghostcontrol
cd ghostcontrol
pip install -r requirements.txt

# start the daemon (auto-detects the serial port; --layout sets the
# target's keyboard layout, default abnt2)
python src/agent_daemon.py --layout us
```

Full setup, wiring and calibration are in [`docs/`](docs/).

## Backends

GhostControl drives the target through two seams — input and screen — and ships
three backends behind them. The default is **ghost**; the others trade
invisibility for needing no hardware.

| Backend | Input | Screen | Hardware | On the target |
|---|---|---|---|---|
| `ghost` (default) | CH9329 HID chip | HDMI capture card | required | nothing installed |
| `local` | OS (Win32 SendInput) | OS screen grab | none | runs on the machine itself |
| `remote` | agent over the network | agent over the network | none | a small agent process |

**Local** — drive the machine you run on, no hardware:

```bash
python src/agent_daemon.py --backend local --layout us
```

**Remote** — a controller drives another machine that runs the agent. On the
**target** (the session must be unlocked):

```bash
set GHOSTCONTROL_REMOTE_TOKEN=change-me        # shared secret; setx to persist
python src/remote_backend.py --host 0.0.0.0 --port 48329
```

On the **controller**, point the daemon at it:

```bash
set GHOSTCONTROL_REMOTE_TOKEN=change-me
python src/agent_daemon.py --backend remote --remote-host 192.168.0.42 --layout us
```

The token comes only from the environment, never from `config.json`.

**Encryption (TLS).** Plain TCP is not encrypted — the token gates access but
does not hide traffic. Either bind to `127.0.0.1` behind an SSH tunnel/VPN, or
enable TLS. Make a self-signed certificate:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout agent.key -out agent.crt -subj "/CN=ghostcontrol-agent"
```

Serve it on the agent, enable TLS on the controller:

```bash
# target
python src/remote_backend.py --host 0.0.0.0 --cert agent.crt --key agent.key
# controller: config.json -> "remote_tls": true, then either ship the CA
# ("remote_cafile": "agent.crt") or, on a trusted LAN, "remote_insecure": true
```

**Discovery.** Add `--discovery` so the agent answers LAN probes and the
controller can find it without a typed-in IP:

```bash
python src/remote_backend.py --discovery --name office-pc
```
```python
from remote_discovery import discover
print(discover(timeout=1.0))
# [{'name': 'office-pc', 'host': '192.168.0.42', 'port': 48329, 'tls': False}, ...]
```

**Autostart (Windows).** Register the agent to start on login (per-user, no
admin); flags like `--discovery`/`--cert`/`--key` are preserved:

```bash
python src/remote_backend.py --install-autostart --discovery
python src/remote_backend.py --uninstall-autostart
```

> The `local` and `remote` backends are **not ghost**: the process is visible,
> can be blocked by antivirus/anticheat, and cannot act before login or on the
> lock screen. They exist so GhostControl works with no CH9329 and no capture card.

## Status

The verification core is covered by a test suite (400+ tests), including an
architecture-boundary test that keeps the engine free of app-specific code.

## Security

This controls a machine of yours with a credential of yours. It opens **no
network port by default** — it talks to the hardware, not the network. Read
[SECURITY.md](docs/SECURITY.md) before exposing anything, and to report a
vulnerability.

## License

MIT — see [LICENSE](LICENSE).

## Support

GhostControl exists for one reason: people should **command machines, not be
replaced by them.** We build it in the open and keep it free — no
subscriptions, no ads, no lock-in. If it gave you back some hours, help keep
it alive.

### The easy way — GitHub Sponsors (card or PayPal)

→ **https://github.com/sponsors/bittricks**

Monthly or one-time, cancel anytime. No crypto needed — pay with a card or
PayPal and GitHub handles the rest.

### On-chain

Prefer crypto? **Send each asset only on the network listed — a wrong network
means the funds are lost.**

**Bitcoin**
```
bc1qp8auny76nc73x5kepej2dsyl54x06nvxgrwjy6
```

**Ethereum & EVM** — ETH, USDC, USDT on Ethereum, Base, Arbitrum, Optimism, Polygon, BNB Chain
```
0x935D040a03cb94B3cD1736b1f0813A6A0Ab0BE72
```

**Solana** — SOL and SPL tokens
```
24LvX1XQ7xF6SGeRwx3NmbPMAaaqHF2FJp7rEM9GMjpS
```

**Tron** — TRX and TRC-20 (e.g. USDT-TRC20)
```
TRxSPc5tNmgHvr4t9bPtnG6U7iApKedX8n
```

**Monero** — XMR
```
86oP1vf2TucfxGQDkXyBJeJnf5yeC7uzperQsnFdmS3EYHP4zYt3DdeYyP12Qo69w6AEuGYfMTSeKZHDrC8fzECm2c8GRii
```

Every contribution keeps this project alive — maintenance, the hardware we test
against, and clear docs — and also helps fund new projects in the same spirit:
tools that put people in command, not machines. **What not to expect:**
guaranteed features or timelines; no outcome is promised.
