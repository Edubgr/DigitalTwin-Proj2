"""Build local documentation only. No serial, SSH, HTTP or robot commands.

Run from any directory. --pdf additionally prints the local HTML using Playwright
and an installed Chrome; it never downloads a browser or web dependencies.
"""

import argparse
import hashlib
import html
import json
import statistics
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIG = HERE / "figuras"


def node(key, x, y, title, body):
    return (key, x, y, title, body)


# Coordinates, descriptions and edges are shared by SVG and Mermaid exports.
DIAGRAMS = [
    (
        "01-sistema",
        "System overview",
        [
            node(
                "browser",
                40,
                130,
                "Operator browser",
                "3D viewer / dashboard / saved Path\nExplicit RUN and manual STOP\nNo physical PID in the browser",
            ),
            node(
                "host",
                440,
                130,
                "Raspberry Pi host",
                "Python API + physical PID\nHTTP / WebSocket :8000\nLocal assets; SQLite writer thread",
            ),
            node(
                "planner",
                840,
                130,
                "ROS 2 / MoveIt",
                "ARM64 headless container\nLocal HTTP bridge :8081\nPlanning is not physical actuation",
            ),
            node(
                "sim",
                40,
                450,
                "MuJoCo model",
                "Optional simulation via to_thread\nControl awaits the simulation step\nNot a separate physical controller",
            ),
            node(
                "esp",
                440,
                450,
                "ESP32 firmware",
                "USB-UART 115200 baud\nADC / PWM / IR interlock\nLocal command watchdog: 250 ms",
            ),
            node(
                "plant",
                840,
                450,
                "Physical robot",
                "3 modified joint servos + drivers\nPotentiometer feedback; gripper\nDigital IR presence sensor",
            ),
        ],
        [
            ("browser", "host", "HTTP / WS"),
            ("host", "planner", "plan / scene"),
            ("host", "esp", "CMD2 / FB2 / IR1"),
            ("esp", "plant", "drive / feedback"),
            ("host", "sim", "optional model step"),
        ],
        "Functional data paths; labels do not imply synchronous timing or a hard real-time guarantee.",
    ),
    (
        "02-sequencial",
        "A - sequential host path",
        [
            node(
                "release",
                40,
                130,
                "1. Scheduled release",
                "Parent asyncio control task\nNominal T = 10 ms, D = 10 ms\nNormal Linux scheduling",
            ),
            node(
                "rx",
                440,
                130,
                "2. Acquire and parse",
                "Physical USB owner: host cycle\nAt most 2048 bytes / 64 lines\nValidate ADC, ACK and freshness",
            ),
            node(
                "pid",
                840,
                130,
                "3. Control decision",
                "Interlock / reference / three PIDs\nMotor controllers run in sequence\nSame control logic as architecture B",
            ),
            node(
                "other",
                40,
                450,
                "Outside sequential scope",
                "HTTP / WS coroutines still coexist\nSQLite disk writer is a thread\nROS, browser and ESP are separate",
            ),
            node(
                "log",
                440,
                450,
                "5. Record and wait",
                "Timing ring / enqueue database data\nJSON serialization remains in caller\nDisk writes run in parent writer thread",
            ),
            node(
                "tx",
                840,
                450,
                "4. Transmit bounded intent",
                "Latest command / STOP generation\nSerial write timeout: 150 ms\nTimeout can exceed nominal deadline",
            ),
        ],
        [
            ("release", "rx", "cycle"),
            ("rx", "pid", "fresh state"),
            ("pid", "tx", "PWM / STOP"),
            ("tx", "log", "record"),
        ],
        "Only acquisition -> parser -> control -> transmission is sequential; the entire app is not single-threaded.",
    ),
    (
        "03-concorrente",
        "B - serial transport in a spawned process",
        [
            node(
                "control",
                40,
                130,
                "Parent: control + API",
                "asyncio PID / HTTP / WebSocket\nParser and ACK policy stay here\nSQLite writer also stays in parent",
            ),
            node(
                "bridge",
                440,
                130,
                "Parent: bridge threads",
                "Reader / writer / reconnect\nProcessPort adapter; no USB handle\nSTOP generations invalidate old work",
            ),
            node(
                "ipc",
                840,
                130,
                "Bounded IPC",
                "RX: 16 x <=256-byte chunks\nTX: 1; replies: 2; startup: 1\nCommand lifetime: 250 ms",
            ),
            node(
                "locks",
                40,
                450,
                "Synchronization limits",
                "Shared-value mutex wait <=50 ms\nLock-free shutdown byte\nNormal thread locks have no global bound",
            ),
            node(
                "esp",
                440,
                450,
                "ESP32",
                "Same firmware and local protection\nCMD2 / FB2 / IR1 over USB-UART\nNo per-motor process or task",
            ),
            node(
                "child",
                840,
                450,
                "Child: physical serial owner",
                "spawn process opens USB\nRead/write and generation checks\nIdle poll sleep 1 ms, not a deadline",
            ),
        ],
        [
            ("control", "bridge", "state / intents"),
            ("bridge", "ipc", "queue / values"),
            ("ipc", "child", "bounded requests"),
            ("child", "esp", "USB serial"),
        ],
        "Transport isolation is implemented; process-per-function control/API/database separation is not implemented.",
    ),
    (
        "04-controle",
        "Physical closed-loop control",
        [
            node(
                "ref",
                40,
                130,
                "Reference generator",
                "MoveIt trajectory / approved target\nPhysical mapping around 135 degrees\nDirect drive; directions [1,-1,1]",
            ),
            node(
                "pid",
                440,
                130,
                "Host: three PID controllers",
                "Nominal cycle 10 ms\nStop within 1 degree\nRestart >2 degrees for 15 cycles",
            ),
            node(
                "esp",
                840,
                130,
                "ESP32 + external drivers",
                "Signed PWM [-255,255], min 60\nMotor PWM: 1 kHz / 8 bits\nIR and watchdog can inhibit drive",
            ),
            node(
                "adc",
                40,
                450,
                "Feedback conversion",
                "theta = 270*(4095-ADC)/4095\nq = direction*radians(theta-135)\n3-sample moving average / freshness",
            ),
            node(
                "pot",
                440,
                450,
                "Potentiometers / ESP ADC",
                "GPIO32 / GPIO35 / GPIO34\n12-bit configured acquisition\nNo external angular calibration proved",
            ),
            node(
                "plant",
                840,
                450,
                "Joint motors and mechanics",
                "Three modified servos\nGravity can lower arm at zero PWM\nNo automatic holding torque added",
            ),
        ],
        [
            ("ref", "pid", "setpoint"),
            ("pid", "esp", "CMD2"),
            ("esp", "plant", "drive"),
            ("plant", "pot", "position"),
            ("pot", "adc", "FB2"),
            ("adc", "ref", "measured state"),
        ],
        "Feedback returns to the host reference/control state. Zero PWM is electrical inhibition, not mechanical retention.",
    ),
    (
        "05-estados",
        "IR pause and rearm state machine",
        [
            node(
                "idle",
                40,
                130,
                "STOPPED / DISARMED",
                "RUN initially explicit\nNo old command replay\nFresh valid state required",
            ),
            node(
                "run",
                440,
                130,
                "RUNNING",
                "Authorized active Path\nNormal reference and PID updates\nNew presence triggers inhibition",
            ),
            node(
                "pause",
                840,
                130,
                "PRESENCE PAUSE",
                "Local PWM zero; Path paused\nPreserve valid execution context\nNo qualification while IR is LOW",
            ),
            node(
                "cancel",
                40,
                450,
                "CANCELLED",
                "Manual STOP / stale or invalid data\nCommunication fault / observed reboot\nNo automatic restart on recovery",
            ),
            node(
                "ack",
                440,
                450,
                "REARM / ACK WAIT",
                "Same authorized execution only\nHost validates fresh handshake\nResume reference after confirmation",
            ),
            node(
                "clear",
                840,
                450,
                "CLEAR QUALIFICATION",
                "IR HIGH for 2000 continuous ms\nNew LOW resets countdown\nNo blocking delay(2000)",
            ),
        ],
        [
            ("idle", "run", "RUN + handshake"),
            ("run", "pause", "presence"),
            ("pause", "clear", "IR HIGH"),
            ("clear", "ack", "2 s clear"),
            ("ack", "run", "valid ACK"),
            ("run", "cancel", "STOP / fault"),
        ],
        "STOP/fault cancellation applies from every active or paused state. Renewed presence returns qualification/rearm to pause.",
    ),
    (
        "06-sequencia",
        "Presence event sequence - electrical inhibition",
        [
            node(
                "detect",
                40,
                130,
                "1. IR OUT goes LOW",
                "Digital presence, not distance\nFirmware checks LOW each loop\nDetection latency not measured",
            ),
            node(
                "inhibit",
                440,
                130,
                "2. ESP inhibits drive",
                "PWM zero / local latch\nIR1 and FB2 report state\nArm may lower under gravity",
            ),
            node(
                "pause",
                840,
                130,
                "3. Host / browser pause",
                "Fresh telemetry is validated\nFreeze active Path progression\nDo not dispatch deferred gripper step",
            ),
            node(
                "resume",
                40,
                450,
                "6. Continue active Path",
                "Resume only after valid ACK\nNo resume after STOP or fault\nNext steps remain ordered",
            ),
            node(
                "ack",
                440,
                450,
                "5. Rearm handshake",
                "Host requests REARM\nESP checks qualified clear state\nFresh ACK before actuation",
            ),
            node(
                "clear",
                840,
                450,
                "4. IR remains HIGH",
                "2000 ms continuous clear\nAny new LOW restarts countdown\nNo new initial RUN is synthesized",
            ),
        ],
        [
            ("detect", "inhibit", "local response"),
            ("inhibit", "pause", "telemetry"),
            ("pause", "clear", "object removed"),
            ("clear", "ack", "qualified clear"),
            ("ack", "resume", "acknowledged"),
        ],
        "This is an intended event order, not a measured time-scale diagram; sensor-to-output latency remains unmeasured.",
    ),
    (
        "07-eletrica",
        "Functional electrical interfaces - verify actual power wiring",
        [
            node(
                "pi",
                40,
                130,
                "Raspberry Pi",
                "USB data to CP2102 / ESP32\nHost power rating: confirm\nDo not infer motor power from USB",
            ),
            node(
                "esp",
                440,
                130,
                "ESP32 logic",
                "IN1: 23,19,25 / IN2: 22,18,26\nEN: 17,16,27 / POT: 32,35,34\nLogic and ADC limits must be respected",
            ),
            node(
                "driver",
                840,
                130,
                "3 drivers + modified motors",
                "IN1 / IN2 / EN per joint\nDriver models and ratings: confirm\nMotor power and protections: confirm",
            ),
            node(
                "ir",
                40,
                450,
                "Flying Fish digital IR",
                "Reported supply: ESP32 3V3 / GND\nOUT -> GPIO14; LOW = presence\nNo distance output",
            ),
            node(
                "grip",
                440,
                450,
                "Gripper servo",
                "Signal GPIO21; 50 Hz\nSupply voltage/current: confirm\nConfigured pulses: 500-2500 us",
            ),
            node(
                "power",
                840,
                450,
                "POWER / GROUND: UNCONFIRMED",
                "Inspect real supplies, fuse and wiring\nVerify signal ground / isolation scheme\nNever apply unknown voltage to ADC",
            ),
        ],
        [
            ("pi", "esp", "USB-UART"),
            ("esp", "driver", "direction / PWM"),
            ("ir", "esp", "OUT / 3V3 / GND"),
            ("esp", "grip", "servo signal"),
        ],
        "Interface map only, NOT a validated wiring schematic. Potentiometer feedback is listed at ESP32; power wiring is intentionally unspecified.",
    ),
]


def esc(value):
    return html.escape(str(value), quote=True)


def svg_start(title, description, height=850):
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="{height}" viewBox="0 0 1200 {height}" role="img" aria-labelledby="title desc" lang="en">',
        f'<title id="title">{esc(title)}</title><desc id="desc">{esc(description)}</desc>',
        '<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8" fill="#45627e"/></marker></defs>',
        "<style>text{font-family:Arial,sans-serif;fill:#17324d}.heading{font-size:27px;font-weight:700}.label{font-size:18px;font-weight:700}.body{font-size:16px}.edge{font-size:14px;paint-order:stroke;stroke:#f5f8fc;stroke-width:5px;stroke-linejoin:round}.note{font-size:16px;fill:#4b5869}</style>",
        f'<rect width="1200" height="{height}" fill="#f5f8fc"/>',
        f'<text x="40" y="54" class="heading">{esc(title)}</text>',
        '<text x="40" y="85" class="note">SEM0544 / Digital twin / Technical review draft / 2026-12-03</text>',
    ]


def text_lines(out, text, x, y, width=37, css="body", step=24):
    for paragraph in text.splitlines():
        for line in textwrap.wrap(paragraph, width=width) or [""]:
            out.append(f'<text x="{x}" y="{y}" class="{css}">{esc(line)}</text>')
            y += step
    return y


def render_diagram(stem, title, nodes, edges, note):
    out = svg_start(title, note + " " + " ".join(n[3] + ": " + n[4] for n in nodes))
    lookup = {n[0]: n for n in nodes}
    # All connections go through the channels between equal-size boxes.
    for src, dst, label in edges:
        a, b = lookup[src], lookup[dst]
        x1, y1, x2, y2 = a[1], a[2], b[1], b[2]
        if y1 == y2:
            if x2 > x1:
                p1, p2 = (x1 + 320, y1 + 95), (x2, y2 + 95)
            else:
                p1, p2 = (x1, y1 + 95), (x2 + 320, y2 + 95)
            lx, ly = (p1[0] + p2[0]) / 2, p1[1] - 16
            path = f"M{p1[0]},{p1[1]} L{p2[0]},{p2[1]}"
        elif x1 == x2:
            p1 = (x1 + 160, y1 + 190 if y2 > y1 else y1)
            p2 = (x2 + 160, y2 if y2 > y1 else y2 + 190)
            lx, ly = p1[0], (p1[1] + p2[1]) / 2 - 8
            path = f"M{p1[0]},{p1[1]} L{p2[0]},{p2[1]}"
        else:
            p1, p2 = (x1 + 160, y1 + 190), (x2 + 160, y2)
            mid = 385
            path = f"M{p1[0]},{p1[1]} V{mid} H{p2[0]} V{p2[1]}"
            lx, ly = (p1[0] + p2[0]) / 2, mid - 12
        out.append(
            f'<path d="{path}" fill="none" stroke="#45627e" stroke-width="2.5" marker-end="url(#arrow)"/>'
        )
        # Split edge labels to fit the 80-pixel horizontal channel.
        lines = textwrap.wrap(label, width=11) if y1 == y2 else [label]
        for i, line in enumerate(lines):
            out.append(
                f'<text x="{lx}" y="{ly - (len(lines) - 1 - i) * 17}" text-anchor="middle" class="edge">{esc(line)}</text>'
            )
    for _, x, y, heading, body in nodes:
        out.append(
            f'<rect x="{x}" y="{y}" width="320" height="190" rx="12" fill="white" stroke="#7e9bb8" stroke-width="2"/>'
        )
        end = text_lines(out, heading, x + 16, y + 30, width=29, css="label", step=23)
        text_lines(out, body, x + 16, end + 14, width=36, step=23)
    text_lines(out, note, 40, 735, width=125, css="note")
    out.append("</svg>")
    (FIG / f"{stem}.svg").write_text("\n".join(out), encoding="utf-8")


def table(headers, rows):
    return (
        "<table><thead><tr>"
        + "".join(f"<th>{esc(x)}</th>" for x in headers)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in row) + "</tr>" for row in rows)
        + "</tbody></table>"
    )


def resource_summary(idle):
    result = {}
    for mode in ("sequential", "concurrent"):
        runs = [r["resources"] for r in idle["runs"] if r["architecture"] == mode]
        result[mode] = {
            "cpu_median_of_run_means": statistics.median(
                r["aggregate_cpu_percent_one_core_mean"] for r in runs
            ),
            "pss_median_of_run_medians_mib": statistics.median(
                r["pss_sum_mib"]["median"] for r in runs
            ),
        }
    return result


def render_results(idle):
    out = svg_start(
        "Measured idle comparison - five 60 s runs per mode",
        "Controlled idle experiment; no demonstrated deadline advantage from concurrency.",
    )
    pooled = idle["pooled_timing"]
    metrics = [
        (
            "Deadline misses (%)",
            [100 * pooled[m]["deadline_miss_fraction"] for m in ("sequential", "concurrent")],
            2,
            "Fraction of 30,000 completed cycles per mode",
        ),
        (
            "Release jitter p99 (ms)",
            [
                pooled[m]["metrics_ms"]["release_jitter_ms"]["p99"]
                for m in ("sequential", "concurrent")
            ],
            16,
            "Pooled raw-cycle percentile",
        ),
    ]
    for i, (title, values, bound, note) in enumerate(metrics):
        top = 150 + i * 280
        out.append(f'<text x="60" y="{top}" class="heading">{esc(title)}</text>')
        for j, (mode, value) in enumerate(zip(("Sequential", "Concurrent"), values)):
            y = top + 45 + j * 65
            out.append(f'<text x="60" y="{y + 24}" class="label">{mode}</text>')
            out.append(
                f'<rect x="240" y="{y}" width="{700 * value / bound}" height="36" rx="3" fill="{["#2264a1", "#c16b22"][j]}"/>'
            )
            out.append(
                f'<text x="{255 + 700 * value / bound}" y="{y + 25}" class="label">{value:.3f}</text>'
            )
        out.append(
            f'<text x="60" y="{top + 205}" class="note">{esc(note)}; linear scale from zero.</text>'
        )
    a, b = (resource_summary(idle)[m] for m in ("sequential", "concurrent"))
    text_lines(
        out,
        f"No demonstrated deadline advantage. CPU: {a['cpu_median_of_run_means']:.2f}% vs {b['cpu_median_of_run_means']:.2f}% of one core; PSS: {a['pss_median_of_run_medians_mib']:.2f} vs {b['pss_median_of_run_medians_mib']:.2f} MiB. Resource summaries use run-level medians, not pooled cycle percentiles.",
        60,
        735,
        width=120,
        css="note",
    )
    out.append("</svg>")
    (FIG / "08-resultados.svg").write_text("\n".join(out), encoding="utf-8")


def build():
    FIG.mkdir(exist_ok=True)
    idle_path = ROOT / "docs/experiments/ab-idle-5x60-2026-12-03/analysis.json"
    powered_path = ROOT / "docs/experiments/powered-ab-two-poses-analysis.json"
    idle = json.loads(idle_path.read_text(encoding="utf-8"))
    powered = json.loads(powered_path.read_text(encoding="utf-8"))
    diagram_md = [
        "# Diagramas da implementação\n",
        "SVGs em inglês, vetoriais e offline. Fontes Mermaid editáveis abaixo; "
        "os SVGs e as fontes são gerados da mesma definição em `gerar_anexos.py`. "
        "Alterar a definição no gerador para manter as duas formas consistentes.\n",
        "**Atenção:** esquema elétrico funcional, não circuito de potência validado. "
        "A sequência IR não é uma escala de tempo medida.\n",
    ]
    for diagram in DIAGRAMS:
        stem, title, nodes, edges, note = diagram
        render_diagram(*diagram)
        diagram_md += [
            f"## {title}\n",
            f"![{title}](figuras/{stem}.svg)\n",
            note + "\n",
            "```mermaid",
            "flowchart LR",
        ]
        for key, _, _, heading, body in nodes:
            label = esc(heading + "\n" + body).replace("\n", "<br/>")
            diagram_md.append(f'    {key}["{label}"]')
        diagram_md += [f'    {src} -->|"{esc(label)}"| {dst}' for src, dst, label in edges]
        diagram_md += ["```\n"]
    render_results(idle)
    diagram_md += [
        "## Resultados medidos\n",
        "![Measured idle comparison](figuras/08-resultados.svg)\n",
        "Dados extraídos de `analysis.json`; CPU/PSS conforme resumos por execução. "
        "Ver também os [quatro gráficos originais](../experiments/ab-idle-5x60-2026-12-03/charts.html).\n",
    ]
    (HERE / "diagramas.md").write_text("\n".join(diagram_md), encoding="utf-8")

    artifact_paths = [
        idle_path,
        powered_path,
        ROOT / "docs/experiments/ab-idle-5x60-2026-12-03.zip",
        ROOT / "docs/experiments/powered-ab-two-poses-2026-12-03.zip",
        ROOT / "docs/experiments/powered-ab-two-poses-summary.json",
        ROOT / "docs/experiments/powered-ab-approved-poses.json",
        ROOT / "docs/experiments/powered-ab-retry-restored-health.json",
    ]
    evidence = {
        "document_date": "2026-12-03",
        "status": "Technical review draft, not final certified submission",
        "generator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "measured_host_software": idle["software"],
        "firmware_identity_note": "Measured manifests have null firmware banner identity; cleaned IR-only sources were compiled but not flashed.",
        "idle_pooled_timing": idle["pooled_timing"],
        "idle_resource_summary": resource_summary(idle),
        "idle_analysis": idle,
        "powered_functional_analysis": powered,
        "artifacts": [
            {
                "path": p.relative_to(ROOT).as_posix(),
                "bytes": p.stat().st_size,
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
            for p in artifact_paths
        ],
        "limitations": [
            "Powered starts differ; elapsed times are not a controlled ranking.",
            "All four powered endpoints were approximate, not exact settled arrivals.",
            "No presence pause events occurred in the powered comparison.",
            "Sensor-to-electrical-inhibition latency is unmeasured.",
            "Zero PWM does not mechanically retain the arm; gravity lowering accepted by operator for a small prototype in a clear area.",
            "Driver models, supply ratings and actual power wiring require confirmation.",
        ],
    }
    (HERE / "evidencias.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    pooled = idle["pooled_timing"]
    rows = []
    for m in ("sequential", "concurrent"):
        p = pooled[m]
        rows.append(
            [
                m,
                p["samples"],
                p["deadline_misses"],
                f"{100 * p['deadline_miss_fraction']:.3f}%",
                f"{p['metrics_ms']['release_jitter_ms']['p99']:.3f}",
            ]
        )
    resources = resource_summary(idle)
    a, b = (resources[m] for m in ("sequential", "concurrent"))
    sections = [
        "<section><h1>Technical annex — robot digital twin</h1>",
        "<p>SEM0544 · 2026-12-03 · Technical review draft</p>",
        "<p><strong>Author, academic ID, institution, class and instructor: TO BE COMPLETED.</strong></p>",
        "<p>Local diagrams and measured evidence. No network assets. This annex does not run or control hardware.</p>",
        "<h2>Measured idle comparison</h2><p>Five 60 s runs per mode; 10 s warmup; alternating paired order. RUN, simulation and planning off; IR clear.</p>",
        table(["Mode", "Cycles", "Misses", "Miss fraction", "Release jitter p99 (ms)"], rows),
        table(
            ["Run-level resource summary", "Sequential", "Concurrent"],
            [
                [
                    "CPU: median of run means (% of one core)",
                    f"{a['cpu_median_of_run_means']:.2f}",
                    f"{b['cpu_median_of_run_means']:.2f}",
                ],
                [
                    "PSS: median of run medians (MiB)",
                    f"{a['pss_median_of_run_medians_mib']:.2f}",
                    f"{b['pss_median_of_run_medians_mib']:.2f}",
                ],
            ],
        ),
        "<p>No demonstrated deadline advantage from concurrency in this scenario. Internal cycle scopes differ; lower cycle execution time is not proof of lower actuation latency.</p>",
        "<h2>Outstanding evidence</h2><p>Confirm driver/supply specifications and actual power wiring. Measure IR-to-inhibition latency, validate repeated browser Path pause/resume, fault recovery and hotspot boot persistence. External angle calibration remains incomplete.</p></section>",
    ]
    for stem, title, _, _, note in DIAGRAMS:
        sections.append(
            f'<section><h1>{esc(title)}</h1><img src="figuras/{stem}.svg" alt="{esc(title + ". " + note)}"/><p>{esc(note)}</p></section>'
        )
    sections.append(
        '<section><h1>Idle results</h1><img src="figuras/08-resultados.svg" alt="Idle comparison: 372 vs 373 misses; jitter p99 10.836 vs 11.812 ms."/><p>Source: stored raw-cycle analysis; no new experiment was performed for this annex.</p></section>'
    )
    power_rows = []
    for run in powered["architectures"]:
        for step in run["steps"]:
            power_rows.append(
                [
                    run["architecture"],
                    step["index"],
                    f"{step['elapsed_step_s']:.3f}",
                    " / ".join(f"{v:+.3f}" for v in step["terminal_error_degrees"]),
                    "Approximate; exact arrival NOT confirmed",
                ]
            )
    sections += [
        "<section><h1>Powered functional validation</h1>",
        "<p>One two-goal cycle per mode, planning scales 0.1, no gripper. Approximate endpoints accepted only after nominal +1 s with error no larger than 8 degrees per joint. Different initial poses: not a controlled elapsed-time comparison.</p>",
        table(
            ["Mode", "Step", "Step elapsed (s)", "Terminal errors (degrees)", "Result"], power_rows
        ),
        "<p>Sequential test: 24.147 s, 474 feedback messages, 2377 timing cycles / 3 misses. Concurrent test: 26.731 s, 516 messages, 2631 cycles / 2 misses. No presence pause events in these cycles.</p>",
        "<h2>Electrical inhibition is not mechanical immobilization</h2><p>The operator confirmed gravity lowering after torque removal and accepted it for this small prototype in a clear area. STOP remains zero PWM; no automatic holding torque was added.</p>",
        "<h2>Configuration and scheduling</h2>",
        table(
            ["Item", "Implemented value / scope"],
            [
                [
                    "Host control",
                    "10 ms nominal; normal Linux scheduling; no configured FIFO/RR, affinity or PREEMPT_RT",
                ],
                [
                    "ESP watchdog / IR clear qualification",
                    "250 ms without valid command / 2000 ms continuous clear",
                ],
                ["Host acquisition and ACK freshness / operator lease", "250 ms / 3 s"],
                [
                    "SQLite",
                    "Dedicated parent-process writer thread in both modes; queue 20,000; batches up to 100",
                ],
                [
                    "Concurrent process",
                    "Physical serial transport only; PID, parser and API remain in parent",
                ],
            ],
        ),
        "</section>",
        "<section><h1>Evidence and reproducibility</h1>",
        "<p>Artifact hashes identify local measured inputs, not a newly flashed firmware. Measured firmware banner fields are null. IR-only source cleanup was compiled but not flashed.</p>",
        table(
            ["Local artifact (relative to repository root)", "Bytes", "SHA-256"],
            [[a["path"], a["bytes"], a["sha256"]] for a in evidence["artifacts"]],
        ),
        '<p>Full values: <a href="evidencias.json">evidencias.json</a>. Portuguese report: <a href="relatorio.md">relatorio.md</a>. Sources and task tables: <a href="tabelas.md">tabelas.md</a>.</p>',
        "<p>No hard real-time, certified safety, exact positioning or unmeasured sensor latency claim is made.</p></section>",
    ]
    document = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SEM0544 technical annex</title><style>
    *{box-sizing:border-box}body{margin:0;background:#e9eef4;color:#17324d;font:16px Arial,sans-serif}section{max-width:1250px;margin:24px auto;padding:28px;background:white;break-after:page}h1{font-size:28px;margin:0 0 18px}h2{font-size:20px}p{line-height:1.5}img{display:block;width:100%;max-height:650px;object-fit:contain}table{width:100%;border-collapse:collapse;margin:16px 0;font-size:14px}td,th{border:1px solid #b7c7d8;padding:9px;text-align:left;overflow-wrap:anywhere}th{background:#edf3f9}a{color:#185c9e}@page{size:A4 landscape;margin:10mm}@media print{body{background:white;font-size:11px}section{margin:0;padding:4mm;max-width:none;height:auto;break-inside:avoid}section:last-child{break-after:auto}h1{font-size:20px;margin-bottom:8px}h2{font-size:15px}p{margin:8px 0}img{height:152mm;max-height:152mm}table{font-size:10px;margin:9px 0}td,th{padding:5px}}
    </style></head><body>"""
    (HERE / "anexo-tecnico.html").write_text(
        document + "\n".join(sections) + "</body></html>\n", encoding="utf-8"
    )
    print(
        f"Generated {len(DIAGRAMS) + 1} SVG figures, Mermaid sources, HTML and evidence manifest in {HERE}"
    )


def print_pdf():
    from playwright.sync_api import sync_playwright

    chrome = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    if not chrome.is_file():
        raise FileNotFoundError(
            "Installed Chrome not found; print the local HTML manually or configure this path."
        )
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(chrome), headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((HERE / "anexo-tecnico.html").as_uri(), wait_until="load")
        page.evaluate("document.fonts.ready")
        assert page.locator("html").get_attribute("lang") == "en"
        assert page.locator("img").evaluate_all(
            "(imgs) => imgs.every(i => i.complete && i.naturalWidth > 0)"
        )
        assert not errors, errors
        page.pdf(
            path=str(HERE / "anexo-tecnico.pdf"), prefer_css_page_size=True, print_background=True
        )
        page.screenshot(path=str(HERE / "figuras/preview-anexo.png"), full_page=False)
        browser.close()
    print("Printed anexo-tecnico.pdf; all local figure images loaded successfully.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pdf", action="store_true", help="Print the local HTML using installed Chrome/Playwright"
    )
    args = parser.parse_args()
    build()
    if args.pdf:
        print_pdf()
