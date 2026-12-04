# Tabelas técnicas — implementação real

Valores nominais, limites de timeout e resultados observados são categorias
distintas. A presença de um timeout não prova que todo o caminho termina nesse
tempo; bloqueios do driver/SO e comandos em voo continuam limitações.

## T1. Inventário e grau de confirmação

| Item | Informação registrada | Situação |
|---|---|---|
| Host | Raspberry Pi 4 Model B Rev 1.1, aproximadamente 1 GB; ~905 MiB utilizáveis no inventário | Identificado por diagnóstico; não usar a estimativa inicial de 2 GB |
| SO | Debian 13.8, ARM64; Python 3.13.5 nos ensaios | Identificado |
| Controle de baixo nível | ESP32-D0WDQ6, USB–UART CP2102 | Identificado no upload/USB |
| Juntas | Três servos modificados, eletrônica interna removida, acionamento externo e feedback por potenciômetro | Tipo confirmado; modelos/dados de placa pendentes |
| Drivers | Interface por IN1/IN2/EN por motor, compatível com o acionamento do firmware | Modelo, corrente, topologia e estado de saída sem alimentação a confirmar |
| Sensor | Módulo IR reflexivo Flying Fish, VCC/GND/OUT, alimentado a 3,3 V | Ligação/polaridade funcional informadas pelo usuário; não mede distância |
| Garra | Servo por GPIO21; comandos de abertura/fechamento | Modelo, tensão/corrente reais e carga pendentes |
| Potência | Alimentações de motores/garra separadas da lógica no diagrama funcional | Valores, proteções e ligação real devem ser conferidos; não inferir da foto |
| MoveIt | ROS 2 Humble em container ARM64, headless, bridge local 8081 | Implantado/validado |
| Simulação | MuJoCo; NumPy; modelo URDF/Xacro de acionamento direto | Implantado; parâmetros físicos não totalmente calibrados |
| Navegador | Cliente externo; Three.js/Chart.js locais com licenças | Implantado; não executa PID físico |

## T2. Pinagem da ESP32 nos fontes

| Função | Base `revbase` | Ombro `revlink1` | Terceira junta `relink2` |
|---|---:|---:|---:|
| IN1 do driver | GPIO23 | GPIO19 | GPIO25 |
| IN2 do driver | GPIO22 | GPIO18 | GPIO26 |
| EN / PWM do driver | GPIO17 | GPIO16 | GPIO27 |
| Entrada de feedback | GPIO32 | GPIO35 | GPIO34 |
| Canal LEDC, Arduino core 2 | 4 | 5 | 6 |

| Sinal adicional | Ligação/configuração |
|---|---|
| Sensor OUT | GPIO14, `INPUT_PULLDOWN`; LOW = presença, HIGH = livre |
| Sensor VCC / GND | 3V3 / GND da ESP32, conforme montagem informada |
| Garra | GPIO21, 50 Hz, pulsos configurados de 500–2500 µs |
| PWM dos motores | 1 kHz, 8 bits; saída assinada −255…255; mínimo não nulo 60 |
| ADC | 12 bits; sinais analógicos não podem exceder os limites elétricos da ESP32 |
| GPIO13 | Não utilizado pelo firmware atual |

O ADC de 12 bits não comprova que os potenciômetros foram calibrados. O esquema
é de interfaces: completar o circuito de potência a partir dos drivers reais.

## T3. Unidades, referências e controle

| Grandeza | Convenção/configuração |
|---|---|
| Posição estimada dos atuadores | 0°…270°, centro/zero CAD em 135° |
| Coordenadas do visualizador/MoveIt | Radianos no protocolo; graus no painel, nominalmente −135°…+135° |
| Conversão | `q_i = direction_i × radians(theta_i − 135)`; direção [1,−1,1] |
| Mapeamento ADC do perfil | ADC4095 → 0°, ADC0 → 270°; linear/provisório |
| Acoplamento | Matriz identidade, sem correia; coordenadas de acionamento direto |
| Filtro principal | Média móvel de 3 amostras; idade/timestamp considerados |
| Histerese de controle | Para dentro de 1°; reinício após erro >2° por 15 ciclos (~150 ms nominais) |
| Limites da referência | Velocidade/aceleração do perfil; planejamento usa escalas explícitas |
| PIDs usados nos ensaios | Arquivo físico persistente: Kp [16,18,16], Ki [0,1;0;0,1], Kd [0,02;0,02;0,02], conforme registro de implantação |
| Defaults não equivalem à configuração real | `config.py` tem valores de fallback; não apresentá-los como ganhos carregados sem conferir arquivo/manifesto |
| Chegada nativa | Erro final ≤2,5° e velocidade estimada ≤3°/s por 10 amostras novas |
| Aceitação do ensaio físico aproximado | Após nominal +1 s, erro ≤8° por junta; não altera o critério nativo nem comprova estabilização |

## T4. Tarefas, threads, processos e temporalidade

| Unidade real | Execução / ativação | T ou timeout nominal | Prazo/garantia | Sincronização e observações |
|---|---|---|---|---|
| Controle/PID do host | Tarefa `asyncio` no processo principal | T=10 ms | D candidato=10 ms; misses medidos | Mesmo PID/referência nos três modos; três motores calculados sequencialmente |
| Publicação de feedback | Tarefa `asyncio` | Espera nominal 50 ms | Não é deadline rígido de controle | Envio concorrente aos clientes; cliente lento tem timeout de 1 s |
| HTTP/WS e comandos | Corrotinas por requisição/conexão | Esporádico | Sem deadline global demonstrado | Event loop compartilhado com controle; não é processo isolado |
| Aquisição/transmissão A | Dono do ciclo sequencial | Uma etapa por ciclo | Incluídas no custo do ciclo | Read não bloqueante, parser e flush no mesmo dono |
| Leitura padrão | Thread de recepção | I/O, read timeout 50 ms | Freshness limita uso de dados | `RLock` para estado; parser compartilhado |
| Escrita padrão | Thread sob demanda | Evento `Condition` | Write timeout 150 ms | Slot do último comando; geração de STOP invalida antigos |
| Serial B | Processo `spawn` separado | Polling ocioso de 1 ms | Não é período/prazo garantido | Único dono físico da USB; pai mantém threads de ponte |
| IPC B | Filas e valores compartilhados | Pedido válido por 250 ms | Pode falhar/expirar | IDs, geração de STOP e mutex com aquisição limitada a 50 ms |
| SQLite | Thread no processo pai, ambos A/B | Evento/fila; lotes ≤100 | Registro não crítico | Fila 20.000; serialização JSON ainda ocorre no chamador |
| MuJoCo | `asyncio.to_thread()` | Passo nominal do ciclo quando ligado | Controle aguarda o resultado | Libera event loop, mas pode alongar o ciclo de controle |
| HTTP para MoveIt | Pool via `asyncio.to_thread()` | Sob demanda; planejamento até 30 s no proxy | Não integra garantia do PID | Planejador separado; não confundir plano com atuação |
| Bridge ROS | Thread de spin + `MultiThreadedExecutor` e `ThreadingHTTPServer` | Eventos/serviços | Quantidade de threads não fixada no projeto | Container não garante tempo real |
| Espera da garra | Worker de espera por confirmação | 1,5 s na serial | ACK não prova movimento mecânico concluído | `Lock` exclusivo da operação + `Event` de confirmação |
| Reconexão | Tarefa/worker no padrão/B; etapa em A | Intervalo nominal 2 s | Não rearma automaticamente | Idle de recepção 1 s; desconexão invalida estado |
| Sensor na ESP | Superloop, sem tarefa própria criada | LOW por iteração; HIGH a cada 20 ms | Latência física ainda não medida | Não há `delay(2000)` para liberar |
| Qualificação IR | Máquina de estados local | 2 s HIGH contínuo; validade 150 ms | Condição lógica, não medida de parada mecânica | Novo LOW reinicia espera; retomada requer RUN já ativo e handshake |
| Watchdog ESP | Superloop local | 250 ms sem CMD2 válido | Inibição elétrica; ainda sem captura instrumental | Independe do navegador/planejador |
| Parser ESP | Superloop local | 128 bytes por iteração; frame 96 bytes; timeout 50 ms | Trabalho limitado por iteração | Sem CRC de aplicação; valida campos/comandos |

### Prioridades efetivamente usadas

- Linux com escalonamento normal, sem SCHED_FIFO/SCHED_RR, afinidade fixa,
  `mlockall()` ou PREEMPT_RT configurados pelo projeto. SCHED_OTHER/afinidades são
  registrados nos ensaios; não substituir isso pela tabela de prioridades propostas.
- `asyncio` não oferece prioridade de tarefa configurada aqui. STOP tem precedência
  **lógica no protocolo/fila**, não uma prioridade de CPU especial.
- O Arduino-ESP32 usa FreeRTOS internamente. O projeto não cria tarefas próprias
  com `xTaskCreate()` nem configura prioridade/afinidade da `loopTask`.
- O PWM é produzido por periférico LEDC; não existe uma thread por motor.

## T5. Buffers e políticas de saturação

| Recurso | Limite | Política |
|---|---:|---|
| Último comando padrão/A | 1 slot | Mais recente substitui pendente; contar coalescência |
| RX por ciclo A | 2048 bytes / 64 linhas | Entrada parcial limitada; overflow invalida conexão |
| Buffer parcial A | 4096 bytes | Reconectar/inibir ao exceder |
| Buffer parcial do reader padrão | 512 bytes | Limpar e contar frame inválido |
| RX IPC B | 16 chunks de até 256 bytes | Descartar chunks sob saturação; contar; parser ressincroniza por linhas |
| TX / resposta / startup B | 1 / 2 / 1 slots | Expiração/IDs; erro em vez de fila ilimitada |
| Registro SQLite | 20.000 operações | Erro torna registro incompleto; não fingir amostragem integral |
| Monitor temporal | 6000 ciclos | Sobrescrever antigos e contar; coletor incremental detecta lacunas |

Mutexes Python comuns de threads não ganharam, por si só, um timeout geral.
O limite de 50 ms é do helper de valores compartilhados do transporte B.

## T6. Comunicação e significado das confirmações

| Interface | Formato/taxa | Significado e restrição |
|---|---|---|
| Cliente ↔ Pi | HTTP e WebSocket, porta 8000 | Cliente envia alvos/Path; backend calcula PWM |
| Pi ↔ MoveIt | HTTP local 127.0.0.1:8081 | Modelo/cena conferidos; rejeição de plano não é ignorada |
| Pi ↔ ESP | USB–UART CP2102, 115200 baud; linhas ASCII `\n` | Campos validados; sem CRC adicional da aplicação |
| `CMD2,id,m1,m2,m3` | Sob controle nominal 100 Hz quando ativo | Valores −255…255; ID ecoado identifica aceitação, não chegada |
| `FB2,seq,ms,a1,a2,a3,ack,p1,p2,p3,status` | ESP nominal 100 Hz | ADC, PWM aplicado e ACK separados; clock ESP não subtraído diretamente do host |
| `IR1,state,latched,-1,age_ms,clear_remaining_ms` | Junto à telemetria | 0 desconhecido, 1 livre qualificado, 2 presença/espera; −1 é placeholder sem distância |
| `STOP` | Evento | Zera comandos e desarma acionamento; não retém mecanicamente o braço |
| `REARM` | RUN inicial ou retomada de pausa válida | Libera latch somente com leitura válida/livre; não recupera PWM antigo |
| `SERVO,0/1` | Evento e resposta | 0 abre 140°, 1 fecha 65°; confirmação do comando, não sensor de chegada da garra |
| Lease do operador | Heartbeats; expiração 3 s | Perda do operador cancela execução; não é o watchdog ESP de 250 ms |

## T7. Resultados e estado de evidência

| Requisito/evidência | Resultado disponível | Limitação |
|---|---|---|
| Repouso A/B | 5×60 s/modo; 30.000 ciclos/modo; dados brutos e gráficos | Um único cenário; custo de instrumentação/fundo do SO |
| Prazos perdidos A/B em repouso | 372/373; 1,240%/1,243% | Contam ciclos concluídos; não WCET garantido |
| CPU agregada A/B | 8,51%/38,06% de um núcleo | Mediana das médias por execução; inclui descendentes |
| PSS A/B | 82,99/98,36 MiB | Mediana das medianas; diferente de RSS somado |
| Path físico | Um ciclo de dois alvos por modo; STOP confirmado | Até 8° de aproximação; início diferente; sem ranking de tempo |
| Erro terminal máximo observado nesses quatro passos | 7,769° no mapeamento usado | Não aferido externamente; nenhuma chegada exata confirmada |
| Sensor/retomada | Implementado; testes de software e confirmação funcional do usuário | Pausa física de Path infinito e latência instrumental ainda pendentes |
| Queda sem torque | Confirmada pelo usuário e aceita no protótipo/área livre | Não declarar imobilização mecânica por STOP |
| Falhas/reboot/hotspot | Mecanismos implementados, serviços implantados | Roteiro completo da demonstração/falhas ainda precisa de evidência |

## T8. Pendências de preenchimento — não inventar

| Campo | Quem/como confirmar |
|---|---|
| Autor completo, identificação acadêmica e docente | Operador/enunciado original |
| Modelos de motores, drivers, fonte e garra | Fotos das etiquetas/datasheets reais |
| Tensões, correntes, fusíveis/proteções e bitolas | Inspeção/medição do circuito desenergizado quando aplicável |
| Potenciômetros/ADC calibrados | Aferição independente de ângulo e extremos reais |
| Binário/versão final gravada | Registrar upload autorizado e identidade; não presumir após mudar fontes |
| Latência detector → inibição | Captura externa do OUT e saídas de acionamento, com método/incerteza |
| Retomada do Path repetido após presença | Ensaio supervisionado documentado, sem colocar a mão na trajetória |
