<!-- README del repositorio público. Versión EN: ../README.md -->

# GhostControl

**Un KVM por software y sin agente que opera tu propia máquina como lo haría una persona.**

Realiza tareas reales en tu segunda máquina: **lee la pantalla, reconoce en
qué estado se encuentra y entonces escribe y hace clic** — sobre un hardware
que la máquina de destino percibe como un teclado y un ratón físicos. En la
máquina de destino no se instala nada.

Y, a diferencia de cualquier otro KVM por software, **comprueba la pantalla
antes de cada acción y se niega a actuar en la ventana equivocada**: así una
tarea nunca termina en la pantalla de bloqueo ni en la aplicación que no es.

> **Para tus propias máquinas.** Dos máquinas tuyas, dos cables y tú. Consulta
> [SECURITY.md](../SECURITY.md) para conocer el alcance y el modelo de amenazas.

🌐 [English](../../README.md) · [Português](README.pt-BR.md) · **Español** · [中文](README.zh.md) · [Français](README.fr.md) · [Русский](README.ru.md)

MIT · basado en un puente USB-HID CH9329 + una capturadora HDMI

---

## Qué puedes automatizar

GhostControl te ahorra las horas que pasarías vigilando una segunda computadora.
Defines tareas pequeñas en JSON (o reutilizas los ejemplos) y él se encarga
del trabajo de escritorio —personal y laboral— que más se suele automatizar,
actuando únicamente cuando la pantalla es la que la tarea espera:

- **Responder chats y mensajes** — WhatsApp Web, Telegram, Slack, Teams:
  detecta un mensaje nuevo, escribe la respuesta y la envía.
- **Mantener una máquina activa, sin que se apague** — evita que se suspenda,
  se bloquee o quede inactiva durante tareas largas, sin tocar las opciones de
  energía.
- **Responder y ordenar el correo** — abre el cliente, lee lo que hay en
  pantalla, escribe la respuesta y archiva.
- **Editar hojas de cálculo** — abre Excel o Google Sheets, introduce filas,
  fuerza un recálculo y guarda.
- **Rellenar formularios y cargar datos** — escritura repetitiva en
  aplicaciones web o de escritorio que no tienen API.
- **Manejar apps que bloquean bots y macros** — como la entrada es USB-HID
  real, el software que rechaza los scripts aun así la acepta.
- **Ejecutar lotes de madrugada, sin supervisión** — pon una lista en cola; él
  comprueba cada pantalla antes de actuar, así nada se dispara en la ventana
  equivocada.
- **Manejar en remoto un segundo PC (o uno sin monitor)** — sin agente, sin
  controlador y sin software de acceso remoto en esa máquina.

En resumen: **automatización de escritorio sin agente (RPA) para una segunda
computadora**, con verificación de pantalla para que una tarea jamás escriba
donde no debe.

## Por qué este

Cualquier otro KVM por software reenvía tus pulsaciones a ciegas: no sabe qué
ventana tiene el foco, una pantalla que vuelve a bloquearse se traga lo que
escribes, y da por "enviado" aunque no haya ocurrido nada. GhostControl cierra el
ciclo igual que una persona frente al teclado:

1. **Lee la pantalla.** Captura la señal HDMI y clasifica lo que hay realmente
   en ella: escritorio, la aplicación correcta, una pantalla de bloqueo, un
   diálogo.
2. **Decide el estado.** Si la pantalla no es la que la tarea espera, descarta
   el lote entero en lugar de escribir donde no corresponde.
3. **Actúa sobre hardware real.** Escribe y hace clic a través del CH9329 y
   vuelve a leer la pantalla para confirmar que la acción surtió efecto.

Es justo lo que se saltan tanto los KVM de hardware como los de software:
reenvían la entrada y nunca tienen que fiarse de una captura.

## Qué es — y qué no es

**Es** una herramienta de automatización y control remoto a nivel de SO, para
una máquina cuyo sistema operativo ya está en marcha. Sin agente, sin
controlador, sin software de escritorio remoto en la máquina de destino:
parece una persona frente al teclado.

**No es** un KVM de hardware. **No hay control de encendido, ni acceso a
BIOS/UEFI, ni medios virtuales.** Si necesitas control antes del arranque, usa
un IP-KVM basado en Raspberry Pi (PiKVM, TinyPilot). En [HARDWARE.md](../HARDWARE.md)
están los límites, sin adornos.

## Características

- **Verificación fail-closed** — clasifica la pantalla antes de cada acción,
  rechaza el estado incorrecto y confirma cada acción volviendo a leerla.
- **Entrada HID real** — un puente CH9329 que la máquina de destino no
  distingue de un teclado y un ratón físicos. Sin agente.
- **Teclados internacionales** — distribuciones intercambiables (US, ABNT2 y
  más). Un carácter que la distribución activa no puede producir se rechaza;
  nunca se emite con el glifo equivocado.
- **Medido, no supuesto** — una [guía de hardware](../HARDWARE.md) con las
  particularidades que medimos, y un [diario de ingeniería](../LEARNINGS.md) de lo
  que falló y por qué.

## Cómo se conecta

```
[ DESTINO ] --HDMI out--> [ capturadora ]        --USB--> [ CONTROLADOR ]
[ DESTINO ] <--USB HID--- [ CH9329 + CH340 ]    <--USB-- [ CONTROLADOR ]
```

Dos máquinas, dos cables. El controlador escribe archivos de tarea en JSON; el
daemon los ejecuta en la máquina de destino y vuelve a leer la pantalla. La
lista de piezas (~US$15–25) está en [HARDWARE.md](../HARDWARE.md).

## Primeros pasos

```bash
git clone https://github.com/bittricks/ghostcontrol
cd ghostcontrol
pip install -r requirements.txt

# arranca el daemon (detecta el puerto serie solo; --layout define la
# distribución de teclado de la máquina de destino, abnt2 por defecto)
python src/agent_daemon.py --layout us
```

La instalación, el cableado y la calibración completos están en [`docs/`](..).

## Backends

GhostControl maneja el objetivo a través de dos costuras — entrada y pantalla —
y trae tres backends detrás de ellas. El predeterminado es **ghost**; los otros
cambian la invisibilidad por no necesitar hardware.

| Backend | Entrada | Pantalla | Hardware | En el objetivo |
|---|---|---|---|---|
| `ghost` (predeterminado) | chip HID CH9329 | placa de captura HDMI | obligatorio | nada instalado |
| `local` | SO (Win32 SendInput) | captura de pantalla del SO | ninguno | corre en la propia máquina |
| `remote` | agente por la red | agente por la red | ninguno | un pequeño proceso agente |

**Local** — maneja la máquina en la que lo ejecutas, sin hardware:

```bash
python src/agent_daemon.py --backend local --layout us
```

**Remoto** — un controlador maneja otra máquina que ejecuta el agente. En el
**objetivo** (la sesión debe estar desbloqueada):

```bash
set GHOSTCONTROL_REMOTE_TOKEN=change-me        # secreto compartido; usa setx para persistir
python src/remote_backend.py --host 0.0.0.0 --port 48329
```

En el **controlador**, apunta el daemon hacia él:

```bash
set GHOSTCONTROL_REMOTE_TOKEN=change-me
python src/agent_daemon.py --backend remote --remote-host 192.168.0.42 --layout us
```

El token viene solo del entorno, nunca de `config.json`.

**Cifrado (TLS).** El TCP plano no está cifrado — el token controla el acceso,
pero no oculta el tráfico. Usa `127.0.0.1` detrás de un túnel SSH/VPN, o activa
TLS. Genera un certificado autofirmado:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout agent.key -out agent.crt -subj "/CN=ghostcontrol-agent"
```

Sírvelo en el agente y activa TLS en el controlador:

```bash
# objetivo
python src/remote_backend.py --host 0.0.0.0 --cert agent.crt --key agent.key
# controlador: config.json -> "remote_tls": true, y luego envía la CA
# ("remote_cafile": "agent.crt") o, en LAN de confianza, "remote_insecure": true
```

**Descubrimiento.** Agrega `--discovery` para que el agente responda sondas en la
LAN y el controlador lo encuentre sin IP escrita a mano:

```bash
python src/remote_backend.py --discovery --name pc-oficina
```
```python
from remote_discovery import discover
print(discover(timeout=1.0))
# [{'name': 'pc-oficina', 'host': '192.168.0.42', 'port': 48329, 'tls': False}, ...]
```

**Autostart (Windows).** Registra el agente para que inicie al iniciar sesión
(por usuario, sin admin); se conservan flags como `--discovery`/`--cert`/`--key`:

```bash
python src/remote_backend.py --install-autostart --discovery
python src/remote_backend.py --uninstall-autostart
```

> Los backends `local` y `remote` **no son ghost**: el proceso es visible, puede
> ser bloqueado por antivirus/anticheat y no actúa antes del inicio de sesión ni
> en la pantalla bloqueada. Existen para usar GhostControl sin CH9329 y sin placa
> de captura.

## Estado

El núcleo de verificación está cubierto por una batería de pruebas (más de
400), incluida una prueba de frontera de arquitectura que mantiene el motor
libre de código específico de la aplicación.

## Seguridad

Esto controla una máquina tuya con una credencial tuya. **No abre ningún
puerto de red por defecto**: habla con el hardware, no con la red. Lee
[SECURITY.md](../SECURITY.md) antes de exponer nada, y también para reportar una
vulnerabilidad.

## Licencia

MIT — consulta [LICENSE](../../LICENSE).

## Apoyar

GhostControl existe por una razón: las personas deben **mandar en las máquinas,
no ser reemplazadas por ellas.** Lo construimos en abierto y lo mantenemos
libre: sin suscripciones, sin anuncios, sin ataduras. Si te devolvió algunas
horas, ayuda a mantenerlo vivo.

### La vía fácil — GitHub Sponsors (tarjeta o PayPal)

→ **https://github.com/sponsors/bittricks**

Mensual o único, cancela cuando quieras. Sin cripto: paga con tarjeta o PayPal
y GitHub se encarga del resto.

### On-chain

¿Prefieres cripto? **Envía cada activo solo por la red indicada: equivocar la
red significa perder los fondos.**

**Bitcoin**
```
bc1qp8auny76nc73x5kepej2dsyl54x06nvxgrwjy6
```

**Ethereum y EVM** — ETH, USDC, USDT en Ethereum, Base, Arbitrum, Optimism, Polygon, BNB Chain
```
0x935D040a03cb94B3cD1736b1f0813A6A0Ab0BE72
```

**Solana** — SOL y tokens SPL
```
24LvX1XQ7xF6SGeRwx3NmbPMAaaqHF2FJp7rEM9GMjpS
```

**Tron** — TRX y TRC-20 (p. ej. USDT-TRC20)
```
TRxSPc5tNmgHvr4t9bPtnG6U7iApKedX8n
```

**Monero** — XMR
```
86oP1vf2TucfxGQDkXyBJeJnf5yeC7uzperQsnFdmS3EYHP4zYt3DdeYyP12Qo69w6AEuGYfMTSeKZHDrC8fzECm2c8GRii
```

Cada aporte mantiene vivo este proyecto — mantenimiento, el hardware con el que
probamos y una documentación clara — y además ayuda a financiar nuevos proyectos
con el mismo espíritu: herramientas que ponen a las personas al mando, no a las
máquinas. **Qué no esperar:** funciones ni plazos garantizados; no se promete
ningún resultado.
