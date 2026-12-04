# Diagramas da implementação

SVGs em inglês, vetoriais e offline. Fontes Mermaid editáveis abaixo; os SVGs e as fontes são gerados da mesma definição em `gerar_anexos.py`. Alterar a definição no gerador para manter as duas formas consistentes.

**Atenção:** esquema elétrico funcional, não circuito de potência validado. A sequência IR não é uma escala de tempo medida.

## System overview

![System overview](figuras/01-sistema.svg)

Functional data paths; labels do not imply synchronous timing or a hard real-time guarantee.

```mermaid
flowchart LR
    browser["Operator browser<br/>3D viewer / dashboard / saved Path<br/>Explicit RUN and manual STOP<br/>No physical PID in the browser"]
    host["Raspberry Pi host<br/>Python API + physical PID<br/>HTTP / WebSocket :8000<br/>Local assets; SQLite writer thread"]
    planner["ROS 2 / MoveIt<br/>ARM64 headless container<br/>Local HTTP bridge :8081<br/>Planning is not physical actuation"]
    sim["MuJoCo model<br/>Optional simulation via to_thread<br/>Control awaits the simulation step<br/>Not a separate physical controller"]
    esp["ESP32 firmware<br/>USB-UART 115200 baud<br/>ADC / PWM / IR interlock<br/>Local command watchdog: 250 ms"]
    plant["Physical robot<br/>3 modified joint servos + drivers<br/>Potentiometer feedback; gripper<br/>Digital IR presence sensor"]
    browser -->|"HTTP / WS"| host
    host -->|"plan / scene"| planner
    host -->|"CMD2 / FB2 / IR1"| esp
    esp -->|"drive / feedback"| plant
    host -->|"optional model step"| sim
```

## A - sequential host path

![A - sequential host path](figuras/02-sequencial.svg)

Only acquisition -> parser -> control -> transmission is sequential; the entire app is not single-threaded.

```mermaid
flowchart LR
    release["1. Scheduled release<br/>Parent asyncio control task<br/>Nominal T = 10 ms, D = 10 ms<br/>Normal Linux scheduling"]
    rx["2. Acquire and parse<br/>Physical USB owner: host cycle<br/>At most 2048 bytes / 64 lines<br/>Validate ADC, ACK and freshness"]
    pid["3. Control decision<br/>Interlock / reference / three PIDs<br/>Motor controllers run in sequence<br/>Same control logic as architecture B"]
    other["Outside sequential scope<br/>HTTP / WS coroutines still coexist<br/>SQLite disk writer is a thread<br/>ROS, browser and ESP are separate"]
    log["5. Record and wait<br/>Timing ring / enqueue database data<br/>JSON serialization remains in caller<br/>Disk writes run in parent writer thread"]
    tx["4. Transmit bounded intent<br/>Latest command / STOP generation<br/>Serial write timeout: 150 ms<br/>Timeout can exceed nominal deadline"]
    release -->|"cycle"| rx
    rx -->|"fresh state"| pid
    pid -->|"PWM / STOP"| tx
    tx -->|"record"| log
```

## B - serial transport in a spawned process

![B - serial transport in a spawned process](figuras/03-concorrente.svg)

Transport isolation is implemented; process-per-function control/API/database separation is not implemented.

```mermaid
flowchart LR
    control["Parent: control + API<br/>asyncio PID / HTTP / WebSocket<br/>Parser and ACK policy stay here<br/>SQLite writer also stays in parent"]
    bridge["Parent: bridge threads<br/>Reader / writer / reconnect<br/>ProcessPort adapter; no USB handle<br/>STOP generations invalidate old work"]
    ipc["Bounded IPC<br/>RX: 16 x &lt;=256-byte chunks<br/>TX: 1; replies: 2; startup: 1<br/>Command lifetime: 250 ms"]
    locks["Synchronization limits<br/>Shared-value mutex wait &lt;=50 ms<br/>Lock-free shutdown byte<br/>Normal thread locks have no global bound"]
    esp["ESP32<br/>Same firmware and local protection<br/>CMD2 / FB2 / IR1 over USB-UART<br/>No per-motor process or task"]
    child["Child: physical serial owner<br/>spawn process opens USB<br/>Read/write and generation checks<br/>Idle poll sleep 1 ms, not a deadline"]
    control -->|"state / intents"| bridge
    bridge -->|"queue / values"| ipc
    ipc -->|"bounded requests"| child
    child -->|"USB serial"| esp
```

## Physical closed-loop control

![Physical closed-loop control](figuras/04-controle.svg)

Feedback returns to the host reference/control state. Zero PWM is electrical inhibition, not mechanical retention.

```mermaid
flowchart LR
    ref["Reference generator<br/>MoveIt trajectory / approved target<br/>Physical mapping around 135 degrees<br/>Direct drive; directions [1,-1,1]"]
    pid["Host: three PID controllers<br/>Nominal cycle 10 ms<br/>Stop within 1 degree<br/>Restart &gt;2 degrees for 15 cycles"]
    esp["ESP32 + external drivers<br/>Signed PWM [-255,255], min 60<br/>Motor PWM: 1 kHz / 8 bits<br/>IR and watchdog can inhibit drive"]
    adc["Feedback conversion<br/>theta = 270*(4095-ADC)/4095<br/>q = direction*radians(theta-135)<br/>3-sample moving average / freshness"]
    pot["Potentiometers / ESP ADC<br/>GPIO32 / GPIO35 / GPIO34<br/>12-bit configured acquisition<br/>No external angular calibration proved"]
    plant["Joint motors and mechanics<br/>Three modified servos<br/>Gravity can lower arm at zero PWM<br/>No automatic holding torque added"]
    ref -->|"setpoint"| pid
    pid -->|"CMD2"| esp
    esp -->|"drive"| plant
    plant -->|"position"| pot
    pot -->|"FB2"| adc
    adc -->|"measured state"| ref
```

## IR pause and rearm state machine

![IR pause and rearm state machine](figuras/05-estados.svg)

STOP/fault cancellation applies from every active or paused state. Renewed presence returns qualification/rearm to pause.

```mermaid
flowchart LR
    idle["STOPPED / DISARMED<br/>RUN initially explicit<br/>No old command replay<br/>Fresh valid state required"]
    run["RUNNING<br/>Authorized active Path<br/>Normal reference and PID updates<br/>New presence triggers inhibition"]
    pause["PRESENCE PAUSE<br/>Local PWM zero; Path paused<br/>Preserve valid execution context<br/>No qualification while IR is LOW"]
    cancel["CANCELLED<br/>Manual STOP / stale or invalid data<br/>Communication fault / observed reboot<br/>No automatic restart on recovery"]
    ack["REARM / ACK WAIT<br/>Same authorized execution only<br/>Host validates fresh handshake<br/>Resume reference after confirmation"]
    clear["CLEAR QUALIFICATION<br/>IR HIGH for 2000 continuous ms<br/>New LOW resets countdown<br/>No blocking delay(2000)"]
    idle -->|"RUN + handshake"| run
    run -->|"presence"| pause
    pause -->|"IR HIGH"| clear
    clear -->|"2 s clear"| ack
    ack -->|"valid ACK"| run
    run -->|"STOP / fault"| cancel
```

## Presence event sequence - electrical inhibition

![Presence event sequence - electrical inhibition](figuras/06-sequencia.svg)

This is an intended event order, not a measured time-scale diagram; sensor-to-output latency remains unmeasured.

```mermaid
flowchart LR
    detect["1. IR OUT goes LOW<br/>Digital presence, not distance<br/>Firmware checks LOW each loop<br/>Detection latency not measured"]
    inhibit["2. ESP inhibits drive<br/>PWM zero / local latch<br/>IR1 and FB2 report state<br/>Arm may lower under gravity"]
    pause["3. Host / browser pause<br/>Fresh telemetry is validated<br/>Freeze active Path progression<br/>Do not dispatch deferred gripper step"]
    resume["6. Continue active Path<br/>Resume only after valid ACK<br/>No resume after STOP or fault<br/>Next steps remain ordered"]
    ack["5. Rearm handshake<br/>Host requests REARM<br/>ESP checks qualified clear state<br/>Fresh ACK before actuation"]
    clear["4. IR remains HIGH<br/>2000 ms continuous clear<br/>Any new LOW restarts countdown<br/>No new initial RUN is synthesized"]
    detect -->|"local response"| inhibit
    inhibit -->|"telemetry"| pause
    pause -->|"object removed"| clear
    clear -->|"qualified clear"| ack
    ack -->|"acknowledged"| resume
```

## Functional electrical interfaces - verify actual power wiring

![Functional electrical interfaces - verify actual power wiring](figuras/07-eletrica.svg)

Interface map only, NOT a validated wiring schematic. Potentiometer feedback is listed at ESP32; power wiring is intentionally unspecified.

```mermaid
flowchart LR
    pi["Raspberry Pi<br/>USB data to CP2102 / ESP32<br/>Host power rating: confirm<br/>Do not infer motor power from USB"]
    esp["ESP32 logic<br/>IN1: 23,19,25 / IN2: 22,18,26<br/>EN: 17,16,27 / POT: 32,35,34<br/>Logic and ADC limits must be respected"]
    driver["3 drivers + modified motors<br/>IN1 / IN2 / EN per joint<br/>Driver models and ratings: confirm<br/>Motor power and protections: confirm"]
    ir["Flying Fish digital IR<br/>Reported supply: ESP32 3V3 / GND<br/>OUT -&gt; GPIO14; LOW = presence<br/>No distance output"]
    grip["Gripper servo<br/>Signal GPIO21; 50 Hz<br/>Supply voltage/current: confirm<br/>Configured pulses: 500-2500 us"]
    power["POWER / GROUND: UNCONFIRMED<br/>Inspect real supplies, fuse and wiring<br/>Verify signal ground / isolation scheme<br/>Never apply unknown voltage to ADC"]
    pi -->|"USB-UART"| esp
    esp -->|"direction / PWM"| driver
    ir -->|"OUT / 3V3 / GND"| esp
    esp -->|"servo signal"| grip
```

## Resultados medidos

![Measured idle comparison](figuras/08-resultados.svg)

Dados extraídos de `analysis.json`; CPU/PSS conforme resumos por execução. Ver também os [quatro gráficos originais](../experiments/ab-idle-5x60-2026-12-03/charts.html).
