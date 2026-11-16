# Simulação dinâmica no dashboard

Os contratos atuais de firmware, execução física, réplica e arquivos de sessão
estão em [correcoes-confiabilidade.md](correcoes-confiabilidade.md).

## Executar

```bash
pip install -r requirements.txt
cd backend
uvicorn main:app --reload
```

Abra `http://localhost:8000/`. A simulação utiliza MuJoCo sem janela gráfica
e funciona sem ESP32, MoveIt ou Docker. O Xacro é expandido no próprio
ambiente Python, com os pacotes definidos no perfil.

## Controles

- **Só simulação**: executa o controlador e a dinâmica virtuais.
- **Real + simulação**: os mesmos alvos/ganhos alimentam controladores com
  estados independentes. A posição real não sobrescreve o estado virtual.
- **Só real**: executa o controlador físico e pausa o virtual.
- **RUN / STOP**: inicia/pausa o modo selecionado. Na pausa, a simulação
  congela e zera as velocidades. Retomar não reinicia a pose ou o relógio físico.
- **Mostrar curvas simuladas**: altera somente a visualização. As amostras
  continuam sendo calculadas e registradas. Essa preferência persiste no navegador.
- **Gravidade física**: inclui/remove a gravidade nas equações do movimento.
- **Compensação de gravidade (virtual)**: soma o comando previsto para
  sustentar o peso à saída do PID virtual. Não altera o controlador físico.
- **REINICIAR**: para a execução e zera o relógio virtual. Pode usar a pose
  inicial do perfil, os alvos atuais ou a posição real disponível.

A gravidade começa ligada e a compensação desligada. As duas opções são
independentes: com gravidade desligada, a parcela de compensação é zero,
mesmo que a opção de compensação esteja selecionada.

Ao chegar ao alvo, somente a parcela corretiva do PID é zerada; a
compensação permanece aplicada enquanto a simulação estiver executando.

## Gráficos e experimentos

As cores identificam os motores. Linha contínua representa o real;
tracejado longo, o simulado; pontilhado fino, o alvo. Os seletores de cada
motor afetam todas as suas curvas. Sem ESP32, os valores reais são exibidos
como `--` e não geram curvas falsas.

O perfil de teste é calculado no backend, a 100 Hz, independentemente dos
temporizadores da aba. Ao terminar o perfil, a gravação é encerrada e os
dados ficam disponíveis em **EXPORT**. A execução continua sustentando o
último alvo até STOP.

O CSV inclui, para cada motor: posição, alvo, erro e PWM reais; posição,
erro, PWM e torque simulados; e PWM de compensação. Inclui também presença
do hardware, modo, tempo simulado, estados de gravidade/compensação e
identificador do modelo. Campos reais ficam vazios sem medição válida.
Torque simulado é expresso em N·m no eixo da junta; PWM continua na faixa
`[-255, 255]`. Ângulos do dashboard são graus do motor conforme o perfil.

## Modelo físico

O MuJoCo resolve a dinâmica articulada:

```text
M(q) q̈ + C(q, q̇) q̇ + g(q) = torque aplicado
```

O URDF fornece elos, transformações, eixos, massas, centros de massa e
tensores de inércia. Os corpos fixos, incluindo a garra, contribuem para
a dinâmica. O frame `tool0`, sem massa, não adiciona um grau de liberdade.

O adaptador usa um modelo exclusivamente dinâmico: não carrega STL,
colisões, contatos ou plugins Gazebo. A base fica fixa. As juntas ativas
suportadas são revolutas/contínuas independentes; juntas mimic não são
aceitas nesta versão. Limites operacionais são respeitados pelo simulador.

O modelo de atuador é uma aproximação DC no lado da junta:

```text
torque de acionamento = direção × torque de bloqueio × PWM/255
                      − (torque de bloqueio / velocidade livre) × velocidade
torque aplicado = saturação(torque de acionamento) − atrito
```

O termo torque/velocidade atua enquanto há acionamento. Com PWM zero o
motor fica em roda livre, com o atrito mecânico configurado. Há zona morta,
atrito viscoso, aproximação suave de atrito de Coulomb e inércia refletida.

Para compensação, `g(q)` é calculado com velocidades zeradas em um estado
auxiliar, isolando a gravidade do termo de Coriolis. Esse torque é
convertido em PWM pelo modelo dos motores e somado à correção PID antes
da saturação. PID real e virtual possuem memórias e relógios próprios.
O controlador físico mantém a histerese, parada/retomada, PWM mínimo e
quantização inteira anteriores. O controlador virtual usa correção contínua,
sem o piso artificial de 100 PWM ou parada em uma faixa de erro: a zona morta
e o atrito pertencem ao modelo de atuador do perfil. Isso permite calcular
o pequeno torque necessário para manter uma posição.

No virtual, a integração é suspensa quando aumentaria a saturação da saída.
A derivada, quando utilizada, é calculada sobre a medição, com filtro de
30 ms, para evitar picos decorrentes apenas de mudanças no alvo. O PWM dos
gráficos é o comando efetivamente aplicado ao modelo, sem suavização visual.

O controle usa ciclos de 10 ms, com dez subpassos físicos de 1 ms por
ciclo no perfil padrão. Feedback é transmitido a 20 Hz com timestamp do
backend. Os gráficos usam esse timestamp, não o instante de recepção no
navegador. Atrasos excessivos são contados em `execution.overruns`; o
passo físico não é aumentado para tentar recuperar tempo real.

## Trocar o URDF

1. Copie `backend/robot_profile.yaml` para um novo perfil.
2. Defina `urdf`, `base_link` e o mapa `packages` necessário ao Xacro.
3. Mapeie exatamente uma entrada em `joints` para cada junta ativa.
4. Ajuste a conversão angular, limites operacionais e atuadores.
5. Inicie o backend com `ROBOT_PROFILE` apontando para o novo arquivo.

Exemplo no PowerShell:

```powershell
$env:ROBOT_PROFILE = "C:\modelos\meu_robo.yaml"
uvicorn main:app --reload
```

Caminhos `urdf` e `packages` são relativos ao arquivo de perfil. Um URDF
XML pronto também é aceito. Xacros podem receber parâmetros pela chave
opcional `xacro_arguments`, um mapa de argumentos para valores de texto.

A conversão de cada motor é:

```text
q [rad] = direction × radians(ângulo_dashboard − zero_degrees)
```

`direction` vale `1` ou `-1`. `min_degrees`, `max_degrees` e
`initial_degrees` usam as coordenadas do dashboard. O vetor `gravity`
é expresso no frame da base; ajuste-o para outra orientação de montagem.

`stall_torque`, `no_load_speed`, atritos e `rotor_inertia` são parâmetros
no lado da junta, já considerando a transmissão. Os números do perfil
padrão são estimativas; a escala `effort=100` e a redução `1` dos arquivos
originais não são usadas como uma medição do motor. Marque
`actuators_calibrated: true` somente depois de ajustar esses parâmetros.

O carregador valida inércias e limites, e gera uma identificação baseada
no Xacro expandido e no perfil. Não há cache desatualizado de modelo.
Alterações no modelo/perfil exigem reiniciar o backend. Cards, seletores
e gráficos do dashboard se adaptam à lista de juntas. O hardware atual
continua associado a três motores; outros modelos funcionam no modo
virtual. O viewer constrói sua árvore a partir do mesmo manifesto URDF, com
geometrias simples e malhas STL. A visualização de área de trabalho analítica
é habilitada somente para a cadeia planar RRR compatível; outros modelos
continuam com FK/visualização, sem usar uma área de trabalho incorreta.

## Comparação no viewer 3D

Abra `/urdf`. O painel **GÊMEO DINÂMICO** oferece:

- **Simular ao executar o plano**: executa a trajetória também no MuJoCo.
- **Mostrar fantasma violeta**: exibe/oculta a resposta física no 3D.
- **Mostrar curvas simuladas**: exibe/oculta as séries correspondentes no gráfico.
- **Gravidade física / Compensação de gravidade**: as mesmas opções do dashboard.
- **Alinhar à pose atual**: pausa e alinha apenas o simulador à pose de referência.
- **Pausar simulação**: pausa o modelo virtual, sem desabilitar o PID físico.

O robô sólido mostra a referência nominal ou a medição real em RUN/MIRROR.
O fantasma azul continua sendo a prévia do planejamento. O violeta é uma
cópia visual com estado independente, movida exclusivamente pelo feedback
dinâmico do backend. Contornos violetas permitem enxergá-lo mesmo quando
está sobreposto ao robô de referência. As três cópias compartilham as mesmas
geometrias STL em memória.

**Planejar não inicia a simulação.** Ao executar sem RUN, o viewer envia a
trajetória completa, em radianos e com nomes de juntas, para o backend.
A referência é interpolada a 100 Hz usando o relógio físico do simulador;
fechar o gráfico, ocultar o fantasma ou limitar a taxa de animação do
navegador não muda essa trajetória. O navegador interpola apenas a
apresentação entre amostras de feedback, sem alterar as séries do gráfico.

Na primeira execução da sessão, o modelo é alinhado ao primeiro ponto do
plano. Nas seguintes, conserva posição, velocidade e estado do PID para
não apagar o atraso de seguimento entre poses. Ao terminar o tempo do
plano, continua sustentando o último alvo e espera erro até 1° e velocidade
até 3°/s por dez ciclos antes de liberar a próxima pose. Se não acomodar
em 8 s, a sequência é interrompida com uma mensagem.

Em RUN, o executor do backend gera a referência física limitada e a referência
virtual correspondente. Falha de seguimento/acomodação interrompe a execução,
em vez de liberar uma próxima pose por timeout. A simulação não habilita
RUN automaticamente. MIRROR interrompe a execução da referência; abrir
o viewer também permite observar uma simulação já iniciada no dashboard.
Os controles manuais do dashboard retomam a referência externa e cancelam
uma trajetória virtual anterior.

O gráfico usa timestamps do backend e contém referência, medição real,
resposta simulada em violeta e alvo. Valores simulados são convertidos
para radianos pelo próprio backend e ordenados no viewer pelo nome da
junta. Os limites dos sliders não redefinem a calibração do modelo. Uma
trajetória que ultrapasse os limites do perfil é rejeitada com uma mensagem,
sem ser silenciosamente recortada. Sem ESP32, as séries reais ficam sem
amostras; o robô nominal não é apresentado no gráfico como medição real.

## Verificação

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python frontend/tests/smoke_browser.py
```

### Ganhos de partida e oscilação do PWM

Os ganhos de partida do banco **virtual ideal** são **Kp = 16, Ki = 12, Kd = 0** para
as três juntas. São um PI: o termo derivativo não melhorou os cenários
testados neste modelo. As unidades são PWM/grau e PWM/(grau·segundo).
`backend/config.py` define o fallback, e `backend/pid_config.json` contém
os ganhos persistidos. A barra lê o estado real do backend, inclusive em
ALL; se os motores tiverem ganhos diferentes, mostra campos mistos em vez
de exibir uma configuração global inexistente. Edições ainda não aplicadas
não são sobrescritas pelo feedback periódico.
O banco físico/réplica é independente, com configuração local própria;
os ganhos do ideal não são aplicados automaticamente ao hardware.

A configuração anterior podia gerar ciclos limites: uma correção pequena
virava um pulso de pelo menos ±100 PWM. Uma derivada elevada também podia
inverter esse pulso rapidamente. Trocar apenas os ganhos não eliminou bem
esse comportamento nos experimentos com o piso de PWM. Por isso o modo
virtual passou a utilizar o controle contínuo descrito acima. Ele calcula
a resposta do controlador ideal do modelo, e não reproduz a regra discreta
de PWM mínimo do firmware físico.

Foram comparados dezenas de conjuntos, seguidos de refinamento e validação
em oito referências: movimentos individuais, movimentos acoplados, todas
as juntas em 40° e posições próximas aos dois extremos. A validação final
usou 20 s por referência, com gravidade e compensação desligada/ligada.
Nos oito casos, com os parâmetros estimados atuais, o conjunto escolhido
estabilizou sem inversões de sinal na janela final de 2 s. Sem compensação,
o maior sobresinal foi aproximadamente 4,8° e o maior tempo de acomodação
na faixa de ±1° foi 2,67 s. Com compensação, aproximadamente 1,04° e 0,59 s.

Para reproduzir os experimentos, sem conectar a serial ou salvar ganhos:

```bash
python backend/tools/tune_pid.py --stage baseline --legacy-controller
python backend/tools/tune_pid.py --stage sweep --seconds 8
python backend/tools/tune_pid.py --stage refine --seconds 10
python backend/tools/tune_pid.py --stage validate --seconds 20 --gains 16 12 0
```

O script imprime erros, sobresinal, acomodação, variação de PWM e inversões
de sinal. Esses ganhos são uma partida ajustada ao simulador com o perfil
atual; não constituem uma calibração do robô físico nem de outro URDF.

Os testes incluem o URDF atual e um pêndulo independente, comparação com
a aceleração analítica, gravidade ligada/desligada, compensação sem PID,
pausa/reset, saturação, ordem de juntas diferente da ordem dos DOFs,
validação de modelos, isolamento do hardware e exportação no navegador.

A dinâmica é calculada com as inércias do URDF, mas a correspondência
quantitativa com o equipamento depende da calibração dos motores e da
conversão ADC/junta. Contatos, ambiente em caixas e carga rígida são opcionais
no perfil. Flexibilidade, folgas identificadas e movimento dos dedos da garra
ainda exigem modelos e medições adicionais.
