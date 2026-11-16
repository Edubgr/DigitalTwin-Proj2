# Correções de confiabilidade e reprodução dos ensaios

## Atualização e execução

1. Instale as dependências e reinicie o backend:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
   .\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --reload
   ```

2. Atualize o serviço MoveIt apontado por `MOVEIT_URL` com a imagem nova.
   No Compose deste projeto, o comando é `docker compose up -d --build`.
   O backend agora rejeita uma ponte antiga ou um modelo/cena incompatível.

3. Para usar controle físico, grave o firmware atualizado. O build reproduzível é:

   ```bash
   pip install platformio==6.1.18
   pio run -e esp32dev
   pio run -e esp32dev -t upload
   ```

   Use Python 3.10/3.11 para esse ambiente de build, como no build validado.
   Instale PlatformIO em um ambiente próprio: suas dependências de ferramentas
   não precisam ser misturadas às do servidor FastAPI.

4. Recarregue as páginas com Ctrl+F5. `FB` legado continua disponível para
   observação, mas **RUN físico requer o protocolo FB2**.

O firmware foi compilado para o alvo `esp32dev`, com plataforma/core e biblioteca
de servo fixados em `platformio.ini`. Há compatibilidade de API LEDC para core
2 e 3; o build embarcado validado usa o core 2 fornecido pela plataforma fixada.

## Correções operacionais

### Telemetria e comunicação

- Abertura da porta, primeira leitura, validade da leitura e prontidão para RUN
  são estados distintos. O valor inicial do buffer não é medição válida.
- `FB2` contém sequência, relógio do dispositivo, ADCs brutos, ID do último
  comando aplicado, PWM aplicado e código de falha.
- Quadros duplicados/fora de ordem não rejuvenescem a telemetria. Há tratamento
  de rollover de 32 bits, reinício de sessão e validade de 250 ms.
- O relógio do ESP32 é relacionado ao relógio local por uma estimativa de offset.
  `time_quality` informa que essa relação é estimada, não uma sincronização
  metrológica do atraso USB. Aquisição, recepção e instante efetivo da média
  móvel são registrados separadamente.
- As escritas são feitas em um worker com fila de último comando, sem bloquear
  o event loop. Coalescências são contadas. STOP invalida comandos pendentes.
- Retorno de escrita incompleta e timeout de envio deixam a conexão inelegível
  para controle. A falta de progresso de ACK também interrompe RUN.
- O STOP moderno desarma o dispositivo; não deixa um heartbeat zero armado
  esperando expirar quando o sistema está ocioso.
- Não há estado de fault latched nem botão de reset. Leituras válidas novas
  recuperam automaticamente a disponibilidade da comunicação. A habilitação aguarda um filtro
  inteiro de amostras novas após ACK; até lá só transmite heartbeat zero. A
  garra aguarda essa confirmação e vincula a escrita à geração de RUN e ao dono,
  impedindo um comando assíncrono antigo de atravessar STOP e uma nova habilitação.
- A reconexão inicial e posterior é automática, inclusive quando o cabo só é
  conectado depois de iniciar o backend.

O protocolo é:

```text
PC → ESP32: CMD2,id,m1,m2,m3
PC → ESP32: STOP
ESP32 → PC: FB2,seq,millis,adc1,adc2,adc3,ack_id,pwm1,pwm2,pwm3,reserved_zero
```

O firmware usa parser incremental não bloqueante, limite de trabalho por loop,
timeout de quadro parcial de 50 ms e timeout de comando de 250 ms. O watchdog e
quadros parciais zeram os comandos, sem criar bloqueio persistente. O próximo
comando válido pode ser aceito sem reset. O backend mantém RUN desligado após
perda de comunicação; com leituras válidas, basta habilitar RUN novamente.
O último campo FB2 permanece em zero para compatibilidade do formato.
A mensagem READY inclui versão do protocolo e MD5 do sketch gravado.

### Referências, execução e sessões

- No dashboard, `CONTROL / CHART` habilita ou desabilita o controle da junta e
  sua curva. Desmarcada, a junta recebe PWM zero no robô e na simulação, inclusive
  sem compensação de gravidade. A física permanece livre; não é uma trava de pose.
  O estado é compartilhado pelo backend e somente o operador ativo pode alterá-lo.

- Calibração fica no perfil, por junta: `zero_degrees`, `direction`, limites
  físicos, `adc_at_min` e `adc_at_max`. Os sliders somente restringem a janela
  operacional: mover essa janela não modifica a conversão angular.
- Habilitar RUN começa sustentando a pose medida, em vez de aplicar alvos antigos
  ou zero. No dashboard, um alvo solicitado é acompanhado por referência com
  limites de velocidade/aceleração, após essa habilitação.
- O backend recebe e executa a trajetória física inteira. O navegador deixou de
  enviar seus pontos por temporizadores. O início precisa ser compatível com a
  medição atual e o plano precisa usar a versão atual do modelo.
- Cada execução física tem `run_id` e fase. Conclusão exige erro até 2,5° e
  velocidade medida até 3°/s em dez amostras novas consecutivas. Timeout de
  acomodação e motor sem movimento sob comando geram avisos sem cancelar o
  movimento. A confirmação de chegada física é separada do avanço temporizado
  dos comandos da sequência.
  Falhas de comunicação/telemetria continuam desligando os motores.
- Em comandos manuais RUN, a fase de acomodação libera a interface para planejar
  e enviar o próximo comando. O backend continua perseguindo o alvo anterior até
  receber o novo plano, sem declarar uma chegada não confirmada. Um plano novo
  é calculado a partir da posição medida para habilitar Execute novamente.
  A espera da interface é limitada à duração nominal, sem pausa adicional, mesmo se o
  feedback de acomodação atrasar. Execute Sequence percorre as ações na ordem
  salva: aguarda a chegada ou o prazo nominal de cada caminho e segue
  para a próxima ação. Chegadas não confirmadas geram avisos por etapa, sem serem
  registradas como sucesso físico. Cada novo caminho parte da última medição.
- Na simulação, a interface também é liberada ao terminar o tempo do caminho,
  sem esperar a tolerância estrita de posição/velocidade da confirmação física.
  Durante um comando manual, sliders de posição e TCP permitem preparar a próxima
  meta; ela é planejada ao liberar o caminho atual, sem sobrescrever a edição.
  O planejamento dos sliders aguarda 5 segundos após soltar o controle; manter
  o slider pressionado não inicia a contagem. Uma nova edição reinicia o prazo.
- O prazo de controle físico avisa sobre atraso superior a cinco ciclos (50 ms),
  sem cancelar a execução. O watchdog independente do ESP32 permanece ativo.
  Na simulação, o real-time factor é exposto para diferenciar tempo simulado
  de tempo real. O passo numérico não é aumentado silenciosamente.

### Avisos por componente

- Dashboard e viewer exibem somente avisos essenciais e concisos em inglês:
  motor sem movimento e indisponibilidade de telemetria, simulação, controle ou
  registro. Avisos de prazo, chegada não confirmada e detalhes técnicos de
  diagnóstico ficam fora da interface; os detalhes permanecem no backend/API.
  Serviços de backend são reiniciados automaticamente após exceções.
- Falhas de gravação encerram somente o registro incompleto, sem interromper os
  motores. Erros numéricos da simulação isolam o simulador e não param o controle
  físico. Os avisos não transformam trajetórias incompletas em concluídas.
- STOP, perda do operador, telemetria inválida e falta de confirmação/comunicação
  serial continuam interrompendo o comando físico.
- A sessão que inicia a execução é sua proprietária. Outras conexões observam;
  fechar um observador não para o equipamento. Perda/timeout de heartbeat do
  proprietário interrompe a execução. STOP explícito continua disponível.
- Heartbeats do viewer/dashboard são enviados a partir dos eventos de feedback,
  sem depender de `requestAnimationFrame`. A lease é de 3 s.
- A revisão do planejamento é invalidada ao editar alvo/limites. Respostas
  obsoletas são descartadas e o último alvo é replanejado.
- O salvamento PID é preparado em objetos separados; a aplicação dos novos
  ganhos ocorre após a persistência bem-sucedida e respeita a posse da sessão.

## Modelo único e controladores

`GET /api/model` fornece nomes, limites, calibração e árvore visual do URDF:
elos, origens, eixos, juntas fixas, TCP e geometrias. O viewer constrói as três
cópias dessa árvore; as constantes geométricas manuais foram removidas.
Poses novas também guardam o hash cinemático e não são executadas em um modelo
incompatível. Poses legadas sem esse campo permanecem legadas.

A verificação do MoveIt compara juntas, base/TCP, transformações/inércias do
URDF e hashes das malhas visuais e de colisão. O plano e a sincronização ROS
carregam a identidade do modelo. Uma ponte sem IK/planejamento prontos não é
mostrada como pronta. `GET /api/health` expõe tarefas, serial, simulador e storage;
falha de tarefa em segundo plano retira a execução ativa.

Há dois bancos PID independentes:

| Banco | Inicialização | Uso |
| --- | --- | --- |
| Virtual ideal | 16 / 12 / 0 | PID contínuo e estudos de dinâmica |
| Físico / réplica | 2 / 0 / 0,02, salvo separadamente | Controle físico e réplica |

O segundo conjunto é um fallback de software, **não uma sintonia física medida**.
`physical_pid_config.json` é uma configuração local, separada de `pid_config.json`.

O modo `hardware_replica` reproduz quantização ADC, média móvel de três amostras,
PID inteiro, histerese e piso de PWM do controle físico. A compensação de gravidade
do ideal não é aplicada nesse modo, pois não existe no controlador físico atual.
Em Real + simulação, a referência limitada enviada aos dois é a mesma.

O perfil continua marcando sensores/atuadores como não calibrados. Preencha os
valores a partir de medições antes de afirmar fidelidade preditiva do equipamento.

## Ambiente, contato e carga

Configuração opcional no perfil, carregada ao reiniciar o backend:

```yaml
contacts_enabled: true
stop_on_contact: true
environment:
  - name: table
    size: [0.8, 0.8, 0.04]       # dimensões completas [m]
    position: [0, 0, -0.04]     # frame da base
    rpy: [0, 0, 0]             # radianos
payload:
  mass: 0.05                  # kg
  size: [0.03, 0.03, 0.03]    # caixa rígida aproximada
  link: tool0
  position: [0, 0, 0]
  rpy: [0, 0, 0]
  com: [0, 0, 0]
```

As caixas são exibidas no viewer e sincronizadas com a PlanningScene do MoveIt.
A carga é anexada ao link configurado no planejamento e acrescenta massa,
centro de massa e inércia de caixa ao MuJoCo. A cena tem hash próprio e precisa
ser confirmada pela ponte antes de planejar.

Contato é opt-in para não mudar silenciosamente as condições dos ensaios antigos.
Quando habilitado, o MuJoCo mantém as geometrias de colisão do URDF. A parada
opcional por contato preserva o estado para diagnóstico. A PlanningScene usa
os obstáculos/carga configurados mesmo se o contato dinâmico estiver desligado.

Esses são modelos rígidos aproximados. A massa da carga não é inferida do servo;
objetos externos inseridos por outros nós ROS não são importados automaticamente;
os dedos da garra continuam sem articulação/medição de contato próprias.

## Registro e replay

- SQLite/WAL em `backend/data/experiments.sqlite` (ou `EXPERIMENT_DB`), com worker
  de escrita e fila limitada. Falhas de registro interrompem o experimento.
- Manifesto com perfil, URDF expandido, árvore visual, calibração, ganhos dos dois
  bancos, configurações, dependências, hashes do software/firmware e identidade do
  sketch. As malhas são arquivadas e deduplicadas por hash, não só referenciadas
  por um caminho que pode desaparecer.
  Sessões encerradas não recebem eventos de uma execução posterior.
- Amostras com ADC bruto, sequência/tempos, PWM solicitado e confirmado, referência
  física limitada, resposta simulada e eventos de configuração/pausa/falha.
- O CSV inclui ganhos e qualidade temporal. A exportação JSON contém a sessão
  completa, artefatos em Base64, métricas e indicador `recording_complete`.
- `/api/experiments` lista sessões; `/api/experiments/{id}` recupera uma sessão.
- RMSE e máximo resíduo só usam amostras reais válidas com correspondência temporal
  disponível (até 20 ms). O resultado também expõe quantas amostras são comparáveis.

Replay offline do modelo usando os PWM arquivados:

```bash
python backend/tools/replay_experiment.py experiment-ID.json
```

O replay verifica os hashes, restaura modelo/ativos/estado e informa o erro de
reprodução. Ele reproduz o cálculo do modelo; não valida o braço físico e não
abre serial. Para comparar a previsão com o equipamento ainda são necessários
ensaios reais separados dos dados usados na identificação.

## Verificação

```bash
python -m pytest -q
python frontend/tests/smoke_browser.py
python frontend/tests/dashboard_layout.py --check
python backend/tools/audit_twin.py
node backend/tools/audit_viewer.mjs
python backend/tools/audit_stale_plan.py
```

Os probes antigos agora verificam as correções: calibração invariável, descarte
de plano antigo, ausência de amostra falsa, falha serial, sustentação inicial e
distinção proprietário/observador. Testes de software-in-the-loop exercitam FB2,
ACK e chegada/falha física sem simular um navegador enviando pontos.

Há workflow para Python, navegador, firmware e integração ROS. O job ROS é
manual por consumir mais recursos. Os testes C++ executam o sketch real com
stubs de GPIO/serial/relógio para verificar watchdog, quadros parciais, parser,
servo e PWM aplicado. A compilação embarcada não substitui ensaio no ESP32.

Na verificação local final passaram **216 testes Python**, o smoke test Chrome,
o layout em dez resoluções e os probes dos defeitos da auditoria. O firmware
compilou para ESP32; os testes C++ passaram nos dois ramos da API LEDC. O
container ROS foi reconstruído e uma integração real confirmou modelo, malhas,
cena e carga de 0,05 kg, além de gerar um plano com 17 pontos.

### O que continua exigindo equipamento/dados

- Calibração real de sensores, motores, montagem, cargas e atrasos.
- Verificação de parada, níveis elétricos, temporizadores PWM e limites mecânicos
  no hardware específico.
- Identificação e validação em trajetórias/cargas reservadas, com tolerâncias
  definidas para o uso pretendido.
- Captura automática de objetos/estado da garra, se o objetivo for manipulação.
