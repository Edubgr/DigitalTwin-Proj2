# Avaliação técnica do digital twin

> Este documento registra a auditoria inicial. As correções de software e seus
> novos contratos estão em [correcoes-confiabilidade.md](correcoes-confiabilidade.md).
> Os probes de reprodução foram atualizados para verificar o comportamento
> corrigido; as medições físicas e a validação preditiva continuam sendo etapas
> experimentais, não conclusões dos testes de software.

## Situação após a implementação

| Achados | Situação |
| --- | --- |
| A01–A05, A07–A11, A13, A16–A18 | Correções de software implementadas; regressões e comandos de verificação em `correcoes-confiabilidade.md` |
| A06 | Calibração individual configurável e ganhos separados; valores medidos ainda necessários |
| A12 | Sequência, relógio de dispositivo, offset estimado e data efetiva do filtro implementados; precisão USB exige ensaio |
| A14 | Sessões completas, resíduos/RMSE e replay implementados; validação preditiva depende de dados físicos reservados |
| A15 | Ambiente/carga comuns e contatos opcionais implementados; aquisição automática de objeto e articulação dos dedos continuam específicas do equipamento |

## Parecer

A aplicação é um **protótipo funcional de gêmeo digital**, com uma boa base
de visualização, planejamento e simulação dinâmica. Sua capacidade de prever
o comportamento do equipamento físico **ainda não foi validada**.

O principal trabalho agora é fechar a cadeia de confiança:

```text
medição válida e calibrada → estado com tempo conhecido → comando rastreável
→ modelo equivalente ao equipamento → comparação quantitativa independente
```

Uma resposta suave no MuJoCo demonstra o comportamento do modelo e de seu
controlador. Não demonstra, por si só, a resposta do braço real.

## Escopo e método

- Revisão do firmware, serial, controle Python, simulador, URDF/perfil,
  viewer, dashboard, ponte MoveIt, Docker e testes.
- Execução de **181 testes Python**, todos aprovados.
- Execução do smoke test Chrome: dashboard, PID, física, CSV, viewer,
  fantasma, gráfico, reconexão, pausa e tamanhos de tela aprovados.
- Experimentos adicionais com serial falsa, funções reais do JavaScript
  e um planejamento MoveIt simulado e deliberadamente atrasado.
- Dependências Python verificadas com `pip check`: sem conflitos encontrados.
- Nenhum ensaio físico foi feito. O Compose deste projeto estava sem
  serviços em execução; o ROS/MoveIt real não foi validado nesta avaliação.
- Não foi feita compilação do firmware; `arduino-cli`/PlatformIO não foram
  localizados no ambiente consultado.

Os exemplos abaixo distinguem **defeitos reproduzidos**, **problemas
identificados por inspeção** e **limitações que exigem medição física**.
Os novos scripts de auditoria apenas observam e reproduzem comportamento;
não corrigem a lógica da aplicação nem enviam comandos a hardware real.

## Pontos fortes existentes

- Dinâmica articulada usa massas, centros de massa e inércias do URDF,
  incluindo a contribuição da garra fixa.
- Testes de pêndulo verificam gravidade e aceleração analítica.
- Trajetórias virtuais são amostradas no relógio do backend.
- Referência, medição real e resposta dinâmica possuem representação separada.
- Perfil externo identifica calibração angular e parâmetros estimados dos motores.
- Ganhos PID são validados e persistidos atomicamente.
- Existem testes de histerese, saturação, protocolo, reconexão, pausa,
  persistência, dinâmica e interface.
- O sistema informa que os atuadores não estão calibrados e que a confirmação
  da garra não equivale à confirmação de conclusão do movimento.

## Prioridade P0 — corrigir antes de confiar na execução física

### A01. Limites do viewer alteram a calibração física — reproduzido

**Fonte:** `frontend/static/js/viewer/app.js:219–245`.

As conversões `jointToRealMotorDeg()` e `realMotorToJointDeg()` dependem de
`state.limits`. Editar o intervalo operacional muda a origem angular usada
para comandar e interpretar o equipamento.

Experimento com as funções reais:

| Situação | Referência | Comando motor |
| --- | ---: | ---: |
| Janela da base `[-90°, 90°]` | 0° URDF | 90° |
| Janela da base `[-90°, 0°]` | 0° URDF | 135° |

A mesma leitura de motor em 90° passa a aparecer como −45° URDF na segunda
janela. O perfil do simulador continua usando motor 90° = junta 0°.

**Correção:** uma única transformação calibrada, por junta, compartilhada
por hardware, backend, viewer e ROS. Limites somente aceitam/rejeitam uma
referência; não redefinem ganho, offset ou sinal da calibração.

### A02. Porta aberta é tratada como medição válida — reproduzido

**Fontes:** `backend/serial_manager.py:180–209,279–290`;
`backend/control.py:13–15,62–64,152–168,205–206`.

Não há timestamp da última leitura válida, contador de sequência ou prazo
de validade do feedback. `connected` considera porta aberta e thread ativa.

Na reprodução, antes do primeiro pacote `FB`, o backend informou robô
conectado e posições `[180°,180°,180°]`, calculadas a partir do buffer
inicial zerado. Avançando os relógios de teste em 60 s sem novos pacotes,
o estado continuou válido com as mesmas posições.

**Correção:** separar conexão, primeira amostra, qualidade e freshness;
registrar sequência, instante de aquisição/recepção e idade. Leitura
inexistente ou expirada deve retirar a elegibilidade do controle físico.

### A03. Falta timeout de comando no ESP32 — identificado no firmware

**Fonte:** `espcontrol.ino:161–241,340–399`.

Os últimos `cmd1/2/3` continuam sendo aplicados no loop. Não existe timeout
desde o último comando válido. A parada por desconexão do WebSocket ocorre
no Python e não cobre o encerramento abrupto do processo ou a perda do link.

Além disso, `readStringUntil('\n')` é bloqueante e pode interromper o ciclo
de feedback enquanto espera completar uma linha.

**Correção:** parser não bloqueante, timeout local de comando, comando de
parada/falha explícito e estado de falha reportado ao backend. Ensaiar perda
de USB, processo encerrado e linhas incompletas no equipamento.

### A04. Habilitar RUN pode usar referência antiga/zerada — reproduzido

**Fontes:** `backend/control.py:66–75`;
`frontend/static/js/viewer/robot-modes.js`, função `toggleRun()`.

`enable()` ativa o PID com os alvos existentes. No viewer, a pose visual
é atualizada a partir da leitura, mas essa leitura não é enviada como alvo
de sustentação antes de habilitar o controle.

Na reprodução, medições de aproximadamente 89,98° e alvos iniciais de 0°
produziram primeiros comandos `[-255,-255,-255]` após habilitar.

**Correção:** distinguir habilitar/sustentar de executar. A transição para
controle ativo precisa partir de uma medição válida, com referência inicial
consistente e limites de movimento. Um alvo selecionado deve ser atingido
por uma execução explícita, não por uma troca de modo ambígua.

## Prioridade P1 — confiabilidade e fidelidade

### A05. Controladores real e virtual não são equivalentes — reproduzido

**Fontes:** `backend/motor_controller.py:7–40`;
`backend/simulation/service.py:48–62`; `backend/config.py:21,25`;
`espcontrol.ino:52–53,102–125`.

O real usa histerese, parada por faixa, PWM mínimo 100 e quantização inteira.
O firmware também declara piso de PWM 60. O virtual usa PID contínuo,
anti-windup condicional, derivada sobre medição e filtro, sem piso 100.

Com os mesmos ganhos 16/12/0, na primeira atualização:

| Erro | PWM físico calculado | PWM virtual calculado |
| ---: | ---: | ---: |
| 0,2° | 0 | 3,224 |
| 1,1° | 100 | 17,732 |

Essa diferença é uma escolha documentada do modo ideal, mas impede usar
seus resultados como validação do controlador físico. Os ganhos ajustados
no modelo ideal também são compartilhados com o controlador real.

**Correção:** disponibilizar modo ideal e modo réplica do hardware,
identificar claramente o modo e separar conjuntos de ganhos quando os
controladores forem diferentes. Comparações de fidelidade devem usar a
mesma lógica de comando e condições iniciais do equipamento.

### A06. Atuadores e sensores ainda não estão identificados — requer ensaios

**Fontes:** `backend/robot_profile.yaml`; `backend/control.py:13–15`.

O perfil marca `actuators_calibrated: false`. Torque, velocidade livre,
atritos e inércia refletida são estimados. O ADC usa uma única conversão
linear genérica para todos os potenciômetros. O simulador não representa
ruído/atraso de sensor, folga de transmissão ou atrito estático medido.

**Correção:** medir offset/sinal/curva ADC por junta, massas/centros de massa
da montagem e resposta PWM→movimento em ambos os sentidos e diferentes
poses. Ajustar parâmetros usando um conjunto de dados e validar com outro.
Calibração offline e versionada é suficiente para o primeiro estágio;
adaptação automática só deve vir depois de estabelecer uma referência válida.

### A07. Falhas de envio não viram estado de falha e falta ACK — reproduzido

**Fonte:** `backend/serial_manager.py:218–237`.

`send_command()` captura timeouts/exceções e somente registra o erro, mantendo
a elegibilidade da conexão. Uma exceção de timeout injetada foi registrada,
mas o robô continuou sendo reportado disponível.

O método também não verifica a quantidade de bytes retornada por `write()`.
Um driver falso que retornou zero bytes ainda atualizou o comando reportado
para `[120,-80,40]`. Esse segundo ensaio mostra a ausência de checagem
defensiva; não demonstra que o driver Windows configurado normalmente
retorne zero em vez de lançar timeout. O protocolo não confirma PWM aplicado.

**Correção:** validar escrita completa e diferenciar comando solicitado,
transmitido, confirmado e aplicado. Incluir ID/ACK e reportar falhas de envio
como estado operacional, em vez de somente registrá-las no logger.

### A08. Execução real pode terminar com erro e retornar sucesso — reproduzido/inspeção

**Fonte:** `frontend/static/js/viewer/motion.js:308–345,517–567`.

`waitForRealMotors()` resolve a Promise ao atingir a tolerância **ou** ao
estourar o prazo, sem distinguir os resultados. Na reprodução da função
real, após 4 s simulados de timeout havia 10° de erro e nenhuma rejeição.
O chamador pode então informar `ready` e `onDone(true)`.

O laço de atraso também pode ficar esperando indefinidamente quando o erro
permanece acima de 20°, sem um prazo global de falha ou detecção de motor travado.

**Correção:** resultado tipado (`arrived`, `timeout`, `cancelled`, `fault`),
tolerância mantida por vários ciclos, limite de tempo de execução e interrupção
da sequência quando a chegada não for comprovada.

### A09. Resposta tardia pode habilitar um plano obsoleto — reproduzido no Chrome

**Fontes:** `frontend/static/js/viewer/motion.js:179–244`;
`frontend/static/js/viewer/joint-controls.js`, função `setSlider()`.

Enviei um pedido para 30°, alterei o alvo para 60° enquanto o pedido estava
pendente e só então devolvi o plano de 30°. Resultado observado:

```text
alvo mostrado = 60°
plano retornado = 30°
status = plan ready
Execute = habilitado
```

O plano não foi executado pelo experimento.

**Correção:** revisão/ID do planejamento vinculado ao alvo, limites, pose
inicial e versão do modelo. Descartar respostas obsoletas e revalidar o
estado antes da execução. A mesma revisão deve cobrir mudanças de limites.

### A10. Uma conexão observadora pode parar todos os clientes — reproduzido

**Fonte:** `backend/websocket_api.py:221–269`.

O `finally` de qualquer WebSocket chama `stop_motors()`. Na reprodução,
desconectar uma conexão observadora desabilitou o controlador enquanto outro
cliente permanecia no conjunto de conexões.

Não há identidade do executor, posse da sessão, `run_id` ou arbitragem
entre dashboard, viewer e múltiplas abas que enviam comandos.

**Correção:** um coordenador de execução com dono/lease da sessão, clientes
observadores e comandos associados ao `run_id`. A perda do operador deve
ter política explícita; a saída de um observador não deve interferir.

### A11. Serial bloqueia o event loop e os relógios divergem — reproduzido com falha injetada

**Fontes:** `backend/control.py:200–231`; `backend/serial_manager.py:218–237`.

O loop assíncrono chama `serial.write()` de forma síncrona, com timeout
configurado de 500 ms. Isso pode atrasar WebSocket, STOP e amostragem.

Com atraso artificial de 60 ms por escrita, observei aproximadamente
65–71 ms de intervalo máximo em uma tarefa assíncrona que pretendia rodar
a cada 5 ms. Em cerca de 0,31 s de tempo real, o simulador avançou 0,04 s.
Esses números são de um ensaio de falha com serial falsa, não medições do USB real.

O contador de overruns identifica parte do atraso, mas não preserva a
equivalência entre tempo real e tempo simulado durante a comparação.

**Correção:** separar I/O e executor de controle, definir deadlines e
real-time factor, medir jitter e criar uma política explícita para atrasos.
A trajetória física ainda é interpolada por temporizadores do navegador;
deve migrar para um executor autoritativo no backend/ESP32 ou ROS controller.

### A12. Timestamps não são tempos de aquisição — identificado no código

**Fontes:** `espcontrol.ino:382–397`; `backend/serial_manager.py:279–285`;
`backend/control.py:152–168,200–225`.

O pacote `FB` não contém tempo ou sequência. O backend publica o timestamp
do seu ciclo e uma leitura serial armazenada. No registro, a posição real
é lida antes do passo físico, enquanto a amostra simulada é coletada depois.
Dar um mesmo timestamp ao conjunto não comprova simultaneidade.

**Correção:** tempos de dispositivo, recepção, comando e simulação;
sincronização/estimação de offset dos relógios; interpolação para comparar
estados no mesmo instante. Sem isso, atraso pode ser interpretado como erro
de massa, atrito ou sintonia.

### A13. URDF/perfil não são fonte única para toda a aplicação — identificado no código

**Fontes:** `frontend/static/js/viewer/robot-scene.js`;
`frontend/static/js/viewer/app.js`; `backend/config.py:8,10–12`;
`moveit_bridge/moveit_bridge/validation.py:5–6`;
`problemas2_moveit_config/launch/planning.launch.py:29–46`.

O backend dinâmico lê `ROBOT_PROFILE`. O viewer mantém eixos, origens,
offset TCP e malhas fixos no JavaScript. A ponte ROS fixa nomes/limites;
o container usa o modelo copiado durante o build. Verificar somente os
nomes das juntas não garante equivalência geométrica.

**Correção:** manifesto de modelo versionado com hash de URDF, calibração,
limites, ferramenta e perfil de atuadores. Todos os componentes devem
consumir e confirmar a mesma versão. Gerar a árvore visual a partir desse modelo.

### A14. Falta validação experimental quantitativa — lacuna de produto

**Fontes:** `backend/tools/tune_pid.py`; gráficos e registros atuais.

Os experimentos de sintonia comparam o modelo com seus alvos. Falta uma
campanha automatizada de **real × simulado**, em dados físicos independentes:
RMSE por junta, erro TCP, atraso de fase, acomodação, sobresinal, saturação,
intervalos de validade e limites de erro em diferentes cargas e poses.

**Correção:** medir primeiro; identificar parâmetros; validar em referências
não usadas no ajuste; publicar métricas e resíduos sincronizados. Uma detecção
de desvio pode usar esses resíduos antes de qualquer solução de IA.

## Prioridade P2 — ampliar capacidade e sustentação

### A15. Colisões, ambiente, garra e carga não estão completos

`backend/simulation/model_loader.py:160–167` remove geometrias de colisão
do modelo dinâmico. O grid é visual; os end stops também incluem recorte
de posição/velocidade em `simulation/engine.py:72–83`. O modelo de garra é
fixo e não altera a carga quando um objeto é agarrado.

MoveIt tem verificação de colisão do robô, mas a aplicação não mantém uma
cena de mesa/objetos e objetos anexados. A área de trabalho desenhada é
geométrica, não uma garantia de trajetória livre de colisão ou executável
pelos motores reais. Os limites URDF foram alargados deliberadamente para
±180°, e as velocidades/acelerações MoveIt são estimativas.

Evoluir com ambiente comum, geometrias simplificadas, payload/ferramenta,
limites físicos medidos e falhas de travamento/fim de curso. Se o objetivo
for manipulação, incluir estado da garra e confirmação de objeto.

### A16. Histórico não permite reprodução completa de um ensaio

`backend/control.py:174–198` mantém amostras em memória e o CSV em
`frontend/static/js/dashboard/export.js` não inclui os ganhos PID, calibração,
URDF/perfil completo, versão do software, ADC bruto ou confirmação do comando.
O identificador do modelo sozinho não recupera esses artefatos.

Persistir cada sessão com manifesto e eventos de reset, pausa, falha e troca
de parâmetros. Permitir replay e comparação automática de duas sessões.

### A17. Health pode indicar disponibilidade incorreta — reproduzido com serviços falsos

`moveit_bridge/moveit_bridge/http_api.py:42–54` retorna `ok: true` mesmo com
`ik_service: false` e `plan_service: false`. O viewer usa `health.ok` para
mostrar `ready`. Faltam prontidão real, cancelamento de planejamento e
diagnóstico de tarefas em segundo plano, não apenas conexão HTTP.

Há ainda uma lacuna de recuperação: se `esp32.connect()` falhar no startup
(`backend/main.py:42–45`), não há tentativa periódica inicial. A reconexão
existente é disparada por erro de leitura depois que uma conexão já foi
estabelecida. Conectar o cabo depois de iniciar o backend exige recuperação
explícita ou reinício.

### A18. Cobertura e implantação precisam alcançar o equipamento e o ROS

O Chrome usa MoveIt simulado. A suíte principal em `pyproject.toml` testa
backend e validação da ponte, sem executar o ROS real ou o firmware.
Não encontrei pipeline `.github/` nem projeto de build versionado do ESP32.
Há artefatos legados de Gazebo/ros_control que não fazem parte do caminho
MuJoCo atual.

Adicionar build do firmware com versões de board/core/bibliotecas,
testes de integração do container, fault injection, CI e ensaios
hardware-in-the-loop. O escopo de um resultado "passou" deve distinguir
unidade, simulação, ROS integrado e equipamento real.

## Roteiro recomendado

1. **Integridade da execução:** corrigir A01–A04, escritas/ACK e término
   comprovado; criar estados de inicialização, pronto, executando e falha.
2. **Execução autoritativa:** transferir a trajetória real para backend/ESP32,
   resolver posse da sessão, invalidar planos obsoletos e tratar atrasos.
3. **Metrologia e equivalência:** calibrar sensores, identificar motores,
   oferecer modo réplica e unificar versões do modelo entre todos os componentes.
4. **Validação do twin:** registrar sessões completas, sincronizar tempos,
   ajustar parâmetros e validar em dados físicos reservados, com métricas claras.
5. **Ampliação do domínio:** ambiente, payload, contato e garra, conforme o
   uso pretendido, junto de integração contínua e hardware-in-the-loop.

Critério de conclusão: o sistema deve conseguir afirmar, com medições,
**em quais poses, velocidades, cargas e condições prevê o braço real, com
qual erro e por quanto tempo os dados permanecem válidos**.

## Reproduzir os achados

Todos os comandos abaixo usam serial falsa/desconectada e não executam
movimento em hardware:

```bash
python backend/tools/audit_twin.py
node backend/tools/audit_viewer.mjs
python backend/tools/audit_stale_plan.py
python -m pytest -q
python frontend/tests/smoke_browser.py
```

Os scripts imprimem o comportamento observado, incluindo defeitos. Não são
um substituto para medições físicas nem alteram a configuração PID persistida.
