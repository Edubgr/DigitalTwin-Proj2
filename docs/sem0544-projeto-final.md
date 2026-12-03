# SEM0544 — Plano e diário do projeto final

## 1. Identificação e regras deste registro

- Disciplina: Sistemas Embarcados — SEM0544, SEM/EESC/USP, 2026.
- Referência: **Roteiro Entrega Final - SEM0544 2o 2026.pdf**, texto fornecido pelo usuário, quatro páginas.
- Início deste registro: **03/12/2026**.
- Estado: **planejamento; nenhuma migração para Raspberry Pi ou integração do ultrassônico realizada**.
- Objetivo deste arquivo: reunir plano, decisões, alterações, metodologia e evidências para o relatório e os slides.
- Atualizar este arquivo em cada etapa deste trabalho. Distinguir sempre proposta,
  implementação e resultado medido. Não registrar metas como resultados obtidos.
- Textos da interface e mensagens exibidas ao operador permanecem em inglês.
- Não alterar ou descartar trabalho anterior para criar a versão sequencial.
  Registrar revisões Git e preservar configurações de cada ensaio.

## 2. Objetivo e escopo

Construir um controlador embarcado do robô em Raspberry Pi, ligado por USB/serial
à ESP32, acessível por navegador ao conectar-se ao ponto de acesso Wi-Fi da Pi.
Acrescentar detecção ultrassônica de proximidade com inibição local da atuação
na ESP32. Implementar duas organizações comparáveis do processamento na Pi:
uma referência sequencial e uma concorrente/paralela em Linux soft real-time.

Ordem de execução solicitada:
1. Colocar o sistema na Pi e acessá-lo pelo Wi-Fi próprio.
2. Integrar e caracterizar o ultrassônico.
3. Construir e comparar versões sequencial e concorrente/paralela.

O desenho da comparação será definido desde o início, mas não anteciparemos uma
reescrita completa antes de comprovar o funcionamento básico na Pi.

### Comportamento esperado

- Operador conecta celular/notebook à rede da Pi e abre uma URL local.
- Dashboard, visualizador, Path e suas funções disponíveis operam no navegador.
- A Pi envia comandos à ESP32 e recebe posições e estados.
- Presença na zona configurada inibe novos comandos de movimento localmente.
- Rede, interface, registro e simulação não podem contornar a inibição da ESP32.
- Uma interrupção não pode reiniciar silenciosamente o Path, sua repetição ou o robô.
- O sistema permite medir como a organização do software afeta os tempos reais.

### Limites de escopo

- Não prometer hard real-time no Linux comum.
- Não prometer navegação sem internet até remover e testar dependências externas.
- Um ultrassônico não é um dispositivo de segurança certificado nem garante
  detecção de toda pessoa/objeto. Manter parada de emergência e distâncias físicas.
- Não considerar PWM zero sinônimo de parada mecânica ou de posição segura.
- Operação sem computador externo é a meta; usar planejamento remoto será apenas
  uma contingência explicitamente documentada, não a conclusão da migração completa.

## 3. Situação do código verificada no início

| Elemento | Evidência no repositório | Consequência para o trabalho |
|---|---|---|
| Backend web | FastAPI/Uvicorn, WebSocket, `backend/main.py` | Servir HTML/API pela interface de rede da Pi |
| Controle | PID/referências em Python; período configurado de 10 ms | Medir período real, execução e atrasos no Linux |
| ESP32 | `espcontrol.ino`: três canais IN1/IN2/EN, leitura de três potenciômetros e um servo de garra | Confirmar montagem real antes de modificar firmware ou diagrama |
| Serial | 115200 baud; CMD2, FB2, ACK e STOP | Usar dispositivo Linux estável e preservar watchdog |
| Temporização | FB2 nominal a cada 10 ms, timeout de comandos de 250 ms | Valores configurados, ainda não medições na Pi |
| Porta padrão | `SERIAL_PORT` configurável; padrão atual COM7 | Preferir `/dev/serial/by-id/...` e permissões do serviço |
| Dinâmica | MuJoCo, NumPy, Xacro; inicialização integrada ao backend | Verificar wheels/versões ARM64 e modo degradado explícito |
| Planejamento | MoveIt 2 Humble via serviço HTTP/Docker | Verificar arquitetura da imagem fixada por digest e consumo de recursos |
| Navegador | Chart.js e Three.js referenciados por CDN em `frontend/urdf.html` | Empacotar dependências locais antes da demonstração offline |
| Concorrência atual | asyncio, threads de serial e trabalho em threads | Não chamar o software atual de versão puramente sequencial |
| Funções existentes | Path, repetição, pausa entre etapas, sliders e persistência no navegador | Preservar funções; configurações locais pertencem ao navegador/origem |

**Pendência crítica de hardware:** o usuário descreveu servos centrados nas juntas,
mas o firmware disponível controla motores DC por PWM e direção, com ADC de posição.
Confirmar modelo dos atuadores, drivers, conexões e origem da realimentação.
Se forem servos posicionais convencionais, definir pulsos/driver apropriados e
evitar assumir que o PID/PWM atual é compatível. A faixa configurada de 270°
não comprova o curso físico. Não energizar movimentos para resolver essa dúvida.

## 4. Arquitetura proposta

```text
Celular/notebook — navegador
           │ Wi-Fi local: HTTP + WebSocket
           ▼
Raspberry Pi — Linux 64 bits
  Interface/API e coordenação
  Controle/referências e comunicação serial
  Registro e instrumentação
  MuJoCo / MoveIt, se validados localmente
           │ USB serial, com identidade estável
           ▼
ESP32 — aquisição, atuação, watchdog e intertravamento local
      ├── realimentação das juntas
      ├── ultrassônico, com captura não bloqueante e timeout
      └── drivers/servos e garra, conforme montagem confirmada
```

O navegador não é parte do laço de controle. Queda de rede não pode deixar um
comando indefinido em execução. Preservar as regras de proprietário, heartbeat,
STOP, validade de telemetria e watchdog; testar seus efeitos na versão embarcada.

### 4.1 Raspberry Pi e Wi-Fi

1. Identificar modelo, RAM, fonte, armazenamento e refrigeração disponíveis.
2. Escolher Linux **64 bits** após testar compatibilidade: Raspberry Pi OS Lite
   ou Ubuntu Server, conforme suporte real do hardware e de ROS/MoveIt.
3. Verificar dependências Python e arquitetura das imagens; não copiar a `.venv`
   do Windows para a Pi nem assumir que o digest Docker atual suporta ARM64.
4. Colocar recursos web externos em arquivos locais e testar com acesso à internet
   fisicamente indisponível e cache do navegador limpo.
5. Configurar AP com senha WPA2/WPA3 conforme suporte, DHCP e IP fixo da Pi na
   rede local; endereço candidato: `192.168.50.1`, sujeito a conflito de sub-rede.
6. Expor aplicação na interface da rede local, usando um único worker de controle.
   Serviço `systemd`, usuário sem privilégios administrativos e acesso à serial;
   produção sem `--reload`. Inicialização nunca habilita RUN automaticamente.
7. Usar URL com IP como acesso garantido; nome mDNS pode ser conveniência.
   Portal cativo, HTTPS e roteamento para a internet ficam fora do primeiro marco.
8. Restringir acesso à rede de demonstração; não expor controle na internet.
   Avaliar autenticação de aplicação antes de compartilhar a rede com terceiros.
9. Documentar IP, SSID, serviços, portas, dependências, inicialização e recuperação.
   Não colocar senhas no Git ou nos resultados públicos.

**Critérios de aceite:** após reiniciar a Pi, conectar-se ao AP, abrir dashboard e
visualizador sem internet, verificar telemetria, controle e STOP supervisionados;
testar desconexão/reconexão USB e Wi-Fi sem reinício automático de movimento.
Validar MuJoCo e planejamento local separadamente, com CPU, RAM e temperatura.
Se alguma função não funcionar, registrar claramente o modo disponível e a pendência.

### 4.2 Ultrassônico na ESP32

- Escolher sensor/modelo, alcance, campo de visão, posição e fixação antes dos pinos.
- Se for HC-SR04 com ECHO de 5 V, prever divisor/conversão de nível para GPIO 3,3 V.
  Conferir datasheet e compatibilidade também do TRIG. Não alimentar atuadores pela Pi.
- Conferir pinos livres, pinos de boot, alimentação, GND e interferência da atuação.
- Usar captura de bordas, periférico apropriado ou máquina de estados com timeout;
  evitar `pulseIn()` bloqueante no caminho que atende controle, serial e watchdog.
- Estados propostos: `clear`, `presence`, `unknown`; definir limiar e histerese
  com ensaios. Não acrescentar filtros longos sem contabilizar sua latência.
- Ausência de eco não prova área livre nem distingue, sozinha, alvo distante de
  falha elétrica. Definir política conservadora para dados desconhecidos/expirados
  e documentar suas possíveis paradas indevidas.
- Inibir atuação dentro da própria ESP32. Comandos CMD2 recebidos enquanto
  bloqueado não podem reativar motores. Aplicar a regra também aos comandos da garra.
- Reportar distância, validade, estado, timestamp/idade e evento de inibição em uma
  extensão versionada do protocolo, sem quebrar silenciosamente FB2.
- Ao detectar presença, cancelar execução/Path no backend. Após liberar a área,
  exigir nova ação explícita de RUN; não retomar a sequência anterior. Não é necessário
  recuperar o antigo sistema genérico de fault para implementar esse intertravamento.
- **Definir a ação física segura com o hardware confirmado:** corte de torque pode
  deixar o braço cair; manter posição exige torque e também pode ser inadequado.
  O comportamento da garra segurando carga precisa de decisão própria.

**Critérios de aceite:** alvo de ensaio não humano interrompe comandos; novos comandos
não ultrapassam o intertravamento; falha/atraso de sensor é tratado conforme política;
rede e carga de CPU não impedem a reação local; nenhuma retomada automática.
Medir resposta elétrica e movimento mecânico separadamente.

## 5. Versões para a comparação acadêmica

### Decisão proposta: Linux soft real-time na Pi

Preservar o mesmo firmware ESP32 e a mesma política local de sensor/watchdog nas
duas versões. Comparar a organização do processamento na Pi. FreeRTOS na ESP32
é uma alternativa futura, não uma segunda reestruturação obrigatória neste plano.

### A — Referência sequencial funcional

Construir um worker com ciclo único que serializa as funções comparáveis:
aquisição/parsing de dados disponíveis, atualização do controle, envio, preparação
de telemetria e processamento/registro definidos no experimento. Usar operações
limitadas por timeout e a mesma lógica de controle da versão B.

Servidor HTTP, navegador e firmware continuam sendo entidades externas; isso não
faz da referência um sistema inteiro puramente sequencial. Explicitar o escopo do
superloop e as limitações de callbacks/buffers do SO. Não classificar o `asyncio`
atual, com seus workers, como a referência sequencial sem adaptação e evidência.

### B — Versão concorrente/paralela

Separar o worker crítico, servidor e gravação em processos. Processos permitem
paralelismo entre núcleos para trabalho Python com CPU, sem depender de threads
para superar o GIL. Threads continuam possíveis para I/O quando justificadas.
MuJoCo/MoveIt permanecem fora da região crítica e com carga idêntica entre ensaios.

| Unidade proposta | Ativação / T e D candidatos | Prioridade relativa | Dados e sincronização |
|---|---|---|---|
| Controle e serial, único proprietário da porta | ciclo T=10 ms, D=10 ms | maior entre processos da aplicação | snapshot de sensores; caixa de último alvo; canal prioritário para STOP |
| API/WebSocket | requisições e telemetria T=50 ms; D candidato 100 ms para publicação | normal | snapshots imutáveis ou cópia protegida; nunca escreve diretamente na serial |
| Registro/instrumentação | lotes; prazo não crítico | menor | fila limitada, contador de descartes, escrita fora do controle |
| Planejador/simulador | demanda ou passo definido; orçamento a medir | fora do ciclo crítico | solicitações/resultados versionados; não segurar mutex do controle |
| Sensor/intertravamento ESP32 | aquisição periódica e eventos de captura | precedência local sobre comandos | estado atômico/fila apropriada se houver tarefas; watchdog preservado |

Detalhar posteriormente o diagrama real com períodos, prioridades efetivamente
usadas e afinidade. Não dar prioridade elevada a um processo que faz HTTP,
gravação em disco ou processamento não limitado.

### Estratégia soft real-time

- Clock monotônico, deadlines absolutos e política de não executar catch-up ilimitado.
- Filas limitadas e política explícita: último comando válido vence; STOP não pode
  ficar atrás de uma fila de alvos. Registrar descartes de telemetria/log.
- Único proprietário da serial e do estado de controle; sem dois PIDs concorrentes
  disputando o mesmo atuador. Minimizar seções críticas e cópias grandes.
- Começar com escalonamento padrão e medir. Avaliar afinidade em núcleo dedicado
  e, se necessário, SCHED_FIFO/SCHED_RR com privilégios mínimos, limites e recuperação.
- `mlockall()` e PREEMPT_RT só serão adicionados se necessários e validados; não
  são requisitos cumulativos da rubrica. Afinidade/prioridade não garantem deadlines.
- Não alterar prioridade/afinidade entre A e B silenciosamente: se usadas, manter
  equivalência ou apresentar ensaio separado que isole seus efeitos.

## 6. Requisitos temporais candidatos e instrumentação

**Valores abaixo são metas iniciais; revisar após identificar hardware/sensor.**

| Requisito | Meta candidata | Medição |
|---|---|---|
| Controle na Pi | T=10 ms, D=10 ms | timestamps monotônicos de liberação, início, fim e escrita serial |
| Telemetria da ESP32 | nominal 10 ms | sequência, tempo do dispositivo e recepção; medir perdas/idade |
| Atualização web | nominal 50 ms | publicação/recepção e taxa efetiva; não é deadline de controle |
| Aquisição ultrassônica | T candidato 60 ms, timeout de eco candidato 25 ms | GPIO TRIG/ECHO e timestamps; confirmar datasheet |
| Obstáculo detectável até inibição elétrica | meta candidata ≤100 ms | analisador lógico, marcador de detecção e saída/enable da atuação |
| Watchdog sem comandos | preservar configuração de 250 ms até revisão justificada | interrupção controlada do host e captura de saída |
| Parada mecânica | medir tempo e distância; ainda sem meta aprovada | vídeo/instrumentação de posição e velocidade |

O orçamento de detecção inclui a espera até o próximo disparo, eco, timeout,
decisão e inibição; medir só a ISR não mede resposta a uma aproximação.
Para tempo desde a entrada física na zona, usar referência externa observável
(por exemplo barreira óptica) ou método de vídeo com resolução/incerteza declarada.
Ultrassom tem limitações de alcance/ângulo/superfície; registrar essas condições.

Registrar por ciclo: versão/revisão, índice, deadline previsto, início e fim,
período real, tempo de execução, ACK, sequência/idade de amostra, estado do sensor
e descartes. Registrar também CPU, RAM, temperatura e throttling da Pi.

Definir antes da coleta:
- jitter de liberação = início observado − instante de liberação previsto;
- período observado = início atual − início anterior;
- deadline perdido = conclusão após o deadline daquele ciclo;
- latências de aquisição, comunicação e atuação, com seus eventos de origem/destino.

Não subtrair timestamps absolutos de clocks diferentes (ESP32, Pi e navegador)
sem sincronização/estimativa de offset e incerteza. Para caminhos entre dispositivos,
preferir sinais capturados por um único analisador. Reportar máximo observado,
não chamá-lo de WCET garantido. Instrumentação não pode dominar o tempo medido.

## 7. Metodologia experimental proposta

1. Congelar hardware, ganhos, limites, filtro, trajetória, payload, sensor e versões.
2. Usar as mesmas funcionalidades e volume de dados em A e B. Variar apenas a
   arquitetura, ou declarar fatores adicionais em ensaios separados.
3. Executar cenários: repouso; Path fixo; Path + navegador; Path + registros;
   carga adicional controlada. MuJoCo/MoveIt devem ter a mesma condição em A e B.
4. Coletar, inicialmente, 5 execuções de 60 s por cenário e versão, com aquecimento
   e ordem alternada. Ajustar duração de forma justificada ao tempo disponível.
5. Fazer, inicialmente, 30 eventos de obstáculo por versão, com alvo seguro,
   posição documentada e fases variadas em relação à aquisição. Usar bancada e
   velocidades seguras; não colocar pessoas na área de movimento para ensaiar.
6. Testar separadamente perda de Wi-Fi, USB e falha/expiração de sensor.
7. Apresentar mediana, p95, p99, máximo observado, deadlines perdidos, perdas e
   duração/número de amostras. Usar gráficos de série temporal e distribuição.
8. Discutir causas: bloqueio de I/O, competição de CPU, fila, temperatura, SO e
   diferenças entre movimento nominal e real. Registrar também resultados negativos.

**Não há obrigação de a versão B ganhar em todas as métricas.** Se a parada local
da ESP32 tiver latência semelhante nas duas versões, isso evidencia isolamento
do host; comparar também o jitter, perdas e responsividade da Pi. A versão A não
deve ser artificialmente prejudicada nem ter watchdog/proteções desativados.

Resultados brutos devem ficar em diretório de ensaio identificado, com manifesto
de comandos, configurações, revisão e análise reproduzível. Evitar dados grandes
ou senhas no Git; este documento aponta para os artefatos finais reais.

## 8. Etapas e critérios de conclusão

| Etapa | Entrega | Estado |
|---|---|---|
| P0 — Planejamento | Este registro, pendências, arquitetura e metodologia iniciais | Concluído como proposta, não implementação |
| P1 — Inventário | Modelo da Pi, SO, atuadores, sensor e montagem confirmados | Pendente |
| P2 — Portabilidade | Dependências ARM64, recursos web offline, backend e serial na Pi | Pendente |
| P3 — Implantação | AP, DHCP/IP, serviço automático, permissões e ensaios de rede/reboot | Pendente |
| P4 — Sensor | Elétrica, aquisição não bloqueante, inibição, protocolo e ensaios locais | Pendente |
| P5 — Referência A | Superloop funcional com escopo delimitado e instrumentação | Pendente |
| P6 — Versão B | Processos/IPC, estratégia soft real-time e diagramas reais | Pendente |
| P7 — Comparação | Ensaios reproduzíveis, CSV/logs, tabelas, gráficos e discussão | Pendente |
| P8 — Entrega | Diagrama final, relatório, slides, código reproduzível e roteiro ao vivo | Pendente |

## 9. Correspondência com a rubrica

| Critério | Pontos | Evidência a produzir |
|---|---:|---|
| Problema e escopo | 0,50 | Objetivo, entradas/saídas e lista implementado × proposto |
| Hardware e diagrama | 1,00 | Esquema final real, fontes, GND, interfaces, pinos e proteção de níveis |
| Arquiteturas A/B | 1,00 | Fluxogramas e tabela de unidades, T/D, prioridades e dependências |
| Linux/RTOS e sincronização | 1,00 | Estratégia efetivamente aplicada, IPC e justificativas de escalonamento |
| Comunicação | 0,75 | USB/serial, Wi-Fi, HTTP/WS, formatos, taxas, buffers e falhas |
| Temporalidade/instrumentação | 1,00 | Metas, definição de eventos, método, precisão e logs |
| Comparação quantitativa | 1,50 | Dados brutos, gráficos/tabelas A/B e interpretação |
| Demonstração ao vivo | 1,50 | Boot, navegador, aquisição, atuação, sensor, STOP e diagnóstico |
| Slides e domínio | 0,75 | Diagramas e resultados; explicação de prioridades, IPC e limites |
| Relatório/código | 1,00 | Texto analisado, referências e apêndices com fontes/configuração completos |

Relatório seguirá os 13 itens sugeridos no roteiro: introdução; sistema; hardware;
software; A; B/soft real-time; comunicação; metodologia; resultados; discussão;
conclusões; referências; apêndices. No texto principal, apenas trechos essenciais
comentados. Incluir nos apêndices os arquivos necessários para reproduzir a versão
final, com a revisão e instruções, incluindo firmware, Python, JS/HTML e configuração.

## 10. Pendências para iniciar a implantação

### Inventário confirmado pelo usuário

- Raspberry Pi com **2 GB de RAM**; modelo ainda não informado.
- Já existe um sistema operacional instalado; distribuição, versão, arquitetura
  e disponibilidade de acesso SSH ainda não identificadas.
- Atuadores das juntas são **servos modificados**. A modificação exata e a
  ligação da realimentação/driver ainda precisam ser confirmadas. Não assumir
  que são servos posicionais convencionais nem servos de rotação contínua.

Com 2 GB, a primeira implantação será proposta sem desktop/RViz na Pi:
backend/API, serial e dashboard como primeiro marco. O navegador roda no dispositivo
do operador. Medir memória disponível, swap, CPU e temperatura antes de habilitar
MuJoCo e MoveIt juntos. Não declarar o sistema completo migrado enquanto essas
funções não forem validadas. Planejamento remoto pode ser uma contingência
documentada; não atende sozinho à meta de operação totalmente autônoma.

1. Qual Raspberry Pi, RAM e fonte estão disponíveis? Já há SO/cartão preparado?
2. Confirmar acesso SSH/console e se a Pi terá internet durante a instalação.
3. Identificar os atuadores das três juntas e drivers por modelo/foto/datasheet;
   confirmar como a ESP32 está ligada e como mede posição.
4. Identificar ultrassônico disponível e ponto de instalação desejado.
5. Confirmar se a demonstração exige MuJoCo e MoveIt locais, além do dashboard;
   a meta atual é preservar o sistema completo, sujeita à validação de recursos.
6. Confirmar data de entrega, equipe e instrumentos disponíveis para medições.

## 11. Diário de progresso

### 03/12/2026 — Planejamento inicial

- Solicitação: migrar para Pi/AP Wi-Fi, adicionar sensor de proximidade e explorar
  paralelismo conforme a rubrica; documentar o progresso em Markdown.
- Inspeção: `requirements.txt`, `Dockerfile`, `backend/config.py`, `espcontrol.ino`,
  dependências externas do HTML e situação Git.
- Achados: serial configurável; watchdog existente; atuação atual descrita na seção
  3; necessidade de validar ARM64 e eliminar CDN para funcionamento offline.
- Decisões propostas: inibição local na ESP32; Linux soft real-time na Pi como
  caminho principal para A/B; mesmo firmware e lógica de controle na comparação.
- Alteração desta etapa: criação deste arquivo. Nenhum firmware gravado, serviço
  instalado, rede alterada ou movimento físico comandado.
- Validação: inspeção estática e alinhamento com o roteiro fornecido. Não há
  medições na Pi nem evidência experimental do sensor nesta etapa.
- Próximo passo: responder ao inventário da seção 10 e executar P1/P2.

### 03/12/2026 — Atualização do inventário

- Usuário confirmou sistema já instalado, 2 GB de RAM e servos modificados nas juntas.
- Orientação inicial: preservar o SO existente até identificá-lo; priorizar serviço
  headless e controlar consumo de memória. Não instalar Docker/ROS nem substituir
  o SO antes da verificação de compatibilidade e recursos.
- Pendências: modelo da Pi, SO/arquitetura, acesso SSH e tipo de modificação dos servos.
- Mudança realizada: documentação apenas; nenhuma configuração da Pi foi alterada.

### Modelo para as próximas entradas

```text
Data e etapa:
Objetivo:
Hardware/SO/revisão utilizados:
Arquivos e configurações alterados:
Decisão e justificativa:
Procedimento/comandos (sem segredos):
Teste realizado e condição de segurança:
Resultado medido e incerteza:
Artefatos/logs/gráficos:
Limitações/pendências:
Próximo passo:
```
