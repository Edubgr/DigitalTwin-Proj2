# Gêmeo digital de braço robótico: arquiteturas sequencial e concorrente

**SEM0544 — Sistemas Embarcados — versão técnica para revisão, 03/12/2026**  
Autor(es), identificação acadêmica, instituição, turma e docente: **preencher**.

## 1. Introdução

O projeto integra visualização de um braço de três juntas, planejamento de
trajetórias, simulação e atuação física supervisionada. O objetivo é portar a
aplicação para Raspberry Pi, preservar as funcionalidades do gêmeo digital e
comparar duas organizações do processamento do host sem retirar as proteções.
Não se trata de um controlador industrial certificado ou de tempo real rígido.

A pergunta experimental é: separar o transporte serial em um processo melhora
o cumprimento do prazo nominal de 10 ms, e a que custo de CPU e memória?

## 2. Sistema e escopo

O navegador apresenta o robô, dashboard, alvos, garra e Path. A Pi executa API,
controle físico, registro, MuJoCo e planejamento MoveIt headless. A ESP32 aplica
PWM aos drivers, amostra os potenciômetros e inibe eletricamente o acionamento
por presença ou watchdog. Os três servos modificados não têm sua eletrônica
interna original: a malha física de posição está no Python da Pi.

Os caminhos de visualização, planejamento e controle são distintos. Aceitação
de plano não comprova execução; ACK serial não comprova chegada mecânica.
Ver [diagramas](diagramas.md) e [tabelas T1–T3](tabelas.md).

## 3. Hardware e interfaces elétricas

O host identificado é Raspberry Pi 4, aproximadamente 1 GB, ARM64. A ESP32 usa
USB–UART CP2102 a 115200 baud. Cada junta tem dois sinais de direção, PWM e
feedback analógico. O IR digital Flying Fish é alimentado em 3,3 V, OUT no
GPIO14, LOW indicando presença; não fornece distância. A garra usa GPIO21.

A pinagem completa está na T2. O desenho elétrico fornecido é **funcional**,
não um circuito de potência final conferido: faltam identificação dos drivers,
motores, fonte(s), tensões/correntes, proteções e fiação real. Não conectar
potenciômetros ou sinais de tensão desconhecida diretamente ao ADC da ESP32.

O usuário confirmou que o braço baixa por gravidade ao perder torque e aceita
esse comportamento para o protótipo pequeno em área livre. Mantém-se STOP com
PWM zero: inibição elétrica não significa frenagem ou retenção mecânica.

## 4. Software

O backend Python oferece HTTP/WebSocket e executa três PIDs sequencialmente em
uma tarefa `asyncio` nominal de 10 ms. O frontend orquestra os passos do Path,
mas não calcula PWM. O firmware Arduino-ESP32 usa superloop não bloqueante para
parser, sensor e watchdog; não foram criadas tarefas próprias com `xTaskCreate`.

O modelo é de acionamento direto, matriz identidade, centro em 135° e direção
do ombro invertida. O mapeamento linear é
`theta = 270*(4095-ADC)/4095`, `q = direction*radians(theta-135)`.
Não houve verificação externa completa da calibração. Há PWM mínimo 60,
parada dentro de 1° e reinício acima de 2° por 15 ciclos nominais.

MuJoCo é executado via `to_thread`, mas o controle aguarda seu passo quando
habilitado. MoveIt/ROS 2 Humble roda em container ARM64 com bridge HTTP local.
O registro SQLite usa thread dedicada **dentro do processo pai**; serialização
e enfileiramento ainda têm custo no chamador. Não há escrita em disco síncrona
de todos os registros dentro do superloop A.

## 5. Arquitetura A — referência sequencial

`HOST_ARCHITECTURE=sequential` concentra aquisição serial limitada, parser,
controle e transmissão no ciclo do host. Há limites de 2048 bytes/64 linhas por
ciclo, buffer parcial de 4096 bytes e timeout de escrita de 150 ms. Esse timeout
é maior que o deadline nominal e constitui uma possível fonte de bloqueio.

O escopo sequencial é esse caminho, não toda a aplicação: HTTP, tarefas
assíncronas, thread SQLite, navegador, firmware e ROS permanecem concorrentes.
Não se introduziu espera artificial para prejudicar A.

## 6. Arquitetura B e estratégia soft real-time

`HOST_ARCHITECTURE=concurrent` cria por `spawn` um processo que detém a porta
serial física. O pai mantém PID, parser, API e threads de ponte; logo não se
implementou a proposta inicial de um processo por função. A separação permite
isolar transporte, mas adiciona IPC e cópias/escalonamento.

Filas limitadas, validade de comandos, IDs/ACKs e gerações de STOP reduzem o risco
de reaplicar comandos antigos. A fila RX comporta 16 chunks de até 256 bytes;
TX tem um slot. Valores compartilhados usam aquisição de mutex limitada a 50 ms;
o sinal de encerramento é um byte sem semáforo para não depender de lock órfão.
Não se deve inferir que todos os locks Python têm esse timeout.

Linux usa escalonamento normal, sem FIFO/RR, afinidade fixa ou PREEMPT_RT
configurados. O período é uma meta soft real-time medida, não garantia. STOP
tem precedência lógica no protocolo, não prioridade especial de CPU. O modo
padrão `current_asyncio_backend` também existe e não deve ser confundido com A.

## 7. Comunicação e intertravamento

HTTP/WebSocket conecta cliente e Pi. O planejamento usa bridge em loopback
8081. A serial usa linhas ASCII com CMD2, FB2, IR1, STOP, REARM e SERVO;
campos, limites e IDs são validados, sem CRC adicional da aplicação. A T6
explica taxas e significado das mensagens.

Presença durante Path ativo zera acionamento e pausa a progressão. O IR deve
ficar livre continuamente por 2 s; novo LOW reinicia a contagem. Com telemetria
válida e execução ainda autorizada, o host solicita rearmamento, valida ACK e
retoma. O primeiro RUN continua explícito. STOP manual, perda de telemetria,
falha de comunicação ou reboot observado cancelam em vez de retomar o Path.

O watchdog local é 250 ms sem comando válido. Freshness de aquisição/ACK no
host é 250 ms; lease do operador, 3 s. Esses valores não são medições da
latência sensor→inibição e tampouco limites de deslocamento após STOP.

## 8. Metodologia experimental

Na comparação em repouso foram realizadas cinco execuções de 60 s por modo,
após 10 s de aquecimento, em pares de ordem alternada. RUN, MuJoCo e
planejamento estavam desligados; IR livre. Mesmo host, firmware e fontes
centrais; mesma coleta a 1 Hz; USB exclusiva. Cada modo forneceu 30.000 ciclos,
sem lacunas de coleta. CPU inclui descendentes; memória usa PSS agregada.

Para cada ciclo: jitter = início−liberação prevista; execução = fim−início;
resposta = fim−liberação prevista; miss = conclusão após deadline de 10 ms.
Percentis agrupam os ciclos brutos, não médias de percentis por execução.
Máximo observado não é WCET. Não subtrair clocks ESP/Pi sem sincronização.

Separadamente, executou-se um ciclo físico por modo, com dois alvos próximos
aos fornecidos pelo usuário, escalas de planejamento 0,1 e sem garra. Cada passo
foi replanejado da medição. O critério autorizado aceitou erro ≤8° por junta
após nominal +1 s, com aborto após nominal +3 s se não atendido. Isso não mudou
o critério nativo de chegada estabilizada e não representa teste de precisão.

## 9. Resultados

| Repouso — 5×60 s por modo | A sequencial | B concorrente |
|---|---:|---:|
| Ciclos | 30.000 | 30.000 |
| Misses de 10 ms | 372 (1,240%) | 373 (1,243%) |
| Jitter p99 | 10,836 ms | 11,812 ms |
| CPU, mediana das médias dos runs | 8,51% de um núcleo | 38,06% de um núcleo |
| PSS, mediana das medianas dos runs | 82,99 MiB | 98,36 MiB |

Os cinco pares não mostraram vantagem consistente de deadline de B. Seu custo
de CPU foi maior em todos os pares. A execução interna mediana caiu de 0,308
para 0,163 ms, mas a serial deixou o escopo do ciclo: não se demonstrou menor
latência de atuação. Os quatro gráficos originais estão no
[painel offline](../experiments/ab-idle-5x60-2026-12-03/charts.html).

No ensaio físico, A completou a sequência em 24,147 s e B em 26,731 s, com
STOP confirmado. Os quatro endpoints foram aproximados, nenhum confirmado
como chegada exata. O maior erro terminal foi 7,769° no feedback mapeado.
Foram 2377 ciclos/3 misses em A e 2631/2 em B. **Não comparar os tempos como
ranking**: poses iniciais e planos de aproximação diferiram. Nenhuma pausa de
presença ocorreu nesses ciclos. Dados completos: [resultados físicos](../powered-path-results.md).

### 9.1. Atualização: Path nativo a 50% com partidas equivalentes (04/12/2026)

Após reproduzir o fluxo real da interface, foi concluído um par com preparação
pela Position 1, fora da janela medida. Mesmos três alvos da imagem, velocidade
e aceleração 50%, intervalo 1 s, simulação simultânea ligada. Partidas medidas
diferem no máximo 0,791° (gate 2° por junta). Ganhos e fontes centrais iguais.

| Métrica desse par | Sequencial | Concorrente |
|---|---:|---:|
| Duração da lista temporizada | 12,720 s | 12,897 s |
| Fração de misses de 10 ms | 79,456% | 98,158% |
| Jitter p99 | 38,881 ms | 49,661 ms |

Não houve confirmação nativa de chegada estabilizada. B não demonstrou vantagem
temporal neste par; uma única ordem não sustenta inferência estatística. Não
comparar diretamente essa carga aos resultados em repouso ou aos ciclos de
dois alvos com início diferente. O primeiro passo foi curto porque a preparação
já deixou o braço perto dele. [Dados e limitações completos](../browser-path-ab-50pct-results.md).
O anexo PDF original permanece uma fotografia dos resultados de 03/12, não
inclui automaticamente essa nova coleta.

## 10. Discussão, falhas e validade

A concorrência não é uma melhoria automática. Para este cenário em repouso,
os custos adicionais não produziram benefício de deadline demonstrado; atribuir
causas exatas exige perfilamento. SO, instrumentação, temperatura e carga de
fundo limitam generalizações. Nos ensaios em repouso, flags de throttling eram
zero e temperatura amostrada estava entre 60,861 e 65,731 °C.

O histórico preserva tentativa física interrompida por erro residual e rejeição
posterior de plano por colisão inicial modelada (`base_link`/`link2_1`), antes de
RUN. O usuário reposicionou o braço e os ciclos seguintes foram possíveis sem
desabilitar checagens. Colisão modelada não prova contato físico real.

A mudança do ombro entre modos é compatível com a queda sem torque informada
pelo usuário. Isso explica condições iniciais diferentes, mas não valida toda
a calibração. Faltam latência instrumental de inibição, Path repetido com
sensor físico, série completa de falhas/reconexão e precisão externa. A limpeza
IR-only foi compilada, mas não gravada: não atribuir aos dados um binário novo.

## 11. Conclusões e próximos passos

O sistema foi implantado na Pi preservando visualização, simulação, planejamento
e atuação. As duas variantes funcionam e há dados reproduzíveis em repouso e
validação física aproximada. A hipótese de vantagem temporal de B não foi
sustentada no cenário controlado medido. A arquitetura padrão foi restaurada.

Para fechar a entrega: identificar potência/driver, conferir a montagem,
preencher identificação acadêmica, validar sensor/falhas e ensaiar boot/hotspot.
Não aumentar ganhos/PWM ou retirar proteções para transformar aproximação em
chegada exata. Os pendentes são trabalho futuro, não resultados positivos.

## 12. Referências

- Fontes e diário do projeto: [registro técnico](../sem0544-projeto-final.md),
  [A](../sequential-reference.md), [B](../concurrent-reference.md),
  [instrumentação](../timing-measurements.md).
- Python Software Foundation. `asyncio`, `threading` e `multiprocessing`:
  <https://docs.python.org/3/library/concurrency.html>.
- Linux man-pages. `sched(7)`: <https://man7.org/linux/man-pages/man7/sched.7.html>.
- Espressif. Arduino-ESP32 LEDC e ADC:
  <https://docs.espressif.com/projects/arduino-esp32/en/latest/api/ledc.html>,
  <https://docs.espressif.com/projects/arduino-esp32/en/latest/api/adc.html>.
- MoveIt 2: <https://moveit.picknik.ai/humble/>. MuJoCo:
  <https://mujoco.readthedocs.io/>. SQLite WAL: <https://sqlite.org/wal.html>.

Conferir versões e adequar referências à norma solicitada antes da entrega;
estas páginas gerais não substituem os datasheets ainda não identificados.

## 13. Apêndices e reprodução

- [Tabelas técnicas](tabelas.md), [diagramas](diagramas.md),
  [anexo visual offline](anexo-tecnico.html) e [PDF](anexo-tecnico.pdf).
- [Slides/roteiro](apresentacao.md), [demonstração](demonstracao.md) e
  [manifesto de evidências](evidencias.json).
- Código: `espcontrol.ino`, `proximity_guard.h`, `platformio.ini`,
  `backend/`, `frontend/`, `moveit_bridge/`, `deploy/raspberry/`,
  perfil do robô e URDF do repositório. Não copiar segredos/chaves para apêndices.
- Preservar ZIPs brutos e hashes. A análise offline usa
  `backend/tools/analyze_comparison.py` conforme o protocolo registrado.
  Não executar coletores físicos para apenas reproduzir tabelas.
- Congelar commit final revisado e registrar separadamente a versão gravada na
  placa. O pacote atual não presume autorização para novo upload ou acionamento.
