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

### 4.2 Sensor de presença na ESP32

**Atualização de requisito (03/12/2026):** sensor atual é infravermelho Flying Fish,
3,3 V, OUT GPIO14. Por solicitação explícita do usuário, presença pausa o movimento;
após 2 s contínuos livre, uma execução já ativa retoma automaticamente. STOP manual
e falhas cancelam; não há retomada após reboot ou perda de comunicação. O plano
ultrassônico abaixo permanece como referência da alternativa anterior.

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
- Ao detectar presença infravermelha, pausar execução/Path no backend. Liberar
  somente após 2 s contínuos livre qualificados na ESP32 e handshake de rearmamento.
  Preservar progresso/referência sem avançar o relógio da trajetória durante pausa.
  STOP manual, dados inválidos e falhas de comunicação cancelam a retomada.
- **Definir a ação física segura com o hardware confirmado:** corte de torque pode
  deixar o braço cair; manter posição exige torque e também pode ser inadequado.
  O comportamento da garra segurando carga precisa de decisão própria.

**Critérios de aceite:** alvo de ensaio não humano interrompe comandos; novos comandos
não ultrapassam o intertravamento; falha/atraso de sensor é tratado conforme política;
rede e carga de CPU não impedem a reação local; retomada automática somente de
execução pausada por presença, após 2 s livre; nunca após STOP/falha.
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

**Implementação atual (03/12/2026):** adotada variante concorrente com transporte
USB em processo exclusivo e controle/API/parser no processo pai. Há IPC limitado,
timestamps de recepção no processo de transporte e STOP prioritário. A separação
de controle/API/registro em três processos, descrita abaixo como proposta inicial,
**não foi implementada**. O diagrama real está em `docs/concurrent-reference.md`.
Comparar a variante real com A e explicitar essa revisão de escopo no relatório.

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
| Aquisição infravermelha | LOW verificado por iteração; HIGH amostrado a cada 20 ms | GPIO OUT; medir latência local com referência externa |
| Qualificação para retomada IR | 2 s contínuos HIGH, além do ACK de rearmamento | countdown local e evento de retomada; não usar para suavizar a detecção LOW |
| Obstáculo detectável até inibição elétrica | meta candidata ≤100 ms | analisador lógico, marcador de detecção e saída/enable da atuação |
| Watchdog sem comandos | preservar configuração de 250 ms até revisão justificada | interrupção controlada do host e captura de saída |
| Parada mecânica | medir tempo e distância; ainda sem meta aprovada | vídeo/instrumentação de posição e velocidade |

O orçamento de detecção inclui resposta física do módulo, amostragem,
decisão e inibição; medir só a leitura GPIO não mede resposta a uma aproximação.
Para tempo desde a entrada física na zona, usar referência externa observável
(por exemplo barreira óptica) ou método de vídeo com resolução/incerteza declarada.
Infravermelho reflexivo tem limitações de alcance/ângulo/superfície e luz ambiente;
registrar essas condições. O módulo digital não mede distância.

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
| P1 — Inventário | Modelo da Pi, SO, atuadores, sensor e montagem confirmados | Pi 4 (~1 GB), Debian ARM64, servos modificados e IR GPIO14 identificados; esquema funcional documentado, potência/modelos de drivers pendentes |
| P2 — Portabilidade | Dependências ARM64, recursos web offline, backend e serial na Pi | Implantado: MuJoCo, MoveIt headless, recursos offline e serial; ver diário |
| P3 — Implantação | AP, DHCP/IP, serviço automático, permissões e ensaios de rede/reboot | Serviços ativos; AP testado, persistência/recuperação do hotspot ainda pendentes |
| P4 — Sensor | Elétrica, aquisição não bloqueante, inibição, protocolo e ensaios locais | IR integrado; pausa/retomada 2 s e correção de Path instaladas; reteste físico do Path repetido e caracterização pendentes |
| P5 — Referência A | Superloop funcional com escopo delimitado e instrumentação | Implementado; SIL, bancada e um ciclo físico aproximado concluídos; precisão/estabilização pendentes |
| P6 — Versão B | Processos/IPC, estratégia soft real-time e diagramas reais | Variante de transporte em processo implementada; SIL, bancada e um ciclo físico aproximado concluídos; controle/API/registro não isolados conforme proposta inicial |
| P7 — Comparação | Ensaios reproduzíveis, CSV/logs, tabelas, gráficos e discussão | A/B em repouso concluída: 5×60 s/modo, dados e gráficos; carga equivalente/Path/obstáculo físicos pendentes |
| P8 — Entrega | Diagrama final, relatório, slides, código reproduzível e roteiro ao vivo | Pacote técnico em docs/entrega-sem0544: relatório-base, 8 SVGs/Mermaid, tabelas, anexo HTML/PDF e roteiros; revisão acadêmica, potência real e ensaios finais pendentes |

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

- Raspberry Pi **4 com 2 GB de RAM**, modelo confirmado pelo usuário.
- Já existe um sistema operacional instalado; distribuição, versão, arquitetura
  e disponibilidade de acesso SSH ainda não identificadas.
- Atuadores das juntas são **servos modificados com a placa eletrônica interna
  removida**, confirmado pelo usuário. Isso é coerente com controle externo
  de motor/posição; registrar ainda modelo, driver e esquema elétrico final.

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

### 03/12/2026 — Preparação da implantação na Pi 4/2 GB

- Baseline salvo anteriormente: commit `a324e23`, **Trabalho final**, antes desta implementação.
- Usuário confirmou Raspberry Pi 4/2 GB e remoção da placa interna dos servos.
- Criados em `deploy/raspberry/`: diagnóstico somente leitura em Python padrão,
  script de execução com um worker e sem reload, exemplo de ambiente, unidade
  systemd e instruções de preparação/recuperação. Nenhum deles habilita RUN.
- Não foi criado instalador automático: SO/arquitetura/permissões ainda precisam
  ser identificados; não houve alteração de rede, firmware ou movimento físico.
- Diagnóstico informa modelo, SO, arquitetura, Python, memória, disco, temperatura,
  dispositivos por identidade USB e versões das dependências, sem abrir a serial.
- Validação no computador de desenvolvimento: 3 testes Python passaram; Ruff passou.
  Tentativa de verificar sintaxe Bash por contêiner não executou porque Docker
  Desktop/daemon não estava disponível. Execução Linux/systemd/ARM64 permanece pendente.
- Limitações: bibliotecas CDN ainda não foram empacotadas; MuJoCo/MoveIt não foram
  testados na Pi; hotspot ainda não configurado. Não considerar P2/P3 concluídas.
- Próximo passo na Pi: executar `python3 deploy/raspberry/preflight.py` na cópia
  do projeto e revisar a saída antes de instalar dependências ou serviço.

### 03/12/2026 — Tentativa de acesso pela rede USB

- Windows detectou `Raspberry Pi USB Remote NDIS Network Device`, interface
  `Ethernet 2`, ativa, índice 69. Endereço recebido pelo computador: `10.12.194.8/28`;
  gateway/servidor DHCP informado: `10.12.194.1`.
- Tentativas de TCP/22 para `10.12.194.1`, inclusive vinculando a origem à
  interface USB, não obtiveram conexão. Vizinho ARP apareceu como incompleto.
  Resolução de `raspberrypi.local` não produziu resultado antes do timeout do comando.
- Não houve login SSH, identificação do SO, alteração de IP/rede ou instalação.
  A interface enumerada não comprova que o Linux terminou o boot ou que SSH está ativo.
- Próximo passo: conferir alimentação/boot, endereço real com `hostname -I`,
  estado do serviço SSH e usuário disponível no console local da Pi.

### 03/12/2026 — Nova tentativa de acesso USB

- A pedido do usuário, repetida a verificação de dispositivos e interfaces locais.
- Nesta tentativa, a interface Raspberry Pi/RNDIS não está presente entre os
  adaptadores nem nos dispositivos conectados. TCP/22 no endereço anterior
  `10.12.194.1` também expirou.
- Nenhum login ou mudança de configuração. Conferir reconexão USB de dados,
  alimentação/boot, ou informar um novo endereço caso a conexão tenha mudado para Wi-Fi.

### 03/12/2026 — USB restabelecido, SSH recusado

- Interface RNDIS reapareceu ativa como `Ethernet 3`, índice 70; computador
  recebeu `10.12.194.11/28`, gateway `10.12.194.1`.
- TCP/22 para `10.12.194.1` retornou conexão ativamente recusada, em vez de timeout.
  A conexão USB voltou, mas não há sessão SSH disponível nessa porta neste momento.
- Sem login ou alteração. Próximo passo: verificar/iniciar o serviço SSH no console
  da Pi e confirmar o nome de usuário para a primeira autenticação.

### 03/12/2026 — Preparação do SSH pelo cartão SD

- Cartão identificado no Windows como disco USB de aproximadamente 16 GB,
  partição FAT32 `D:` com rótulo `bootfs`; não é o disco do sistema Windows.
- `issue.txt` identifica imagem Raspberry Pi gerada por pi-gen em 02/12/2026;
  `config.txt` contém `arm_64bit=1` e configuração DWC2 em modo peripheral.
  Isso descreve o cartão, não substitui identificar o SO e arquitetura em execução.
- Criado apenas `D:\ssh`, vazio (0 bytes), para solicitar habilitação de SSH
  no próximo boot do Raspberry Pi OS. Nenhum arquivo existente sobrescrito,
  nenhuma formatação, alteração de senha ou credencial lida neste procedimento.
- Pendente: ejetar cartão com segurança, recolocá-lo na Pi desligada, iniciar,
  confirmar se SSH foi habilitado e obter do usuário o nome de login configurado.

### 03/12/2026 — SSH disponível após boot com marcador

- Interface USB `Ethernet 3` ativa; computador recebeu `10.12.194.3/28`.
- Conexão TCP/22 para `10.12.194.1` bem-sucedida. Banner recebido:
  `SSH-2.0-OpenSSH_10.0p2 Debian-7+deb13u4`.
- Disponibilidade SSH confirmada, mas ainda sem autenticação ou comandos remotos.
  O banner não substitui o inventário do sistema em execução.
- Próximo passo: obter nome de usuário e autenticar sem registrar senhas no diário.

### 03/12/2026 — Primeira tentativa de autenticação

- Usuário informou login `eduardo`. Tentado SSH em modo não interativo,
  sem testar senhas, para `eduardo@10.12.194.1`.
- Primeira chave pública do host registrada no `known_hosts` local via
  `StrictHostKeyChecking=accept-new`; identidade física ainda não verificada por
  fingerprint em console independente.
- Autenticação recusada (`publickey,password`); nenhum comando remoto executado.
  Servidor exibiu aviso de que um usuário válido pode ainda precisar ser configurado;
  esse aviso não confirma, por si só, se a conta `eduardo` existe.
- Próximo passo: login interativo pelo usuário, sem compartilhar senha no chat,
  e posterior autorização de chave SSH se necessário para a implantação assistida.

### 03/12/2026 — Preparação da criação de usuário sem compartilhar senha

- Usuário informou não ter conta configurada e reconectou o cartão ao Windows.
  Partição `bootfs` novamente identificada em `D:`.
- Criado `deploy/raspberry/create-sd-user.ps1`: valida a partição, solicita senha
  local com confirmação, gera hash SHA-512 crypt por OpenSSL/stdin e prepara
  `userconf.txt`/marcador `ssh`. Recusa sobrescrever arquivos userconf existentes.
  Não modifica `user-data`, rede ou configurações de boot existentes.
- Validada sintaxe PowerShell e geração de hash com entrada fictícia; nenhuma
  senha real recebida e nenhum userconf gravado nesta etapa pelo agente.
- Usuário deverá executar o script interativamente e reiniciar a Pi. Criação
  efetiva da conta ainda depende do provisionamento do Raspberry Pi OS e será
  confirmada por login; não registrar credenciais no diário ou repositório.

### 03/12/2026 — SSH após preparação do usuário e chave dedicada

- Usuário informou ter concluído a preparação do cartão/boot. SSH respondeu em
  `10.12.194.1`; computador na rede USB recebeu `10.12.194.6/28`.
- Criada chave Ed25519 dedicada à implantação, fora do repositório, na pasta
  temporária aprovada do OpenCode. Chave privada não foi exibida nem copiada à Pi.
- Fingerprint público da chave cliente:
  `SHA256:gCoDrU6l2eRn/M+4+Yr3utDYQ8ISDJKAeRC5nvovYYM`.
- Autorização da chave e primeiro login ainda pendentes: usuário fará uma conexão
  interativa para acrescentar somente a chave pública ao seu `authorized_keys`,
  preservando entradas existentes. Nenhuma senha será recebida pelo agente.
- Posteriormente, documentar revogação dessa chave se o computador deixar de ser
  usado para manutenção; a pasta temporária pode ser limpa e não é backup permanente.

### 03/12/2026 — Configuração direta de conta no cartão

- Por solicitação explícita do usuário, preparada conta `eduardo` com senha
  temporária escolhida por ele; a senha não é registrada neste documento.
- Cartão novamente validado como `D:`, FAT32, `bootfs`, com arquivos de boot da Pi.
  Não havia `userconf`/`userconf.txt` existentes.
- Gravados `userconf.txt` (usuário e hash SHA-512 crypt, sem senha em texto aberto)
  e marcador `ssh`. Nenhum arquivo existente foi substituído, nenhum disco formatado.
- Criação efetiva e login continuam pendentes do próximo boot. Usar apenas rede
  de teste confiável e substituir a senha fraca antes de disponibilizar a outras redes.

### 03/12/2026 — Verificação após boot para criação da conta

- Após usuário informar reinicialização, interface USB `Ethernet 3` apareceu
  como `Disconnected`; TCP/22 para `10.12.194.1` expirou.
- Não foi possível autenticar nem confirmar criação da conta. Nenhuma mudança
  adicional realizada na Pi. Aguardar término do boot e conferir conexão USB/alimentação.

### 03/12/2026 — Autenticação por senha ainda recusada

- Rede USB voltou ativa; computador recebeu `10.12.194.12/28`. SSH disponível
  no endereço `10.12.194.1`.
- Instalada ferramenta SSH Python apenas na pasta temporária local aprovada;
  nenhuma dependência foi instalada na Pi ou adicionada ao projeto.
- Tentada uma autenticação da conta solicitada com a senha escolhida pelo usuário,
  verificando a chave de host já registrada. Servidor recusou a autenticação.
- Nenhum comando remoto executado. A gravação de `userconf.txt` não comprovou
  provisionamento efetivo; é necessário verificar se foi consumido e se a imagem
  exige outro mecanismo (há arquivos cloud-init no boot). Não assumir que a conta existe.
- Próximo passo: inspecionar arquivos de provisionamento no cartão, sem formatar
  ou repetir tentativas de senha indiscriminadamente.

### 03/12/2026 — Provisionamento por cloud-init

- Cartão `D:/bootfs` reinspecionado: `userconf.txt` e marcador SSH haviam
  desaparecido; não é possível concluir, por isso apenas, que a conta foi criada.
- `user-data` tinha somente comentários; `meta-data` declarava datasource local
  e identificador `rpios-image`. Preparada configuração cloud-init com usuário
  `eduardo`, senha escolhida pelo usuário em hash SHA-512 crypt, grupo sudo com
  autenticação, acesso dialout e chave pública dedicada anteriormente gerada.
- Configurados SSH por senha, preservação das chaves de host e ativação do serviço.
  Atualizado identificador de instância para solicitar nova execução do provisionamento.
  Isso pode reexecutar módulos de primeira inicialização; validar efeitos após boot.
- Originais de `user-data`/`meta-data` preservados fora do cartão em
  `C:\Users\Eduardo\AppData\Local\Temp\opencode\pi-sd-provision-backup-x3cmem93`.
  `network-config`, cmdline e config.txt não foram alterados.
- YAML validado localmente; hash gerado com entrada de bytes explícita sem CRLF.
  Não foi formatado disco ou exposta chave privada. Provisionamento real continua
  pendente de boot e teste de login; não presumir compatibilidade sem essa verificação.

### 03/12/2026 — Cloud-init não confirmou criação da conta

- SSH acessível e chave de host conhecida mantida. Uma tentativa com chave
  dedicada e uma com a senha solicitada foram recusadas para `eduardo`.
- Nenhum comando remoto executado; não há confirmação de que cloud-init esteja
  ativo ou tenha consumido os arquivos do cartão nesta imagem.
- Interromper alterações especulativas de provisionamento. Próximo diagnóstico
  deve produzir evidência: console local/logs ou recuperação pontual de boot
  com backup e registro do resultado no cartão, antes de nova tentativa de login.

### 03/12/2026 — Usuário informa nova configuração de acesso

- Após orientação sobre Raspberry Pi Imager, usuário informou login `eduarod`
  e senha escolhida por ele. Grafia registrada conforme mensagem; confirmar
  antes de autenticar. Não há confirmação de SO/imagem efetivamente gravados.
- Verificação local: nenhum adaptador de rede USB Raspberry Pi presente.
  Não assumir que o modo gadget USB da instalação anterior foi preservado.
- Próximo passo: obter IP da Pi por Wi-Fi/Ethernet na mesma rede, ou confirmar
  boot e configuração USB. Nenhuma autenticação tentada sem endereço confirmado.

### 03/12/2026 — Primeiro acesso SSH confirmado por Wi-Fi

- Nome informado pelo usuário: `eduardo`. Resolvido `eduardo.local` para
  `192.168.15.3`. Usuário `eduardo` autenticado com a senha solicitada.
- Nova chave de host aceita na primeira conexão ao nome local; não corresponde
  necessariamente à instalação antiga por USB. Não copiar senhas para o repositório.
- Inventário real: Raspberry Pi 4 Model B Rev 1.1, revisão `a03111`, Debian 13
  (trixie) 13.8, arquitetura `aarch64`, Python 3.13.5.
- **Divergência importante do inventário declarado:** Linux informa 905 MiB
  de RAM utilizável (`MemTotal=927316 kB`); firmware informa ARM 948M + GPU 76M,
  compatível com placa de 1 GB, não com os 2 GB inicialmente informados.
  Planejar recursos com a memória observada até esclarecer a identificação física.
- Swap de aproximadamente 904 MiB, sem uso naquele instante; raiz de 15 GB,
  cerca de 8,6 GB livres. `vcgencmd get_throttled` retornou `0x0` naquele instante.
- NetworkManager (`nmcli`) e cloud-init disponíveis; usuário pertence a `dialout`
  e `sudo`. Nenhuma porta `/dev/serial/by-id`, ttyUSB ou ttyACM foi encontrada.
- Apenas consultas remotas realizadas. Nenhum pacote instalado na Pi, alteração
  de rede, gravação de firmware ou movimento comandado.
- Próximo marco: validar dependências com Python 3.13/ARM64 e orçamento de memória;
  conectar a ESP32 à USB da Pi para identificar sua porta, sem alimentar atuação
  durante os primeiros ensaios. MoveIt/MuJoCo requerem avaliação ainda mais cautelosa.

### 03/12/2026 — Backend, simulação e HTML servidos pela Pi

- Autorizado pelo usuário preparar o sistema sem conectar a ESP32 e abrir o HTML
  no computador. Projeto copiado para `/home/eduardo/digitaltwin`, com ambiente
  virtual Linux novo; não foi copiada a `.venv` Windows.
- Autorizada a chave SSH dedicada no usuário `eduardo`, preservando as entradas
  existentes de `authorized_keys`. Nenhuma senha foi colocada no código-fonte.
- Primeiro download direto de dependências na Pi falhou por conexão interrompida.
  Solução: baixar wheels para CPython 3.13/aarch64 no computador, transferi-las e
  instalar com `--no-index --find-links wheelhouse`. `pip check` passou na Pi.
- MuJoCo 3.16.0/NumPy 2.5.5 instalados e inicialização dinâmica confirmada na API.
- Chart.js 4.4.1 e Three.js 0.160.0 passaram a ser servidos localmente em
  `frontend/static/vendor/`, com licenças, manifesto de integridade SHA-512 npm
  e script reprodutível `deploy/raspberry/vendor-web.py`. Incluídos somente os
  addons efetivamente usados (STLLoader/OrbitControls).
- Serviço de sistema `digitaltwin` instalado e habilitado: usuário `eduardo`,
  diretório `/home/eduardo/digitaltwin`, porta 8000, um worker, sem reload.
  Template adaptado para o diretório/usuário existente; configuração operacional
  na Pi em `deploy/raspberry/runtime.env`, unidade efetiva em `/etc/systemd/system/`.
- Porta serial definida explicitamente como dispositivo ausente
  `/dev/serial/by-id/ESP32_NOT_CONNECTED`; controle físico não habilitado.
  Ao conectar a ESP32 será necessário identificar/configurar o dispositivo real.
- URLs verificadas: `http://192.168.15.3:8000/` e `/urdf`. API retornou
  `backend_ready=true`, `simulation_ready=true`, `hardware_ready=false` e execução
  parada. `applied_command` é desconhecido sem hardware, não medição de PWM zero.
- Playwright no computador acessou o backend real da Pi: dashboard/WebSocket,
  execução/STOP exclusivamente simulados e carregamento do visualizador 3D.
  Requisições externas foram bloqueadas e não houve dependência externa nem erro JS
  nesses fluxos. Capturas locais `pi-dashboard.png` e `pi-viewer.png` na pasta
  temporária OpenCode. Navegador padrão aberto em `/urdf` a pedido do usuário.
- Serviço ativo/habilitado com zero reinícios no instante consultado; reboot
  completo ainda não ensaiado. Snapshot em `docs/experiments/pi-first-deployment.txt`
  inclui versões instaladas, memória e temperatura. Cerca de 535 MiB disponíveis,
  38 MiB de swap usados, temperatura 48,2 °C, throttling `0x0` naquele instante.
  Esses valores não constituem benchmark de carga ou garantia temporal.
- **Ainda pendente:** MoveIt/planejamento de trajetórias (não instalado), AP Wi-Fi
  próprio, ensaio após reboot, hardware/ultrassônico e versões A/B. O visualizador
  pode informar que MoveIt está indisponível; não declarar o Path planejado funcional
  na Pi nesta etapa. Wi-Fi atual foi preservado para manter acesso remoto.

### 03/12/2026 — Implantação MoveIt ARM64 iniciada

- Usuário solicitou MoveIt local. Inventário: Docker/ROS ausentes inicialmente,
  cerca de 8,3 GB livres no cartão, backend existente ativo, sem ESP32.
- Registro Docker confirmou que o digest MoveIt anterior oferece apenas amd64.
  ROS `humble-ros-base` oferece arm64/v8; criado `docker/Dockerfile.pi` com base
  multiarch fixada por digest, pacotes mínimos de planejamento e build sequencial.
- Instalados Docker Engine e CLI Debian (26.1.5), containerd e dependências;
  serviço Docker ativado. Não adicionado usuário ao grupo docker (equivalente a root).
- Primeiro processo local de instalação perdeu impressão de saída por codificação
  Windows; auditado dpkg e instalação concluída em seguida, sem interromper o backend.
- Acrescentado `.dockerignore` para evitar enviar venv, dados, caches e ambiente
  operacional ao build. Build da imagem ARM64 solicitado na própria Pi.
- Kernel tem `cgroup_disable=memory`: não há controlador memory disponível.
  Template do serviço não promete limite de RAM; usa limite de CPU/PIDs, sem GUI,
  preferência de encerramento do planejador em OOM e limitação de reinícios.
- Documentação de operação/rollback em `deploy/raspberry/MOVEIT.md`.
- Estado desta entrada: instalação/build em andamento; ainda não afirmar sucesso
  do planejamento, da cinemática inversa ou do Path. Não comandado hardware.

### 03/12/2026 — MoveIt local concluído e validado no navegador

- Build ARM64 concluído; serviço `digitaltwin-moveit` instalado/habilitado,
  usando imagem `digitaltwin-moveit:pi4` (revisão construída `f9719c4b3642`).
  Bridge limitado a `127.0.0.1:8081`, acessado pelo backend na porta 8000.
- API confirmou `ik_service=true`, `plan_service=true`, identidade do modelo,
  malhas e coordenadas compatíveis com o backend.
- Teste real `check_moveit_integration.py` passou: planejamento de juntas com
  16 pontos no último ensaio, IK, sincronização de cena/carga e massa de carga
  adicional de 0,05 kg na dinâmica. Não envolveram hardware.
- O diagnóstico de carga revelou uma falha anterior: remover um objeto anexado
  no MoveIt pode devolvê-lo ao mundo, deixando `twin-payload` como obstáculo.
  Corrigido `set_environment` com segundo diff confirmado para remover esse objeto
  do mundo após o detach, sem desabilitar verificação de colisões. Reconstruída
  imagem e repetidos testes de carga e planejamento para comprovar limpeza.
- Antes dessa correção, o navegador rejeitou o alvo por colisão com a carga de
  diagnóstico; essa falha não foi tratada como sucesso nem ignorada.
- Teste Playwright contra a Pi, sem mocks: alvo de base de 10° planejado após
  liberação, Execute iniciou MuJoCo, Pause interrompeu a simulação; sem erros JS,
  sem ESP32 e sem RUN físico. Captura `pi-moveit-verified.png` na pasta temporária
  OpenCode do computador. Isso confirma integração, não desempenho sob carga.
- Após testes: backend e MoveIt ativos/habilitados, zero reinícios contados;
  cerca de 460 MiB de RAM disponíveis, 220 MiB de swap usados, 6,5 GB livres,
  temperatura 54 °C e throttling `0x0` naquele instante. Reboot completo ainda
  não ensaiado e comportamento temporal sob carga permanece pendente.
- Próximos marcos: Wi-Fi próprio/AP com recuperação de acesso, hardware e sensor,
  instrumentação e comparação A/B. Manter atenção ao orçamento real de 1 GB.

### 03/12/2026 — Preparação de hotspot com reversão temporizada

- Adaptador wlan0 confirmou suporte AP; eth0 sem cabo. Estação ativa identificada
  por UUID `e6118df5-169d-320f-87c4-e7440ac754b2`, rede atual 192.168.15.0/24.
- dnsmasq-base já instalado. Criado perfil WPA-PSK `digitaltwin-ap`, SSID
  `DigitalTwin-Pi`, banda 2,4 GHz/canal 6, IP 192.168.50.1/24, método shared com
  DHCP/DNS. Senha gerada fora do Git, entregue ao usuário; não registrada aqui.
- Perfil AP UUID `82b3b122-fe35-4ecc-89b6-84c1aeb4986f`; inicialmente sem
  autoconnect. Backup root-only dos perfis anteriores em `/var/lib/digitaltwin/`.
- Script `hotspot.sh` implementa preparação, ativação, confirmação e rollback.
  Ativação agenda retorno à estação em 5 minutos. Confirmação só permitida com
  AP ativo; habilita autoconnect e cancela timer. Não reiniciar durante o teste.
- Bash validado na Pi antes do preparo. Nenhuma mudança no firmware/controle.
- Próximo passo: ativação de teste com atraso, conexão manual do usuário à nova
  rede e validação de HTTP/WebSocket/MoveIt antes de tornar a mudança permanente.
  O AP ainda não foi declarado testado nem o reboot validado.

### 03/12/2026 — Hotspot em teste; recuperação requer correção

- Ativação agendada por timer systemd com atraso de 15 s. A conexão SSH pelo
  endereço antigo expirou após a troca; ainda sem confirmação pelo cliente no AP.
- Revisão identificou problema no rollback: comando do timer apontava diretamente
  para script transferido sem permissão de execução. Corrigido no repositório
  para executar por `/bin/bash`; tentativa de atualizar/chmod na Pi não conseguiu
  acessar o endereço antigo. **Não assumir rollback automático funcional nesta
  tentativa.** Corrigir/verificar o timer ao acessar 192.168.50.1 antes de confirmar.
- Perfil permanece em teste (autoconnect inicialmente desativado). Não foi
  confirmado permanente nem ensaiado boot. Acesso por Ethernet/console é a
  contingência se não for possível conectar ao AP.

### 03/12/2026 — Hotspot funcionando segundo o usuário; persistência pendente

- Usuário confirmou acesso funcionando na rede da Pi e solicitou considerar
  essa etapa funcional para seguir o trabalho.
- Tentativa do agente de acessar `192.168.50.1` expirou: computador de manutenção
  permanece na rede do roteador (`192.168.15.4`), não no AP. Não houve nova sessão
  SSH, confirmação de autoconnect ou atualização do script de recuperação na Pi.
- Registrar separadamente: **funcionamento no boot atual confirmado pelo usuário**;
  **persistência após reboot e recuperação automática não validadas**.
- Não apresentar a etapa como implantação permanente concluída no relatório nem
  afirmar que a correção local de rollback já foi aplicada à Pi.
- Próxima atividade proposta: integração ESP32 supervisionada, antes do ultrassônico
  e dos ensaios A/B. Confirmar rede de acesso quando forem necessárias mudanças na Pi.

### 03/12/2026 — Identificação preliminar do ultrassônico

- Usuário descreveu o ultrassônico básico de kits Arduino. Candidato provável:
  HC-SR04, ainda sem confirmação por inscrição/foto ou datasheet.
- Antes da ligação, confirmar quatro pinos VCC/TRIG/ECHO/GND e alimentação.
  Para HC-SR04 convencional de 5 V, ECHO não deve ser ligado diretamente à ESP32:
  prever conversão de nível/divisor resistivo e GND comum.
- ESP32 ainda será conectada posteriormente. Nenhuma ligação, alteração de
  firmware, limiar de distância ou teste de parada realizado nesta etapa.

### 03/12/2026 — HC-SR04 confirmado

- Usuário confirmou que o módulo disponível é HC-SR04.
- Proposta de ligação a verificar na montagem: VCC em 5 V regulados, GND comum,
  TRIG no GPIO13 e ECHO no GPIO14 através de divisor. Esses GPIOs não aparecem
  usados no firmware atual; confirmar disponibilidade física antes de conectar.
- Divisor proposto: ECHO → 1 kΩ → nó GPIO14 → 2 kΩ → GND, com tensão nominal
  aproximada de 3,33 V no nó para ECHO de 5 V. Conferir fonte/tolerâncias e medir.
- Limiar, posição do sensor e ação segura sobre torque/garra ainda pendentes.
  Nenhuma ligação ou alteração de firmware realizada.

### 03/12/2026 — Firmware HC-SR04 preparado, sem upload

- Implementada aquisição não bloqueante em `espcontrol.ino`: TRIG GPIO13,
  ECHO GPIO14, captura por interrupção e máquina de estados; sem pulseIn/delay.
- Lógica isolada em `proximity_guard.h`: aproximação <=200 mm, liberação
  estabilizada por três amostras >=250 mm, timeout/medida inválida como desconhecido,
  expiração de 150 ms. Período candidato 60 ms, timeout de aquisição 26 ms.
- Intertravamento local zera canais de motor e rejeita CMD2/SERVO. Liberação do
  espaço não retoma movimento; REARM explícito limpa apenas quando válido/livre,
  zera os comandos anteriores e exige novo comando. Garra mantém último comando;
  na versão com sensor, PWM da garra só é conectado no primeiro comando permitido,
  sem abrir automaticamente ao boot.
- Telemetria adicional `PROX1,state,latched,distance_mm,age_ms`, mantendo FB2.
  Identificação de fonte DT2 1.2. Nenhuma mudança de hardware/firmware implantada.
- Build padrão mantém sensor desativado. Ambiente PlatformIO experimental
  `esp32dev_ultrasonic` habilita a função explicitamente após ligação adequada.
- **Compilações verificadas:** esp32dev e esp32dev_ultrasonic passaram no
  toolchain ESP32 Arduino 2/espressif32 6.10.0. Versão experimental: 22664 bytes
  de RAM estática e 326185 bytes de flash. Não são medições de tempo de execução.
- Adicionados casos determinísticos em `tests/firmware/test_proximity.cpp`;
  execução host ainda não realizada, pois compilador C++ host não encontrado e
  Docker Desktop local indisponível. Não confundir compilação com teste físico.
- Documentação detalhada em `docs/hc-sr04.md`. **Backend/interface ainda não
  interpretam PROX1 nem enviam REARM**; build experimental não está pronto para
  substituir operacionalmente o anterior. Próximo passo é essa integração e os
  testes automatizados completos, seguidos de bancada após instalar conversão ECHO.
- Nenhum upload para ESP32, tentativa de acesso à Pi ou acionamento de robô nesta etapa.

### 03/12/2026 — Raspberry embarcada, conforme usuário

- Usuário informou que a Raspberry está embarcada. Backend, MuJoCo e MoveIt já
  haviam sido implantados/testados nela; o navegador é o cliente remoto.
- Essa informação não confirma conexão da ESP32, montagem elétrica do HC-SR04,
  upload da versão experimental ou persistência do AP após reboot. Esses itens
  permanecem pendentes até confirmação/ensaio específicos.

### 03/12/2026 — ESP32 reconhecida na USB da Pi

- Usuário confirmou conexão Pi–ESP32. Consulta SSH somente leitura encontrou
  `/dev/ttyUSB0` e identidade persistente
  `/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0`.
- Acesso por `eduardo.local` funcionou na rede do roteador; 192.168.50.1 não
  respondeu a partir do computador de manutenção. Estado do AP não revalidado.
- Backend ativo, simulação disponível, RUN físico desligado e sem telemetria,
  pois `runtime.env` ainda aponta para ESP32_NOT_CONNECTED. Não alterado nesta consulta.
- Nenhuma porta serial aberta pelo agente, firmware gravado ou movimento comandado.
  Antes de configurar/reiniciar o backend com a porta real, confirmar alimentação
  de motores e garra desligada: abertura serial pode resetar a ESP32, e firmware
  anterior inicializa a garra automaticamente. Sensor HC-SR04 ainda não validado.

### 03/12/2026 — Comunicação Pi–ESP32 validada, atuação desenergizada

- Usuário confirmou alimentação dos motores e garra desligada antes da mudança.
- Preservada configuração anterior em `runtime.env.before-esp32` na Pi e
  substituído o placeholder pela identidade USB persistente CP2102 identificada.
  Reiniciado apenas o serviço backend, sem upload de firmware e sem ativar RUN.
- API confirmou `backend_ready=true`, `hardware_ready=true`, telemetria FB2 válida,
  ADC das três juntas recebido, `applied_command=[0,0,0]`, comandos `[0,0,0]`,
  zero quadros inválidos e ausência de avisos naquele instante.
- `execution.real_running=false`, `execution.running=false`; simulação disponível.
  Banner de versão do firmware não capturado (`firmware=null`): não atribuir
  versão nem considerar o HC-SR04 experimental implantado.
- Pi informou IPv4 Wi-Fi `192.168.15.5` nesta consulta; IP DHCP anterior mudou.
  Preferir `eduardo.local` para manutenção na rede atual. Persistência do AP
  continua pendente de confirmação específica.
- Próximo passo: integração PROX1/REARM no backend e interface, testes simulados
  e calibração/bancada antes de qualquer ensaio motorizado. Não houve movimento
  físico comandado nesta validação serial.

### 03/12/2026 — ESP32 atualizada pela Raspberry (sensor desativado)

- Usuário solicitou atualização; alimentação dos atuadores havia sido confirmada
  desligada. Selecionado build padrão `esp32dev`, DT2 1.2, sem HC-SR04 ativo,
  pois ligação elétrica e integração PROX1/REARM continuam pendentes.
- Ferramenta esptool 4.5.1 instalada em venv separado `/home/eduardo/esp32-flash-tools`,
  sem alterar as dependências do backend. Binários e manifesto SHA-256 transferidos
  para `/home/eduardo/esp32-firmware-dt2-1.2`.
- Backend parado para liberar USB; gravados bootloader em 0x1000, partições em
  0x8000, boot_app0 em 0xe000 e aplicação em 0x10000; DIO/40 MHz/4 MB,
  460800 baud. Dispositivo identificado como ESP32-D0WDQ6 revisão 1.0.
- Esptool verificou hashes dos quatro segmentos e concluiu com código zero.
  SHA-256 da aplicação de 323472 bytes:
  `e8169239d6ed62033634a69da204e9f377237dedb1daedd18042098e74743ecb`.
- Backend reiniciado automaticamente após a gravação. Consulta confirmou FB2
  recente/válido, hardware pronto, PWM aplicado `[0,0,0]`, RUN desligado,
  nenhum quadro inválido e nenhum aviso no instante verificado.
- Banner de firmware não capturado pelo backend (`firmware=null`); identificação
  DT2 1.2 deriva do build gravado e seus hashes, não de uma leitura de banner.
  Estado da garra não confirmado por telemetria (`servo=null`).
- Nenhum RUN ou movimento de teste comandado. O reset de gravação usa a
  inicialização normal da garra no firmware padrão; alimentação permaneceu
  declarada desligada. Build ultrassônico ainda não gravado.

### 03/12/2026 — Recuperação de serial USB aberta porém sem dados

- Usuário enviou erro de RUN exigindo FB2/telemetria. Diagnóstico por API:
  dispositivo USB presente, mas último quadro com mais de 160 s; RUN permaneceu
  bloqueado. Kernel registrou CP210x `usb_serial_generic_read_bulk_callback - urb stopped: -32`.
- Leitor Python tratava exceções da serial, mas leituras vazias contínuas de
  uma porta ainda aberta não disparavam recuperação. Adicionado timeout de
  recepção de 1 s, que aciona o caminho existente de reconexão sem liberar RUN
  por conta própria. A validade de 250 ms permanece exigida para atuar.
- Melhorada mensagem de indisponibilidade em start_execution; não removida
  checagem de dados recentes para contornar erro de comunicação.
- 78 testes passaram (serial, execução física simulada e correções anteriores),
  incluindo novas regressões de silêncio e renovação do deadline por bytes recebidos.
- Correção aplicada ao backend na Pi e serviço reiniciado, com atuação declarada
  desenergizada. Nenhum firmware gravado ou RUN acionado nesta etapa.
- Inicialmente observada nova reconexão; durante esse período PWM desconhecido
  é representado por `[null,null,null]`, não deve ser interpretado como PWM não zero.
- Monitoramento posterior por 30 s: 31/31 consultas com hardware_ready e FB2
  válidos, sequência avançando (2352 a 5402), mesma geração de conexão 4,
  idade cerca de 4–7 ms nas amostras impressas, PWM `[0,0,0]`, RUN falso.
- Isso valida recuperação e um intervalo estável, não elimina a causa elétrica/
  de driver USB. Se recorrente, investigar cabo, fonte, ruído, hub/porta e driver.
  Reabrir serial pode resetar placa/garra; manter cuidados ao alimentar atuadores.

### 03/12/2026 — Recorrência USB com subtensão ativa na Pi

- Novo erro enviado pelo usuário. API mostrou geração serial 41, sem FB2 válido;
  banner `READY,DT2,1.2,6b7281d0d5f407076cd82103fab30ad9` capturado, confirmando
  identificação do firmware. Logs exibem tentativas a cada ~3 s e EPIPE (-32) no CP210x.
- Investigação: somente PID do backend usando ttyUSB0; ModemManager e brltty
  inativos. Dispositivo CP210x com power/control=on, sem suspensão automática
  individual configurada. Isso não exclui outras causas de USB.
- **Evidência nova de alimentação:** `vcgencmd get_throttled=0x50005` indica
  subtensão e throttling ativos, além de histórico desses eventos. Antes da
  conexão física, esse indicador havia retornado zero.
- Priorizar correção da fonte/cabos/alimentação e repetir teste de estabilidade;
  a associação com falhas USB é plausível, mas não prova causa única.
- Não liberado RUN sem telemetria, não removido watchdog nem regravado firmware.
  Repetição de reconexões pode reiniciar a ESP32; manter atuadores desenergizados.

### 03/12/2026 — Verificação após usuário ligar a fonte

- Usuário informou ter ligado a fonte. Consulta e cinco amostras espaçadas de
  5 s continuaram indicando `throttled=0x50005` (subtensão/throttling ativos,
  não apenas flags históricos).
- Telemetria válida em quatro das cinco amostras; uma com idade ~5,44 s e
  hardware_ready falso. Sequência voltou a avançar depois. Não declarar
  alimentação ou USB estabilizados com esse resultado.
- PWM aplicado `[0,0,0]` e RUN falso em todas as amostras. Nenhum movimento
  ou regravação comandado. Confirmar fonte ligada à USB-C da Pi, especificações
  de tensão/corrente e cabo antes de continuar testes motorizados.

### 03/12/2026 — Lentidão: divergência de ganhos físicos na migração

- Usuário relatou motores lentos na Pi com a mesma ligação usada no computador.
- Comparação somente leitura: arquivo local `physical_pid_config.json` contém
  Kp=[16,18,16], Ki=[0.1,0,0.1], Kd=[0.02,0.02,0.02]. Esse arquivo ignorado pelo
  Git não havia sido incluído no pacote de implantação transferido à Pi.
- Consulta WebSocket get_pid/physical na Pi confirmou valores em uso:
  Kp=[2,2,2], Ki=[0,0,0], Kd=[0.02,0.02,0.02] — defaults do backend.
  Isso altera a resposta ao erro; não equivale a afirmar velocidade 8–9 vezes menor.
- Limites do perfil na Pi permanecem max_velocity=1 rad/s,
  max_acceleration=2 rad/s², zero=135° e curso de servo 0–270°.
- API indicou RUN desligado e PWM zero no instante da consulta, 29 overruns
  acumulados e aviso de ciclo >50 ms. Pi ainda retornou throttled=0x50005.
- Ganhos não alterados nesta inspeção. Correção proposta: restaurar explicitamente
  os ganhos físicos do computador com execução parada, sem reiniciar placa/garra;
  alimentação e estabilidade USB continuam pendências independentes.

### 03/12/2026 — Ganhos físicos do computador restaurados na Pi

- Usuário autorizou restauração. Verificada execução parada antes e durante a
  aplicação. Usada API WebSocket set_pid/physical para cada junta, com ACK e
  consulta posterior; não reiniciados backend/ESP32 nem alterados alvos.
- Valores confirmados em runtime e no arquivo persistente da Pi:
  junta 1 Kp=16, Ki=0.1, Kd=0.02;
  junta 2 Kp=18, Ki=0, Kd=0.02;
  junta 3 Kp=16, Ki=0.1, Kd=0.02.
- RUN falso, PWM `[0,0,0]`, mesma geração serial 7 antes/depois da restauração.
- A equivalência de ganhos foi verificada; velocidade/movimento físico após
  restauração ainda não ensaiado pelo agente. Subtensão e instabilidade USB
  previamente observadas não são corrigidas por essa mudança.

### 03/12/2026 — Alimentação e USB após troca do cabo

- Usuário informou troca do cabo de alimentação e solicitou novo teste.
- Monitoramento somente leitura, cinco consultas ao longo de 20 s:
  `vcgencmd get_throttled=0x0` em todas, hardware_ready verdadeiro e FB2 válido.
- Sequência avançou de 73271 a 75277, geração serial permaneceu 1, idades
  observadas ~8–16 ms. PWM `[0,0,0]` e RUN falso em todas as consultas.
- Não observadas subtensão/throttling ou reconexões nesse intervalo. Resultado
  consistente com melhora após troca de cabo, sem provar estabilidade sob carga
  motorizada ou durante períodos prolongados. Nenhum movimento comandado.

### 03/12/2026 — Usuário informa ligação do HC-SR04

- Usuário informou ter ligado o sensor após orientações de VCC 5 V, GND comum,
  TRIG GPIO13 e ECHO GPIO14 via divisor 1 kΩ/2 kΩ.
- A mensagem não confirma tensão efetiva, valores completos do divisor ou
  estado de alimentação dos atuadores; conferir antes de qualquer upload/teste.
- Firmware gravado continua sendo o padrão com ultrassônico desativado;
  backend/interface PROX1/REARM ainda pendentes. Não declarar sensor operacional.

### 03/12/2026 — Primeiro ensaio físico HC-SR04: sem distância válida

- Usuário confirmou ligação proposta e atuadores sem alimentação; solicitou teste.
- RUN verificado desligado. Backend parado e aplicação experimental ultrassônica
  gravada temporariamente, sem REARM ou comandos de movimento/garra.
- Coleta serial de 20 s: 1966 quadros PROX1 e 1967 FB2, todos estados PROX1
  desconhecidos (0), distância -1, latch=1. Nenhum PWM não zero observado.
  Não houve medida válida de distância: não declarar sensor funcional.
- Banner experimental recebido DT2 1.2, hash 5e216c665c3a0d83721b4225f6961e06.
  Durante o primeiro flash, esptool avisou frequência estimada 41,01 MHz,
  normalizada para 40 MHz; gravação/hash passaram e segunda gravação indicou 40 MHz.
- Restaurada aplicação padrão ao final (hash de gravação verificado) e backend
  reiniciado. API confirmou hardware/telemetria válidos, PWM zero, RUN falso.
- Artefato: `docs/experiments/hc-sr04-first-test.json`. Isso confirma comunicação
  e inibição em ausência de leitura, não valida tempo de parada por presença.
- Próximo passo: verificar alvo plano na faixa, alimentação real de 5 V, GND,
  GPIO13/TRIG e divisor GPIO14/ECHO; pedir foto da montagem antes de nova tentativa.
  Ainda não distinguir por esse ensaio ligação, módulo, captura ou disparo como causa.

### 03/12/2026 — Painel do sensor no dashboard e visualizador

- Pedido do usuário: exibir resultado do sensor na interface. Adicionado painel
  `Ultrasonic sensor` nas duas páginas, com distância em cm, estado e latch.
- Backend interpreta PROX1 validando estado, latch, faixa de distância e idade.
  Distância é ocultada quando desconhecida/expirada. Desconexão limpa o painel.
  Estados exibidos em inglês distinguem ausência de telemetria, sem eco válido,
  livre, presença/liberação pendente e dados expirados.
- O painel é somente leitura: não envia REARM/RUN nem modifica atuação.
  Não foi gravado firmware nesta etapa; padrão atual não emite PROX1, portanto
  interface corretamente mostra `Not available — sensor telemetry not received`.
  Resultado do primeiro ensaio continua no artefato histórico, não é fingido como live.
- 85 testes Python e teste Node de renderização passaram. Implantado na Pi com
  execução parada; backend reiniciado, sem habilitar RUN. Teste Playwright nas
  duas páginas da Pi confirmou painel e ausência de erros JavaScript.
- Ainda pendente: sensor retornar eco válido, integração do intertravamento com
  cancelamento de Path e rearmamento explícito, e ativação operacional do firmware.

### 03/12/2026 — Sensor habilitado e integrado ao bloqueio de RUN

- Usuário solicitou habilitar. Implementado no backend: prontidão exige PROX1
  válido/livre quando disponível; novo RUN explícito envia REARM, e confirmação
  de arming exige latch liberado. Nenhum rearmamento por simples liberação do espaço.
- Intertravamento durante execução física cancela trajetória/Path e solicita STOP,
  com aviso em inglês. Estado desconhecido/expirado impede início de movimento.
- 88 testes passaram, incluindo rearmamento apenas explícito, bloqueio antes do
  arming e cancelamento sem retomada automática após liberação.
- Execução verificada parada. Atualizados backend e aviso; gravada aplicação
  `esp32dev_ultrasonic`, 326544 bytes, hash de gravação verificado. Backend voltou
  ativo com PROX1 recebido, zero frames inválidos, FB2 válido, PWM zero e RUN falso.
- Estado real do sensor permaneceu `unknown`, distância indisponível e latch ativo.
  Portanto hardware_ready=false é esperado: sensor ainda não produz eco válido.
- Playwright verificou em dashboard e visualizador os estados ao vivo `No valid echo`,
  distância `--` e `Motion inhibited`. Não são valores de um arquivo histórico.
- Firmware ultrassônico permanece gravado após esta etapa. Não realizado REARM
  físico nem movimento; ausência de eco ainda exige diagnóstico da montagem/captura.

### 03/12/2026 — Diagnóstico de bordas e teste isolado do HC-SR04

- Com RUN desligado, testado firmware diagnóstico com contadores de TRIG e
  bordas do ECHO no GPIO14. Foram observadas 248 tentativas de disparo, nenhuma
  borda de subida/descida e ECHO baixo. Maior intervalo de TRIG alto observado
  pelo software: 1873 µs; o laço pode alongar o pulso nominal de 10 µs.
- Para separar esse efeito da captura por interrupção, compilado e gravado
  temporariamente `esp32dev_ultrasonic_bench`, com saídas de motores baixas,
  sem PWM de garra, TRIG de 10 µs e leitura bloqueante `pulseIn` (somente bancada).
  Em 12 s: 139 leituras, todas com pulso zero e ECHO baixo.
- Evidências salvas em `docs/experiments/hc-sr04-edge-diagnostic.json` e
  `docs/experiments/hc-sr04-isolated-bench.json`. O teste isolado também falhou;
  portanto o alongamento de TRIG no laço não explica sozinho a ausência de eco.
- Contadores de software não comprovam que TRIG chega fisicamente ao módulo.
  Ainda não é possível distinguir sensor, conexão/divisor ou GPIO defeituoso
  sem medição física de sinais/continuidade ou substituição por módulo conhecido.
- Após ambos os testes, restaurado o binário de produção ultrassônico anterior
  e reiniciado o backend. API confirmou backend ativo, PROX1 desconhecido/latch
  ativo, PWM [0,0,0] e RUN falso. Nenhum movimento ou REARM foi solicitado.

### 03/12/2026 — Reteste após substituição do sensor

- Usuário informou troca do HC-SR04. Em 60 consultas (~12 s), nenhuma leitura
  válida: PROX1 unknown/latch ativo, FB2 válido, PWM zero e RUN falso.
  Evidência: `docs/experiments/hc-sr04-replacement-test.json`.
- Tentativa de repetir bancada isolada interrompida: esptool comunicou com a
  ESP32, mas não com a memória flash (`Failed to communicate with the flash chip`,
  `Packet content transfer stopped`). Tentativa automática de restauração também
  falhou. Não há novo resultado de bancada nem firmware restaurado confirmado.
- Backend reiniciado explicitamente; API ativa, RUN falso, porém sem telemetria
  da ESP32 (PWM aplicado desconhecido, não confirmado zero). Manter alimentação
  dos atuadores desligada. Necessário inspecionar montagem com alimentação
  desligada e recuperar comunicação/gravação antes de continuar.

### 03/12/2026 — Verificação após reinício informado pelo usuário

- Tentativa de consultar a API via SSH não chegou ao Raspberry: resolução de
  `eduardo.local` falhou (getaddrinfo 11001). Não foi possível confirmar recuperação
  da ESP32, firmware, eco ou PWM. Nenhum comando de movimento/gravação enviado.

### 03/12/2026 — Raspberry acessível após reboot

- Usuário esclareceu que reiniciou o Raspberry. Nova consulta via `eduardo.local`
  funcionou: backend ativo, RUN falso, porém FB2 inválido/ausente, proximidade
  unavailable e PWM aplicado desconhecido. Reboot não confirmou recuperação da
  ESP32. Nenhuma nova gravação ou ativação de movimento realizada.

### 03/12/2026 — Nova tentativa de recuperação a 115200 baud

- A pedido do usuário, repetida consulta (ainda sem FB2) e tentada restauração
  de `firmware-ultrasonic.bin` a 115200 baud, em vez de 460800. ESP32 identificada
  e stub iniciado, mas memória flash continuou inacessível; transferência falhou
  com `Packet content transfer stopped (received 8 bytes)`, saída 2.
- Backend reiniciado por trap mesmo após falha. API confirmou backend ativo,
  RUN falso, ausência de telemetria/proximidade e PWM aplicado desconhecido.
  Não houve gravação verificada nem teste novo de distância. Inspeção das conexões
  e recuperação com periféricos desconectados seguem necessárias.

### 03/12/2026 — Telemetria recuperada após novo reinício

- Após usuário informar novo reinício, consulta à API confirmou backend ativo,
  FB2 válido, PROX1 disponível/unknown com latch ativo, PWM aplicado [0,0,0]
  e RUN falso. Comunicação operacional voltou sem nova gravação nesta etapa;
  isso não valida a memória flash nem a causa das falhas anteriores.
- Sensor ainda sem distância válida. Nenhum movimento ou REARM solicitado.

### 03/12/2026 — Reteste com sensor recolocado

- Usuário informou reconexão do sensor. Acompanhadas 60 consultas à API durante
  aproximadamente 12,4 s: FB2 válido em todas, nenhuma distância válida,
  proximidade sempre unknown e latch ativo. PWM confirmado [0,0,0] e RUN falso.
- Evidência: `docs/experiments/hc-sr04-reconnected-test.json`. Teste somente de
  leitura, sem nova gravação após as falhas anteriores de acesso à flash.
  Comunicação ESP32/backend funciona, mas sinal físico do sensor permanece
  sem validação; próximo passo requer medição de TRIG/ECHO/divisor ou teste
  supervisionado dos GPIOs com sensor desconectado.

### 03/12/2026 — Migração para infravermelho: diagnóstico digital inicial

- Usuário substituiu HC-SR04 por módulo infravermelho reflexivo Flying Fish
  VCC/GND/OUT, confirmou alimentação 3,3 V, OUT no GPIO14, LED acendendo perto
  da mão e atuadores sem alimentação. Polaridade de OUT ainda não confirmada.
- Criado `tests/firmware/ir_input_bench.cpp`/ambiente `esp32dev_ir_bench`:
  somente leitura digital do GPIO14 a cada 50 ms, saídas de motores baixas,
  sem PWM de garra nem protocolo de movimento. Compilação passou.
- Gravado a 115200 baud, 269680 bytes, hash verificado. A gravação funcionou
  nesta etapa, sem estabelecer causa das falhas anteriores.
- Solicitado aproximar/afastar mão durante captura de 15 s: 298 amostras,
  todas HIGH, nenhuma transição. Evidência `docs/experiments/ir-gpio14-bench.json`.
  Não comprova falha: é necessário associar uma captura ao LED aceso/obstáculo
  mantido, pois não há confirmação sincronizada da ação física nesta janela.
- Firmware de bancada IR permanece ativo, sem controle do robô; backend
  reiniciado após captura. Ausência de FB2/PROX1 na interface é esperada nesse
  modo. Não restaurar firmware ultrassônico como se fosse compatível com IR.
  Próximo passo: captura com mão mantida e LED de detecção confirmado aceso,
  depois área livre; só então configurar polaridade e intertravamento digital.

### 03/12/2026 — Integração do sensor infravermelho ao controle

- A pedido do usuário, implementado modo `esp32dev_infrared`, OUT GPIO14 a
  3,3 V, HIGH livre/LOW presença. HIGH livre observado; correspondência LOW/presença
  ainda pendente de confirmação física, não apresentada como ensaio concluído.
- Presença bloqueia/latch no laço local; liberação exige três amostras espaçadas
  20 ms e nunca retoma movimento. Rearm apenas por novo RUN explícito. Staleness
  150 ms, watchdog e inibição de comandos/garra preservados. Pull-down evita
  entrada flutuante parecer livre, mas não detecta curto a 3,3 V/stuck-HIGH.
- Protocolo aditivo IR1 sem distância fictícia; backend publica kind=infrared,
  distance_mm=null. Interface/avisos ajustados para presença, mantendo HC-SR04
  como alternativa de compilação. Documentação em `docs/infrared-sensor.md`.
- Compilação IR passou; 89 testes Python passaram. Asserções C++ do guard
  ultrassônico e digital compiladas/executadas com g++ no Raspberry: passaram.
- Atualizados backend/interface no Raspberry e gravado firmware IR (323936 bytes)
  a 115200 baud com hash verificado. Firmware de bancada substituído.
- API após instalação: FB2 válido, IR1 válido/livre, latch ainda ativo,
  PWM [0,0,0], RUN falso. Evidência `docs/experiments/ir-deployment-health.json`.
  Nenhum RUN/REARM ou movimento solicitado. Ensaios físicos de presença,
  polaridade, retenção do latch e parada com carga permanecem pendentes.

### 03/12/2026 — Confirmação do usuário sobre sensor infravermelho

- Após instalação, usuário confirmou: “ok, funciona corretamente”. Registrado
  como confirmação funcional observada pelo usuário, sem nova captura instrumental.
- A confirmação não fornece medidas de latência/distância de parada nem detalha
  ensaio de REARM ou movimento com carga. Essas validações quantitativas e os
  testes sequencial/concorrente do trabalho permanecem pendentes.

### 03/12/2026 — Requisito alterado: pausa e retomada após 2 s livre

- Usuário substituiu explicitamente a exigência anterior de novo RUN: agora
  presença deve pausar; após retirar obstáculo e aguardar 2 s, continuar movimento.
  Esta decisão substitui a política de não retomada das entradas históricas.
- Firmware IR exige HIGH contínuo por 2000 ms, mantendo bloqueio local e latch
  até rearmamento. LOW reinicia espera; amostra expirada reinicia qualificação.
  IR1 ganhou sexto campo opcional `clear_remaining_ms`; backend aceita legado
  para leitura, mas não autoriza retomada automática sem o novo campo zero.
- Backend pausa sem cancelar Path/alvo. Congela relógio da trajetória e perfil,
  pausa simulação sincronizada sem descartar referência e invalida PWM enfileirado.
  Quando firmware confirma livre, envia REARM e comandos zero, espera ACK e
  retoma a trajetória com PID/velocidade reiniciados e referência medida.
- STOP manual, perda/invalidade da telemetria, reboot observado durante a pausa
  e falha de arming cancelam; área livre nunca inicia execução inativa/cancelada.
  RUN inicial continua explícito. Operação da garra sem ACK não é repetida às cegas.
- Interface em inglês mostra pausa/contagem/retomada; temporizador nominal do
  playback e intervalos entre passos do Path não avançam durante a pausa.
- Compilação IR passou; 99 testes Python e 9 Node passaram. Testes C++ no Raspberry
  passaram, incluindo 1999/2000 ms, retorno do obstáculo reiniciando a espera,
  dados expirados e wrap do relógio. Testes de backend cobrem preservação de Path,
  handshake, STOP/falha/reboot e invalidação de PWM antigo.
- Atualizados firmware/backend/frontend no Raspberry; aplicação 324048 bytes,
  gravação a 115200 baud com hash verificado. API: IR válido/livre, countdown zero,
  latch ativo, RUN falso e PWM [0,0,0]. Evidência em
  `docs/experiments/ir-auto-resume-deployment-health.json`.
- Não ativado RUN, REARM ou movimento para ensaio físico nesta instalação.
  Retomada com atuadores e repetição de sequência/garra ainda exigem validação
  supervisionada sem alimentação dos atuadores antes de teste mecânico.
  Atualizada documentação `docs/infrared-sensor.md` e requisito da seção 4.2.

### 03/12/2026 — Correção da continuidade do Path repetido após presença

- Usuário relatou: Path em repetição infinita para por presença; após espera,
  volta ao último alvo, mas não segue os passos. Inspeção encontrou uma corrida
  não coberta pelo teste anterior: próximo plano pode terminar durante pausa e
  receber rejeição em start_real_trajectory, encerrando a sequência no navegador
  enquanto backend ainda preserva o alvo anterior. Não capturado trace do evento
  original; correção cobre esse cenário reproduzido nos testes de software.
- API agora responde `physical_deferred` durante pausa ativa. Playback conserva
  pedido/passo e suspende timeout de ACK durante a pausa; envia/reenvia somente
  após retomada. Pedido já aceito não é duplicado; STOP descarta o pendente.
- Estado de pausa atualizado antes dos handlers de playback no navegador.
  Ação de garra ainda não submetida pode receber deferred e aguardar; operação
  submetida com confirmação incerta não é repetida automaticamente.
- 100 testes Python e 13 Node passaram, incluindo três ciclos sucessivos com
  pausa na transição, manutenção do passo, cancelamento por STOP e garra deferida.
- Verificada execução parada antes de atualizar. Instalados backend/playback/app
  e módulo da garra no Raspberry, reiniciado serviço; sem nova gravação da ESP32.
  API confirmou FB2/IR válidos, área livre, RUN falso e PWM [0,0,0]. Evidência:
  `docs/experiments/ir-repeat-path-fix-health.json`.
- Nenhum movimento/RUN acionado pelo agente. Repetição física após pausa ainda
  precisa de reteste pelo usuário com frontend recarregado (Ctrl+F5).

### 03/12/2026 — Instrumentação temporal e primeira coleta passiva na Pi

- Continuação do trabalho acadêmico: adicionado monitor de ciclos do host com
  clock monotônico, buffer de 6000 registros, contadores e API somente leitura
  `/api/diagnostics/timing`. Nenhuma alteração em ganhos, período, prioridade,
  afinidade, firmware ou política de intertravamento.
- Campos: release/início/fim/deadline, período, jitter de liberação, execução,
  resposta, perda de prazo, reset de agenda, idade/sequência de feedback, RUN,
  presença/pausa e simulação. Summary em worker, sem escrita diagnóstica em disco
  no ciclo. Escopo e custo excluído documentados em `docs/timing-measurements.md`.
- Criado coletor `backend/tools/collect_timing.py`: JSONL/CSV/summary, lacunas,
  identificação de sessão/hash de fontes e recusa de misturar reinícios do backend.
- 145 testes Python passaram (2 avisos de depreciação de dependências de testes).
  Cobertos limites do buffer/API, prazos, percentis, coleta incremental, reinício
  e ciclos ociosos sem comandos. Backend instalado com RUN previamente desligado.
- Coleta inicial de 15 s (~15,116 s no coletor): 1504 ciclos, nenhuma lacuna,
  27 deadlines de 10 ms perdidos (1,795%), nenhum reset de agenda. Execução interna
  mediana 0,132 ms/máxima 0,274 ms; jitter p99 18,296 ms/máximo 31,623 ms.
  Período mediano 10,346 ms/máximo 40,545 ms. Valores são observados, não WCET.
- Todos os registros: RUN físico falso, simulação parada, FB2 válido e IR livre.
  Carga de navegador/processos não controlada; amostra curta valida instrumento,
  não estabelece causa nem substitui ensaios A/B. O contador antigo `overruns`
  só detecta atrasos maiores que 50 ms, não todos os deadlines de 10 ms perdidos.
- Resumo/hash e dados brutos compactados em `docs/experiments/host-timing-initial-idle-*`;
  originais descompactados em `backend/data/timing/2026-12-03-initial-idle/` (ignorado).
- Arquitetura rotulada `current_asyncio_backend`, não chamada indevidamente de
  sequencial/concorrente final. P5/P6 e comparação controlada continuam pendentes.
  Reteste físico da continuidade do Path repetido também permanece pendente.

### 03/12/2026 — Referência sequencial implementada e validada passivamente

- Criada `SequentialESP32Serial`: nenhuma thread leitora/escritora/reconexão.
  Aquisição não bloqueante limitada, parser/filtros/ACK compartilhados, controle
  e envio serial executados em sequência pelo ciclo host. API apenas enfileira
  intenções; worker de espera da garra não acessa porta. Cleanup após parar ciclo.
- Limites: 2048 bytes/64 linhas por aquisição, buffer parcial 4096 bytes,
  último PWM, um REARM, uma operação de garra e STOP prioritário. Timeout de
  escrita mantido em 150 ms como no modo atual; reconexão em intervalos de 2 s,
  sem sleep no superloop. Abertura USB/escrita podem exceder o prazo e são medidas.
- Seleção explícita `HOST_ARCHITECTURE=sequential`; padrão mantido
  `current_asyncio_backend`, valores inválidos impedem startup. Modo aparece em
  execution/manifesto de experimento/diagnóstico temporal. Troca exige restart,
  nunca habilita RUN, nunca cria dois donos simultâneos da serial.
- Mesma lógica PID/limites, firmware IR, pausa de presença/retomada 2 s,
  watchdog, Path deferido e STOP. Boot/reconexão descartam intenções antigas;
  timeout antes de submeter garra não pode vazar operação para ciclo posterior.
- Escopo honesto: serial/controle/envio sequenciais no host, não sistema inteiro
  sequencial. HTTP/WebSocket e chamada MuJoCo em worker continuam externos ao
  trecho crítico. Modo atual preservado, não rotulado como versão multiprocessada B.
- Suíte completa revelou duas expectativas antigas: matriz de correia (o teste
  escrevia zero onde a identidade já contém zero) e centro de 90° apesar do perfil
  atual 135°. Ajustados apenas esses testes para realmente perturbar a matriz e
  usar zero/direção do perfil, sem alterar modelo/calibração.
- Resultado final: 278 testes backend passaram; dois avisos de depreciação de
  dependências de teste. Inclui SIL de arming, ACK, garra, sensor, pausa/retomada,
  STOP, falha de escrita, limites de recepção, reconexão e dono único da porta.
- Código instalado na Pi. Validação isolada em 127.0.0.1:8002 com serviço principal
  parado: 20 verificações durante ~10,584 s, 1014 ciclos, FB2/IR válidos e PWM
  zero. Nenhum RUN/REARM solicitado pelo ensaio; apenas inicialização/STOP seguro.
  Zero deadline perdido nessa amostra curta; carga não controlada, não é evidência
  de superioridade frente à coleta anterior nem comparação A/B final.
- Artefatos: `docs/experiments/sequential-idle-validation.json`,
  `sequential-idle-validation-timing.json.gz` e `sequential-validation-restored-health.json`.
  Serviço padrão restaurado: current_asyncio_backend, telemetria válida,
  RUN falso/PWM [0,0,0]. Não alterada permanentemente configuração de arquitetura.
- Documentados seleção, fluxo, limitações e protocolo em
  `docs/sequential-reference.md`; exemplo de ambiente atualizado. P6 concorrente
  multiprocessada, ensaios controlados e demonstração física sequencial pendentes.

### 03/12/2026 — Variante concorrente com transporte serial em processo

- Continuação solicitada: implementado `HOST_ARCHITECTURE=concurrent`, com
  `ProcessESP32Serial`/`ProcessPort` e worker spawn exclusivo da USB. O parser,
  filtros, PID, limites, Path e protocolo continuam compartilhados. Firmware não
  alterado. Padrão continua current_asyncio_backend; modo sequencial preservado.
- Decisão arquitetural explícita: separação serial I/O × controle/API. Parser e
  threads de ponte IPC ficam no pai; gravação ainda no pai. Não declarar implementada
  a proposta inicial de controle/API/registro em três processos.
- IPC limitado: RX 16 chunks de até 256 bytes com contador de descartes, TX 1,
  respostas 2; IDs de resposta, expiração de pedido 250 ms e write timeout 150 ms.
  STOP usa geração independente da fila; comandos antigos/sem autorização do RUN
  são rejeitados. Startup/reconexão não autorizam movimento automaticamente.
- Recepção usa timestamp monotônico capturado no processo serial; parser usa esse
  instante, evitando que atraso IPC rejuvenesça FB2/IR1. Diagnósticos mostram PID,
  estado e descartes; amostras temporais registram PID/descartes do transporte.
- Teste de morte forçada revelou travamento no Event durante shutdown (suítes
  completas interrompidas por timeout). Substituído por flag sem semáforo;
  mutexes de dados têm aquisição limitada a 50 ms. Fechamento faz join/terminate/
  kill e recusa segundo dono se processo não encerrar. Pai morto também é detectado.
- Resultado após correção: 285 testes backend e 13 frontend passaram, com dois
  avisos de depreciação de dependências Python. Testes com processos reais/fake USB
  cobrem STOP, saturação RX, pedido expirado, morte de worker, idade de dados,
  arming/ACK, pausa/retomada IR, garra e encerramento.
- Código instalado na Pi. Ensaio passivo isolado com serviço principal parado:
  backend PID 4248, transporte PID 4258, 20 checks em ~10,666 s e 1018 ciclos.
  Todos com FB2/IR válidos, PWM zero, worker vivo e zero descartes RX. Nenhum RUN
  ou REARM solicitado pelo ensaio. Zero perda de prazo observada nessa amostra
  curta não controlada; não comparar como resultado A/B definitivo.
- Artefatos: `docs/experiments/concurrent-idle-validation.json`,
  `concurrent-idle-validation-timing.json.gz`, `concurrent-validation-restored-health.json`.
  Serviço padrão restaurado e verificado: current_asyncio_backend, RUN falso,
  telemetria válida, PWM [0,0,0]. Nenhuma mudança persistente de modo.
- Documentados diagrama real, escopo, sincronização, limites e seleção em
  `docs/concurrent-reference.md`. Comparação controlada repetida, recursos por
  processo e ensaios físicos supervisionados continuam pendentes.

### 03/12/2026 — Protocolo definido para primeira comparação A/B passiva

- Usuário autorizou realizar a comparação. Escopo explícito: repouso, sem RUN,
  sem movimento/simulação/planejamento, IR livre e telemetria válida. Ainda não
  substitui ensaios físicos de Path, obstáculo e latência de inibição.
- Definidos antes da coleta: 5 pares × 60 s por modo, aquecimento 10 s, ordem
  AB/BA/AB/BA/AB, consultas/recursos a 1 Hz, mesmo código/firmware/ganhos e SO.
  Isolar backend de ensaio em loopback 8002, parar produção antes de abrir USB
  e restaurá-la após encerrar toda a unidade transitória de teste.
- Criados runner `backend/tools/compare_architectures.py` e analisador offline
  `backend/tools/analyze_comparison.py`. Medidas incluem toda a árvore de processos,
  CPU normalizada por núcleo, PSS/RSS distinguidos, temperatura/frequência e
  flags de throttling. Raw timing tem janela monotônica explícita e lacunas.
- Protocolo/limitações em `docs/passive-ab-comparison.md`. Testes do protocolo e
  instrumentação: 15 passaram. Resultados reais ainda não disponíveis nesta entrada.

### 03/12/2026 — Comparação A/B em repouso concluída (5 × 60 s por modo)

- Runner validado previamente com ensaio curto; depois executadas as dez janelas
  completas, aquecimento de 10 s e ordem pareada alternada. Unidade systemd
  transitória com KillMode=control-group isolou todos os processos de ensaio;
  produção parada antes de abrir USB e restaurada por cleanup ao final.
- Tempo total da unidade: 12 min 22,364 s. Cada janela forneceu 6000 ciclos:
  30.000 por modo. Zero lacunas, todos com FB2 válido, IR livre, RUN/simulação
  desligados. Nenhum RUN/REARM solicitado ou movimento ativado pelo ensaio.
- Sequencial: 372/30.000 deadlines perdidos (1,240%); concorrente: 373/30.000
  (1,243%). Jitter p99 10,836/11,812 ms; período p99 14,134/13,522 ms.
  Nenhum reset de agenda >50 ms: o contador antigo sozinho esconderia os misses.
- CPU agregada (backend + descendentes), mediana das médias por run:
  8,51%/38,06% de um núcleo. PSS, mediana das medianas por run: 82,99/98,36 MiB.
  Concorrente custou mais recursos sem ganho consistente de prazo neste repouso.
  Não forçar resultado favorável à concorrência nem generalizar para movimento.
- Idade do feedback p99: 10,774/16,258 ms. Execução interna mediana:
  0,308/0,163 ms, com escopos diferentes; não é medida de latência de atuação.
- Temperatura amostrada 60,861–65,731 °C; flags de throttling início/fim todas
  zero; sem mudanças de árvore de processos nem novos descartes IPC nas janelas.
  Fundo do SO e custo da instrumentação continuam limitações explícitas.
- Mesmo hash central em todos os runs: dd7c8312d0c878705b75bfb902634cfbff1af3c3d0c335facf93eb23646d581b.
  Analisador offline recalculou percentis agrupando ciclos brutos e diferenças
  pareadas, sem média indevida de percentis. Acrescentados quatro gráficos HTML/SVG
  offline após a coleta, sem modificar dados/fontes do controle.
- Artefatos: `docs/ab-idle-results.md`, `docs/experiments/ab-idle-5x60-2026-12-03/`
  (analysis/report/CSV/charts/manifest) e ZIP adjacente com raw/logs/recursos/saúde.
  ZIP 4.922.984 bytes, SHA-256 cc342e1b81255dcf735bfaa7bbcf2b08263f1b50494cadad2f29006ee85af756.
  Originais em `backend/data/timing/ab-idle-5x60-2026-12-03/` (ignorado).
- API após restauração: current_asyncio_backend, backend ativo, telemetria válida,
  RUN falso e PWM [0,0,0]; evidência `docs/experiments/ab-idle-restored-health.json`.
- Validação de ferramentas: suíte completa antes da coleta com 293 testes Python
  passando; após adicionar gráficos, suíte completa final com 294 passando
  (dois avisos de depreciação). Playwright abriu quatro painéis SVG offline com
  lang=en/títulos acessíveis. Analisador final também atualizado na Pi, sem restart;
  nova consulta confirmou serviço padrão ativo, RUN falso/PWM zero.
- Próximos passos: medir impacto do próprio coletor, cenários com carga equivalente
  e ensaios físicos supervisionados de Path/sensor. Repouso não valida PID ativo,
  parada mecânica, distância de parada nem segurança certificada.

### 03/12/2026 — Auditoria de prontidão frente à rubrica registrada

- Usuário perguntou se todos os requisitos da matéria estão atendidos. Avaliação:
  ainda não declarar trabalho completo. Implementações, comunicação, instrumentação
  e comparação A/B em repouso existem; pacote de entrega e validação física seguem
  incompletos. Referência usada: rubrica/roteiro registrados na seção 9.
- Prioridades pendentes: demonstração física supervisionada das duas versões com
  Path e pausa/retomada repetida; evidência temporal da reação ao sensor distinta
  da atualização web; STOP e falhas de USB/rede sem retomada indevida; ensaio de
  boot/rede/hotspot para apresentação. Repouso não evidencia PID sob atuação.
- Entrega: esquema elétrico final real, fluxogramas e tabela de tarefas/períodos/
  prazos/prioridades efetivas/IPC, relatório técnico analisado, slides e roteiro de
  demonstração; congelar revisão e instruções de reprodução sem credenciais.
- A variante concorrente não precisa vencer todos os indicadores; resultado negativo
  deve ser discutido honestamente. Linux soft real-time não significa garantia de
  prazo nem exige inventar uso de RTOS/SCHED_FIFO que não foi implementado.

### 03/12/2026 — Pré-verificação para ensaio físico solicitado

- Usuário informou motores alimentados e autorizou executar o Path para movimento.
  Consulta somente leitura confirmou backend/hardware prontos, FB2 válido, IR
  livre, PWM [0,0,0] e RUN falso, sem avisos. Não foi acionado RUN nem enviado alvo.
- Bloqueio operacional: sequência `twin.poses` é armazenada no localStorage do
  navegador do operador, não no backend. Sem obter os pontos salvos, não há Path
  definido disponível ao agente. Solicitada cópia/exportação dessa sequência;
  não inventar trajetória com motores energizados nem declarar ensaio concluído.

### 03/12/2026 — Ensaio físico parcial do Path informado por imagem

- Usuário forneceu screenshot com Position 1 = [134,3°, 36,8°, 1,4°] e
  Position 2 = [79,5°, 45,1°, −34,5°], ângulos do visualizador. Autorizado
  um ciclo nessa ordem, sem garra, a 10% da velocidade/aceleração, STOP ao final.
  Sem troca de arquitetura com os motores ligados: modo current_asyncio_backend.
- MoveIt aceitou planos a partir da leitura real, durações 13,164 s e 10,106 s.
  Primeira pré-verificação rejeitou antes de RUN uma diferença terminal menor que
  a tolerância do próprio bridge. Verificador inicialmente usava 1e−4 rad;
  alinhado à JointConstraint existente de 0,01 rad (~0,57°), sem alterar bridge,
  alvos ou velocidade. Rejeição inicial preservada como evidência; não houve
  movimento nessa tentativa. Quatro testes do executor passaram.
- Criado executor supervisionado `backend/tools/run_approved_path.py` com opt-in
  --execute, checagem de pose inicial/modelo/alvos, heartbeat, timeout global,
  interrupção por advertência de movimento/chegada e STOP obrigatório. STOP só
  confirmado com duas sequências novas de feedback, PWM zero e RUN falso.
- Tentativa física posterior ativou RUN e recebeu ACK do primeiro plano. Feedback
  registrou aproximadamente 21,21 s ativos e 422 amostras no resultado. Faixas
  medidas (graus dos servos): base 213,89–262,22; ombro 24,33–93,56;
  terceira junta 99,82–133,38. Nenhum comando de garra foi enviado.
- Primeiro alvo planejado: [268,968°, 98,667°, 136,830°] nos servos. Última leitura
  ativa: [261,758°, 92,440°, 132,857°]; erros residuais [7,210°, 6,227°, 3,973°].
  Nas últimas três segundos, nenhuma amostra ficou simultaneamente a ≤2,5° do
  alvo nas três juntas; havia PWM não zero. Não atribuir a causa a PID, atrito,
  carga, limite mecânico ou calibração sem inspeção/medição adicional.
- Backend emitiu arrival_timeout (duração nominal + 8 s). Executor enviou STOP,
  confirmou duas amostras novas de PWM zero/RUN falso e não iniciou Position 2.
  IR permaneceu livre. Não foi concluído o ciclo nem ensaiadas A/B em movimento;
  não registrar esse ensaio parcial como chegada confirmada ou sucesso integral.
- Artefatos: `docs/experiments/user-two-pose-preflight.json`,
  `user-two-pose-preflight-validation-rejected.json.gz`,
  `user-two-pose-physical-result.json.gz`, `user-two-pose-physical-analysis.json`,
  `user-two-pose-post-test-health.json`.
- Nenhum aumento de PWM, alteração de PID ou repetição automática após a falha.
  Próximo passo: inspecionar acompanhamento/limites/carga/calibração e confirmar
  condição física antes de continuar. Autorizações anteriores de somente bancada
  foram substituídas apenas para este movimento explicitamente solicitado.

### 03/12/2026 — Checkpoint Git solicitado pelo usuário

- Solicitado salvar o estado atual no Git: implantação Raspberry/MoveIt, sensor IR,
  pausa/retomada, versões de host, instrumentos, comparação em repouso e ensaio
  físico parcial com suas limitações. Incluir fontes, testes, documentação,
  dependências web locais/licenças e evidências compactadas.
- Credenciais/chaves externas e configurações privadas/calibrações ignoradas não
  fazem parte do checkpoint. Pedido é de commit local, não de push remoto.
- O checkpoint não altera o estado de validação: Path físico incompleto e ensaios
  com movimento nas duas arquiteturas ainda pendentes.

### 03/12/2026 — Remoção do ultrassom dos fontes da ESP32

- A pedido do usuário, removidos de `espcontrol.ino` os modos/flags de ultrassom,
  TRIG/ECHO, ISR, temporização de pulsos, contadores diagnósticos e emissão PROX1/
  PROXD1. Firmware de presença agora contém apenas IR digital GPIO14.
- Removidos cálculo de distância e histerese ultrassônica de `proximity_guard.h`,
  ambientes PlatformIO ultrassônicos e sketch de bancada HC-SR04. Testes do guard
  agora cobrem somente IR; bancada IR não configura mais o antigo GPIO13.
- Preservados comportamento IR, espera de 2 s contínuos livre, latch/REARM,
  watchdog/STOP, garra e formatos FB2/IR1. O campo -1 em IR1 permanece apenas
  como parte do protocolo digital existente, sem medição/cálculo de distância.
  Ambiente padrão sem sensor e ambiente esp32dev_infrared habilitado mantidos.
- Compilação passou nos três ambientes restantes: esp32dev, esp32dev_ir_bench
  e esp32dev_infrared. Asserções C++ IR executadas com g++ no Raspberry passaram,
  sem abrir serial, parar serviço ou gravar placa. Suíte backend: 298 testes
  passaram (dois avisos de depreciação).
- Documentação ativa ajustada; notas HC-SR04 marcadas como histórico. Preservados
  dados de experimentos/relatório e parser legado do backend (fora do escopo ESP).
- Alteração somente em fontes/compilações. Não realizado upload da aplicação,
  restart da ESP32, comando RUN nem movimento; firmware instalado não foi alterado.

### 03/12/2026 — Novo ensaio físico A/B solicitado; bloqueio no pré-check

- Usuário autorizou repetir Path nas duas arquiteturas e ampliar moderadamente
  perto das posições fornecidas, aceitando chegada aproximada. Propostos alvos
  do visualizador [130°,33,8°,4,4°] e [76,5°,48,1°,−37,5°], mantendo 10% de
  velocidade e maior margem da base em relação ao limite. Alvos ainda não executados.
- Pré-check somente leitura encontrou segundo canal ADC saturado em 4095.
  Confirmado em 20 consultas (~2 s): bruto e filtrado sempre 4095; base 134–142,
  terceira junta 2073–2083. Todas com PWM zero e RUN falso. Evidência em
  `docs/experiments/powered-ab-preflight-feedback.json`.
- O extremo ADC pode ser posição real no fim do curso ou problema de medição;
  software sozinho não distingue. Não tratar como pequeno erro terminal nem
  iniciar movimento ampliado antes de confirmar fisicamente a posição do ombro
  e a confiabilidade do feedback. Sem alterar PID/limites ou contornar proteção.
- Nenhum RUN, alvo ou troca de arquitetura enviado nesta solicitação até este
  ponto. Solicitada confirmação visual do operador antes de continuar.

### 03/12/2026 — Confirmação de fim de curso; A/B físico bloqueado por colisão inicial

- Usuário confirmou ombro no limite real. Preparado executor para um ciclo por
  arquitetura com os alvos próximos já anunciados, 10% de velocidade, sem garra.
  Modificações limitadas a ≤5° das posições originais e margem de 5° dos limites
  configurados para os novos alvos; sem aumentar excursão da base rumo ao batente.
- Aceitação aproximada explicitamente autorizada pelo usuário: após duração
  nominal + 1 s, avançar somente com erro terminal ≤8° em cada junta, sem marcar
  chegada exata. Após nominal +3 s sem atender, STOP. Watchdog, intertravamento,
  tracking máximo 10° por 0,5 s e advertências de motor seguem respeitados.
  PIDs/limites/firmware inalterados. Replanejamento de cada passo parte da medição.
- Criado `backend/tools/compare_approved_path.py`, com flags de autorização e
  exclusividade, backend por modo e STOP antes da troca. Alvos aprovados em
  `docs/experiments/powered-ab-approved-poses.json`. Ensaios seriam funcionais:
  poses iniciais medidas não idênticas, sem inferência forte de desempenho A/B.
- Pré-check no modo sequencial falhou antes de habilitar RUN. MoveIt retornou
  Planning failed (error_code=99999). Diagnóstico apenas de planejamento no
  serviço restaurado repetiu a rejeição, pose inicial aproximada do visualizador
  [125,57°,135°,−1,68°]. Nenhum movimento ou RUN enviado nesta tentativa.
- Logs ROS confirmaram contato no modelo entre base_link e link2_1, start state
  in collision e impossibilidade de inicializar a árvore de planejamento.
  Isso é evidência de colisão modelada, não confirmação visual de contato real.
  Não foram desativadas verificações nem inventada pose inicial para contorná-la.
- Unidade transitória encerrou; serviço padrão restaurado com FB2 válido,
  IR livre, RUN falso e PWM [0,0,0]. Concorrente não iniciado após o bloqueio.
- Evidências: `powered-ab-aborted-comparison.json`,
  `powered-ab-aborted-sequential-manifest.json`,
  `powered-ab-aborted-sequential-backend.log`, `powered-ab-planning-rejection.json`,
  `powered-ab-moveit-diagnostic.log` e `powered-ab-restored-health.json` em
  `docs/experiments/`. Pré-check e estado do usuário preservados no histórico.
- Próxima ação requer operador: reposicionar fora da região de colisão com os
  motores desenergizados e braço apoiado, sem forçar engrenagens; ou inspecionar
  modelo/calibração caso o contato modelado não corresponda à geometria real.
  Não declarar ciclo físico A/B concluído nem usar o aborto como medição de movimento.

### 03/12/2026 — Novo posicionamento: Path físico concluído por aproximação nos dois modos

- Usuário informou reposicionamento e pediu nova tentativa. Pré-check: FB2 válido,
  IR livre, PWM zero e sem operador/RUN ativo. Nova pose permitiu planejamento;
  mantidas checagens MoveIt, sem contornar a colisão inicial anterior.
- Executada unidade transitória com um ciclo sequencial e um concorrente, alvos
  [130°,33,8°,4,4°] → [76,5°,48,1°,−37,5°], 10% velocidade/aceleração, sem garra.
  STOP confirmado antes da troca e no final. Firmware e parâmetros PID inalterados.
- Os quatro passos terminaram pelo critério autorizado ≤8° por junta, após duração
  nominal +1 s; nenhum teve chegada exata/estabilizada confirmada pelo backend.
  Sequência completada por aproximação não equivale a validação da precisão.
- Sequencial: 24,147 s/474 mensagens de feedback; erros terminais por junta:
  passo 1 [4,499°,1,628°,3,305°], passo 2 [0,736°,7,769°,−0,692°].
- Concorrente: 26,731 s/516 mensagens; passo 1 [1,563°,6,870°,3,350°],
  passo 2 [−4,260°,4,444°,0,005°]. Valores relativos ao plano e ao ADC/perfil,
  não aferição externa calibrada. Nenhuma ocorrência de pausa por presença.
- Janelas temporais completas: sequencial 2377 ciclos/3 misses, concorrente
  2631/2 misses; p99 jitter 6,775/6,529 ms. Um ciclo por modo, poses iniciais e
  planos de aproximação diferentes: não usar esses tempos como ranking A/B.
- Observação a investigar antes de novos ensaios: ombro estimado em 79,45° ao
  final sequencial e 24,73° no início concorrente, entre STOP e troca de processo.
  Causa não confirmada. PWM zero não prova sustentação mecânica; avaliar carga,
  retenção/freio e feedback. Pico PWM ombro concorrente 255, sem alterar limites.
- Dados/planos/logs em `docs/experiments/powered-ab-two-poses-2026-12-03.zip`
  (666060 bytes; SHA-256 0e73727212f5664355ec6c95ec7acf1fdd6c2e5aea17e60c65c4247109facb9b),
  resumos `powered-ab-two-poses-summary.json`/`powered-ab-two-poses-analysis.json`.
  Relato completo em `docs/powered-path-results.md`.
- Serviço padrão restaurado: current_asyncio_backend, telemetria válida, IR livre,
  RUN falso/PWM [0,0,0], conforme `powered-ab-retry-restored-health.json`.
  Ainda pendem ensaios físicos de sensor/retomada, Path infinito no navegador,
  precisão, sustentação mecânica e comparação repetida com condições iniciais iguais.

### 03/12/2026 — Queda sem torque aceita; pacote documental para revisão

- Usuário esclareceu que o braço pequeno cai quando perde torque e aceitou esse
  comportamento com a área livre. Isso contextualiza a mudança do ombro entre
  ensaios; não é evidência de falha de comunicação. Mantido STOP com PWM zero,
  sem sustentação automática. Documentação distingue inibição elétrica de
  imobilização mecânica, sem alegar segurança universal/certificada.
- A pedido do usuário, criado `docs/entrega-sem0544/`: relatório-base seguindo
  os 13 itens, tabelas de hardware/pinagem/tarefas/prazos/prioridades/filas,
  roteiro de 13 slides e checklist de demonstração e ensaios pendentes.
- Gerados oito SVGs offline: sistema, A, B, malha física, estados IR, sequência
  IR, interfaces elétricas funcionais e resultados medidos. Mermaid e SVG usam
  a mesma definição. Esquema de potência final não inventado: drivers/fontes e
  proteções reais ainda exigem identificação e conferência da montagem.
- `gerar_anexos.py` lê exclusivamente artefatos locais, registra hashes em
  `evidencias.json` e gera anexo HTML em inglês (`lang=en`), exportado para PDF
  pelo Chrome local via Playwright. Não depende de CDN nem acessa o robô.
- Relatório explicita o escopo real: B isola transporte serial, não PID/API;
  A serializa o caminho aquisição/controle/envio, não o sistema inteiro; SQLite
  escreve em thread do pai em ambos. Sem prioridade RT/afinidade garantida.
- Preservada a conclusão negativa do A/B em repouso; ensaio físico tratado como
  funcional, aproximado e com inícios diferentes. Não declarar nova precisão,
  latência sensor→inibição ou validação física de pausa que não foram medidas.
- PDF gerado com todas as imagens locais carregadas. Links Markdown internos,
  XML dos oito SVGs e tamanhos/SHA-256 dos artefatos de evidência verificados.
- Nenhuma operação remota, RUN, reinício de serviço ou gravação de firmware foi
  realizada nesta tarefa documental. Nenhum novo total de testes do controle
  é alegado; alterações deste pacote são documentação/geração offline.
- Faltam identificação acadêmica, conferência da rubrica, especificações elétricas,
  validação sensor/falhas/boot e revisão/congelamento final do repositório. Roteiro
  não equivale a slides finais ensaiados nem a apresentação já validada.

### 04/12/2026 — Nova aquisição com gate de posição inicial; concorrente abortado na preparação

- Usuário pediu nova coleta com a mesma posição inicial e escolheu retorno
  automático. Implementado modo opcional `--matched-start` no comparador e
  preparação no executor, sem modificar PID/PWM/firmware/limites/STOP.
- Protocolo escrito antes do movimento: um ciclo por modo, alvos anteriores e
  escalas 0,1, sem garra, aquecimento em repouso 10 s/modo. Mediana de 30 frames
  definiu referência [81,198°,52,846°,−37,451°] no visualizador. Uma checagem
  curta anterior não satisfez estabilidade; janela de 30 frames preservada.
- Exigidos dez frames novos em ≥0,4 s, amplitude ≤1° por junta e desvio ≤2°
  da referência comum e da partida medida do primeiro ensaio. Checagem repetida
  antes de enviar primeiro plano. Preparação fora da janela; mesmo primeiro
  plano reservado, passos seguintes replanejados do feedback. Não é igualdade
  angular exata ou aferição externa. Não relaxar gate quando o motor não converge.
- Antes da execução, 40 testes direcionados passaram (executor/qualificação,
  presença e transportes). Não foi rodada novamente a suíte completa.
- Sequencial: preparação aprovada em 0,570 s; partida medida
  [81,264°,52,846°,−37,418°]. Dois passos aproximados concluídos; janela medida
  21,352 s, 2136 ciclos/4 misses (0,187%), jitter p99 6,193 ms. Erros terminais:
  passo 1 [4,285°,5,971°,3,490°], passo 2 [−4,453°,3,022°,0,398°].
- Concorrente: preparação com plano de 0,991 s, interrompida após ~9,122 s por
  advertência nativa arrival_timeout, sem iniciar passo medido. Ombro em várias
  leituras perto de 56–57°, fora do gate em torno de 52,846°. STOP respeitado;
  nenhuma tentativa de forçar chegada/ignorar advertência. Causa não atribuída à
  arquitetura. **Não há novo par A/B com posições iniciais equivalentes.**
- STOP confirmado nos dois modos. Serviço padrão restaurado com telemetria
  válida, IR livre, RUN falso/PWM zero. Queda após retirar torque continua
  comportamento aceito; não foi adicionada retenção automática ao STOP.
- Relato em `docs/matched-start-results.md`; protocolo, pré-check, análise e
  manifestos em `docs/experiments/matched-start-2026-12-04/`. ZIP bruto
  `matched-start-2026-12-04.zip`, 327715 bytes, SHA-256
  230beb55479aa5db478e74a8a88b731e043c0169bc75afabb837acbdc941258f.
  Hashes dos executores locais registrados na análise; fonte central temporal
  permanece identificada nos manifestos. Sem nova gravação de firmware.
- Não atualizar tabelas anteriores como se esta tentativa fosse comparação
  completa. Novo par exige pose inicial/preparação mais reproduzível sob
  supervisão; não repetir acionamento automaticamente após a falha.

### 04/12/2026 — Conferência de ganhos após pergunta do usuário

- Sem RUN/movimento, lidos o arquivo físico persistido na Pi e o feedback atual:
  Kp [16,18,16], Ki [0,1;0;0,1], Kd [0,02;0,02;0,02], iguais ao pré-check
  de 30 frames da nova tentativa. Ki=12 é do domínio de simulação, não físico.
- Ambos os backends carregam o mesmo `backend/physical_pid_config.json` no
  startup. Não foram alterados ganhos ou executado novo ensaio nesta conferência.
- Identificada lacuna: amostras compactadas do executor não preservaram o campo
  physical_pid; SQLite de teste tem tabelas runs vazias. Não afirmar snapshot
  independente dos ganhos em execução em cada modo; a evidência disponível é
  arquivo persistido, pré-check e estado atual. Próxima coleta deve preservar
  ganhos efetivos e validar igualdade antes de RUN para auditoria direta.
- Resultado em `docs/experiments/matched-start-2026-12-04/pid-verification.json`
  e nota em `docs/matched-start-results.md`. Ganhos corretos em relação ao arquivo
  não significam sintonia/chegada estabilizada comprovadas para a carga atual.

### 04/12/2026 — Extremos da última junta com margem: planejamento bloqueado

- Usuário autorizou testar `relink2` em 5° e 265° no atuador (−130°/+130° no
  visualizador), a partir da referência [81,198°,52,846°,−37,451°], mantendo
  referências de base/ombro e proteções. Nenhum ganho foi alterado.
- Executado somente pré-check via HTTP/MoveIt, com escalas 0,1. Preparação da
  pose atual à referência aceita pelo planner, nominal 10,246 s, não executada.
  Referência→mínimo rejeitado (99999); mínimo→máximo rejeitado (−2).
- Logs confirmaram colisão modelada base_link/gripper_1 no objetivo mínimo e
  no início do trecho seguinte. Tentativa interna de ajuste do start pelo
  MoveIt não gerou plano válido. Não se aceitou nem enviou plano rejeitado.
- Não inferir contato físico confirmado nem inacessibilidade do máximo isolado:
  o trecho ao máximo foi solicitado a partir do mínimo inválido; trajetória
  direta referência→máximo não foi validada independentemente nesta tentativa.
- Nenhum RUN, PWM, movimento, reinício, troca de modo ou flash. Estado final do
  serviço padrão: telemetria válida, IR livre, RUN falso e PWM [0,0,0]. Não há
  dados temporais de atuação/precisão nem novo par A/B deste pedido.
- Evidências em `docs/experiments/last-joint-sweep-2026-12-04/` e ZIP de mesmo
  nome, incluindo diagnóstico ROS. Relato `docs/last-joint-sweep-results.md`.
  Próxima tentativa exige faixa ou pose inicial livre de colisão, sem ignorar
  a checagem. Discrepância real/modelo exige conferir geometria/calibração.

### 04/12/2026 — Nova pose permite varredura; STOP por desvio do ombro

- Usuário pediu testar novamente. Pré-check constatou nova pose no visualizador
  [82,879°,−4,154°,−96,099°], com IR livre, feedback válido, PWM zero e sem
  operador/RUN. Usada como referência desta tentativa; não é a pose anterior
  [81,198°,52,846°,−37,451°] nem nova comparação A/B de partidas equivalentes.
- Planejados dois alvos relink2 de 5° e 265° (atuador), mantendo base/ombro no
  corredor ±0,5° da referência. Ambos aceitos pelo MoveIt, nominais
  6,330/45,790 s, escalas 0,1. Sem garra ou replanejamento durante movimento.
- Executor ganhou validação opcional de varredura, verificação dos ganhos antes
  de RUN e durante feedback, snapshots physical_pid nas amostras, guard de
  base/ombro >2° por 0,5 s e faixa medida da última junta 2°–268°. Planejamento
  validado em 5°–265° com tolerância numérica 0,01°. Sem alterar PID, mínimo de
  PWM, firmware ou proteções. 42 testes direcionados passaram antes da execução.
- Ensaio funcional no serviço atual current_asyncio_backend, sem reinício/troca
  de arquitetura. Passo mínimo aceito por aproximação em 7,335 s: endpoint do
  plano 5,499°, feedback 7,978°, não chegada exata. Durante trecho ao máximo,
  STOP pelo guard de base/ombro. Última amostra ativa indica ombro −6,297° vs
  −4,154° (−2,143°), base com +0,099°. Causa não atribuída sem investigação.
- Varredura incompleta: faixa ativa estimada da última junta 7,648°–217,582°;
  alvo máximo 265° não atingido. Duração total incluindo STOP 46,454 s, não
  duração de ciclo concluído. Picos absolutos PWM [0,64,151].
- 896 feedbacks, todos com ganhos físicos esperados: Kp [16,18,16],
  Ki [0,1;0;0,1], Kd [0,02;0,02;0,02]. Nenhuma pausa de presença. Janela temporal
  completa de 4620 ciclos/12 misses (0,260%), jitter p99 7,211 ms; sem CPU/PSS.
- STOP confirmado. Serviço padrão permaneceu ativo, feedback válido, IR livre,
  RUN falso e PWM zero. Nenhum ganho aumentado/guard relaxado, novo flash ou
  repetição automática após a falha. Descida por gravidade segue aceita no STOP.
- Relato `docs/last-joint-sweep-retry-results.md`; dados em
  `docs/experiments/last-joint-sweep-retry-2026-12-04/`; ZIP bruto 744733 bytes,
  SHA-256 c0b8ecee197bf0af38a3f0f4724f8af68d0e838904b9a0f4285a2ce649c8149f.
  Não rotular como par A/B, chegada exata ou validação de curso mecânico total.

### 04/12/2026 — Solicitação de reproduzir Path real; passagem a 50% concluída

- Usuário criticou lentidão e pediu executar como o Path, fornecendo imagem de
  três poses [0,5°,0°,−122,2°], [0,5°,0°,0,8°], [0,5°,0°,125,3°] e autorizando
  velocidade 50%. Anunciados intervalo padrão 1 s, uma passagem e movimento
  inicial também da base para 0,5°. Números copiados da imagem arredondada,
  não exportação dos valores completos do navegador original.
- Criado `backend/tools/run_browser_path.py`: Chrome real acessa /urdf da Pi,
  contexto novo sem alterar armazenamento do usuário, cadastra Path/velocidade,
  pré-valida planos e clica nos próprios botões RUN e Path. Captura WebSocket
  passiva e planos HTTP reais; sem mocks nem envio Python de trajetórias.
  Protegido por --execute. Onze testes JS direcionados de playback/pausa e
  configurações passaram antes do ensaio; não é suíte completa.
- Pedidos nativos confirmados com velocidade e aceleração 0,5. Fluxo nativo
  replaneja cada ponto e avança no nominal com delay 1 s; não foram adicionados
  os critérios externos de nominal+1 s, erro ≤8° ou guard de desvio do executor
  anterior. Proteções nativas, PID, limites, watchdog e IR inalterados.
- Serviço current_asyncio_backend, sem troca/reinício. Simulação simultânea
  padrão ligada. Cinco módulos de frontend consultados após o ensaio têm bytes
  iguais às fontes locais. Três ACKs físicos e indicação sequence finished;
  tempo de cliente clique-Path→fim 21,064 s; planos nominais 8,860/4,770/4,867 s.
- Nenhum estado complete observado nas trajetórias ativas; últimos estados
  settling. Última terceira junta estimada −122,143°/−0,297°/+117,857° no
  visualizador; último erro da terceira vs plano +7,341°. Desvios de base
  também preservados nas tabelas. Sequência concluída não significa chegada
  exata, precisão externa ou percurso real igual ao plano.
- 415 feedbacks, todos com physical_pid esperado: Kp [16,18,16], Ki [0,1;0;0,1],
  Kd [0,02;0,02;0,02]. Picos PWM [87,60,193], nenhuma pausa de presença.
- Resultado temporal negativo: janela do host com 1799 ciclos/1736 misses
  (96,498%) e 53 resets de agenda; jitter p99 48,967 ms, execução mediana
  11,593 ms. Carga com simulação é diferente da comparação em repouso; não
  atribuir causalidade sem perfilamento nem confundir rapidez com deadline.
  Sem CPU/PSS ou subtração de clocks absolutos Pi/navegador.
- STOP pelo botão RUN ao fim e confirmado em feedback posterior; saúde final
  válida, RUN falso/PWM zero. Sem flash, ajuste de ganhos ou retenção no STOP.
- Evidências `docs/experiments/browser-path-50pct-2026-12-04/`, relato em
  `docs/browser-path-50pct-results.md`. ZIP 1377031 bytes, SHA-256
  af9c7b4e13ea362ed900b53701ab803f91ff4f34a77f6fa9e05194331eac5514.
  Ensaio funcional de uma passagem, não novo par sequencial/concorrente.

### 04/12/2026 — Par A/B com Path real a 50% e partidas equivalentes concluído

- Usuário autorizou repetir nas arquiteturas sequential e concurrent. Mesmo
  Path da imagem [0,5°,0°,−122,2°]→[0,5°,0°,0,8°]→[0,5°,0°,125,3°], escalas
  0,5, intervalo 1 s, uma passagem por modo, sem garra/repetição. Contextos novos
  de Chrome clicam RUN/Execute Sequence reais, sem mocks ou timers substitutos.
- Preparação pelo botão individual Position 1, excluída da medida. Gate de dez
  frames novos/≥0,4 s/amplitude≤2° por junta, vizinhança≤8° do alvo de preparo;
  no segundo modo também ≤2° da partida do primeiro. Posição revalidada antes
  do clique. Sem guard externo de desvio/nominal+1 s durante o Path nativo.
- Primeiro modo partiu de [4,846°,1,681°,−122,407°]; segundo de
  [5,044°,1,286°,−121,615°]. Diferenças [+0,198°,−0,396°,+0,791°], também
  presentes nos primeiros pontos dos planos nativos. Máximo 0,791°<2°:
  equivalência aproximada pelo ADC, não igualdade angular exata/calibrada.
- Ganhos físicos iguais em todos os feedbacks e entre modos, Kp [16,18,16],
  Ki [0,1;0;0,1], Kd [0,02;0,02;0,02]. Modelo e hash central
  dd7c8312d0c878705b75bfb902634cfbff1af3c3d0c335facf93eb23646d581b iguais.
  Aquecimento 10 s/modo, simulação simultânea ligada em ambos, sem flash/PID novo.
- Unidade transitória systemd com único dono USB, supervisão via stdin do cliente
  de navegador, encerramento do grupo e restauração do serviço em trap. Código
  `serve_browser_comparison.py`; cliente `run_browser_path.py` recebeu opções
  de arquitetura/preparo/referência. Onze testes JS direcionados passaram e
  scripts compilaram sintaticamente; sem alegação de nova suíte completa.
- Sequencial: lista temporizada 12,720 s, 3 ACKs; concorrente 12,897 s, 3 ACKs.
  Primeiro passo curto pois preparação já se aproximou de Position 1; não usar
  redução frente aos 21,064 s do modo padrão como ganho de arquitetura.
- Não observado complete em nenhum dos seis passos; últimos estados settling.
  Erro final da última junta vs plano +6,659°/+6,846°, base com erro residual
  próximo de 4–5°. Equivalência das partidas não prova precisão dos alvos.
  Nenhuma pausa de presença; não é teste físico de IR.
- Janela temporal medida completa, excluindo preparo: A 1251 ciclos/994 misses
  (79,456%), 3 resets; B 923/906 (98,158%), 66 resets. Jitter p99
  38,881/49,661 ms; execução mediana 8,228/13,973 ms. Menos misses absolutos
  em B não é melhora, pois há menos ciclos e fração maior. Sem CPU/PSS.
  Carga com simulação difere do repouso; causas exatas exigem perfilamento.
- Um par sequencial→concorrente, não série contrabalançada nem ranking universal.
  Replanejamento nativo significa planos não inteiramente idênticos. Duração
  do cliente e ciclos do host usam relógios próprios, sem subtração entre clocks.
- STOP confirmado nos dois; padrão restaurado pronto/telemetria válida/IR livre,
  RUN falso/PWM zero. Nenhum ajuste de retenção: queda no STOP continua aceita.
- Resultados `docs/browser-path-ab-50pct-results.md`; dados/protocolo/CSV/gráfico
  em `docs/experiments/browser-path-ab-50pct-2026-12-04/`. ZIP 2576263 bytes,
  SHA-256 bd7e7f9f089fbb76154f8d7ab56de2add8c4227d50c324f0122c9fc3feea8043.
  Analisador offline `backend/tools/analyze_browser_path.py` registra próprio
  hash e verifica gates/ganhos/fonte/STOP. Relatório-base atualizado; anexo PDF
  anterior explicitamente histórico, não refeito como se incluísse novos dados.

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
