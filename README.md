# Control Arm Twink

Digital twin de um braço RRR de 3 GDL: interface web em three.js,
planejamento de movimento com MoveIt 2 e um robô físico controlado por
ESP32.

## Modelo ativo: FinalURDF com correia

O programa usa **`FinalURDF_description/urdf/FinalURDF.xacro`**, com as malhas,
massas e inércias do novo CAD. O export original permanece em
`FinalURDF_description/urdf/FinalURDF.export.xacro`.

A orientação do segundo braço é independente da elevação do primeiro. A mesma
compensação da correia é aplicada no viewer, no MuJoCo e na ponte MoveIt, incluindo
a transformação de torques e velocidades. Detalhes e atualização:
**[docs/modelo-correia.md](docs/modelo-correia.md)**.

A avaliação técnica de fidelidade, sincronização e execução está em
**[docs/avaliacao-digital-twin.md](docs/avaliacao-digital-twin.md)**, com
problemas reproduzidos, limitações de validação física e prioridades de evolução.

As correções e instruções de atualização estão em
**[docs/correcoes-confiabilidade.md](docs/correcoes-confiabilidade.md)**.
O controle físico requer o firmware **FB2** atualizado; o banco PID físico é
separado do virtual, e habilitar RUN começa sustentando a pose medida.

## Arquitetura

O MoveIt roda **só como serviço de planejamento**. Quem executa a
trajetória é o backend: MuJoCo na simulação e o loop PID no robô real. A interface
exibe o estado e envia comandos, sem temporizar os pontos no hardware.

```
frontend/urdf.html ──fetch──► backend/main.py ──HTTP──► moveit_bridge ──► move_group
   three.js                     FastAPI                  (container)        (OMPL + KDL)
      │                            │
      │                            └──serial──► ESP32 ──► motores DC + potenciômetros
      └── reproduz a trajetória planejada
```

O `moveit_bridge` também publica `/joint_states`, então o RViz dentro do
container mostra exatamente a mesma pose do braço do three.js.

## Subir

O ROS e o MoveIt vivem inteiramente no container — não é preciso
instalar ROS na máquina (funciona igual em Windows e Linux).

```bash
docker compose up -d --build
```

Isso sobe o `move_group` e a ponte HTTP em `localhost:8081`.
Para ver a cena no RViz, troque `RVIZ` para `"true"` no
`docker-compose.yml` e abra `http://localhost:6080/vnc.html`.

Depois, o backend:

```bash
pip install -r requirements.txt
```

```bash
cd backend && uvicorn main:app --reload
```

A interface fica em `http://localhost:8000/urdf`.

O dashboard em `http://localhost:8000/` também oferece **simulação dinâmica
com MuJoCo**, independente de ROS/Docker e do ESP32. Selecione **Só simulação**
e clique **RUN**. É possível mostrar/ocultar as curvas virtuais e ligar
separadamente a gravidade física e a compensação de gravidade do controle
virtual. Os modos **Real + simulação** e **Só real** usam o hardware conectado.

O modelo atual é carregado do Xacro através de `backend/robot_profile.yaml`.
Para trocar de robô, altere esse perfil ou defina `ROBOT_PROFILE` antes de
iniciar o backend. Consulte **[docs/simulacao.md](docs/simulacao.md)** para
configuração dos motores, convenções angulares, gráficos e experimentos.

No viewer `/urdf`, o **fantasma violeta** mostra a resposta dinâmica do
MuJoCo, e o azul mantém a prévia do plano. O painel **GÊMEO DINÂMICO**
permite habilitar a comparação na execução, controlar a gravidade e
mostrar/ocultar o fantasma e suas curvas no gráfico. A simulação usa as
mesmas configurações PID do dashboard.

Se o backend rodar em outra máquina que não a do container, aponte
`MOVEIT_URL` para o endereço certo (o padrão é `http://localhost:8081`).

## Fluxo na interface

1. **Alvo** — arraste a esfera rosa (TCP) no 3D, ou use os sliders.
2. **Planejar** — o MoveIt calcula a trajetória e um robô fantasma azul
   a repete em loop. Nada se move de verdade.
3. **Executar** — o braço reproduz a trajetória planejada.

O seletor **posição / limites** no topo do painel troca o que os sliders
editam. Em *limites*, cada junta ganha dois sliders (mín em âmbar, máx
em teal) e a área de trabalho é refeita a cada arrasto. `↺ URDF`
devolve os limites do modelo.

Todas as três juntas cobrem os 360°, mas a janela entre mínimo e máximo
nunca passa de **180°**: ao alargá-la, o outro extremo é empurrado junto
e ela desliza em vez de crescer.

O volume desenhado é a região alcançável de verdade, extraída por
marching squares sobre as amostras de cinemática direta. Preencher um
intervalo por fatia de altura seria uma caixa envolvente, e mediu 28%
de área que o braço não alcança.

Restringir `revbase` deixa o volume de ser uma revolução completa. Como
todas as juntas depois dela giram em torno de y, a componente lateral do
TCP é constante (−28,5 mm) e o braço varre uma região plana, girada em
torno de z. Essa região cruza o eixo, então alcançar para frente e para
trás são dois azimutes separados por ~180°.

Os limites operacionais são sempre um subconjunto dos do URDF e vão
junto no pedido de planejamento como restrição de caminho, senão o
MoveIt planejaria com os limites do URDF e a trajetória sairia da faixa
escolhida — prender só o alvo não basta.

Dois botões de visualização:

- **Área de trabalho** — o volume alcançável ao redor do braço. Não é
  maciço: o braço não alcança o próprio miolo, porque a distância
  mínima do ombro ao TCP é 149 mm, e esse vazio aparece recortado.
- **Trajetória** — o caminho do end-effector (`tool0`) do último plano.

## Poses

Escolha um alvo (sliders ou arrastando o TCP) e **Salvar pose**. Cada
pose salva pode ser executada sozinha pelo `▶`, ou todas em ordem por
**Executar sequência**. A lista persiste no navegador.

O que se guarda é a **configuração de juntas**, não a posição do TCP:
uma mesma posição tem mais de uma solução, e a que interessa é a que o
braço estava assumindo. Uma pose salva sob outros limites pode cair
fora da janela atual — nesse caso ela aparece marcada, seu `▶` fica
desabilitado e a sequência é bloqueada até corrigir ou remover o passo.
Poses de outro modelo de robô também bloqueiam a sequência.

### Garra

O botão **Close gripper / Open gripper**, presente no dashboard e no viewer
URDF, alterna a garra física no mesmo botão. Requer ESP32 conectado e **RUN
físico ativo** (no dashboard, selecione **Real only** ou **Real + simulation**).
O botão aguarda a confirmação do ESP32 antes de permitir outro comando.

- **Fechada:** 65° (`GRIPPER_CLOSED_DEG` no firmware).
- **Aberta:** 140° (`GRIPPER_OPEN_DEG`), também a posição inicial ao ligar.
- **GPIO:** 21, PWM de 50 Hz.

No **Path**, **Add gripper close / Add gripper open** adiciona um passo à
sequência; o comando só é enviado ao executar esse passo. Sem RUN, esses
passos apenas simulam o estado lógico. O URDF possui uma garra rígida, sem
animação de abertura dos dedos. STOP bloqueia novos comandos e mantém a
última posição; não corta a alimentação ou o PWM do servo. A confirmação
serial indica posição comandada, sem sensor de chegada na garra.

Depois de mudar os ângulos, grave o firmware atualizado na ESP32 com o
script descrito abaixo; reiniciar apenas o backend não atualiza o servo.

O modelo do volume existe mesmo com a visualização desligada, porque é
ele que impede arrastar o TCP para fora do alcance: o alvo é travado na
amostra alcançável mais próxima. Um ponto que já está dentro passa
intacto, então não se perde precisão onde se trabalha.

O envio ao robô real é habilitado pelo **RUN** no viewer ou pelos modos
**Real only / Real + simulation** no dashboard. A conversão entre leituras
ADC e ângulos utiliza a calibração de cada junta em `backend/robot_profile.yaml`.

## Notas do modelo

- O URDF foi reexportado do Fusion com **PLA** (≈1250 kg/m³) no lugar do
  aço: massas e inércias foram reescaladas por 1250/7850.
- Com 3 GDL só dá para comandar **posição** do TCP — a orientação é
  consequência. Daí `position_only_ik: true` em `kinematics.yaml`.
- O frame do link `gripper_1` fica a 370 mm da garra real (origem de
  junta estranha vinda do exportador), o que o torna inútil como alvo de
  IK. O link `tool0` corrige isso: é fixo, sem massa, posicionado na
  ponta real medida do STL, e é ele a ponta da cadeia no SRDF.
- `revbase` é uma junta contínua, então o planejador pode devolver
  ângulos fora de ±180°; a interface normaliza antes de exibir e antes
  de converter para o robô real.

## Pendências

- **Calibração ADC↔radiano** por junta (ganho, offset e sinal). É o que
  falta para o robô real seguir uma trajetória do MoveIt.
- Limites de velocidade/aceleração em `joint_limits.yaml` são
  conservadores e chutados; devem ser medidos no braço real.
- Migrar para `ros2_control` + `joint_trajectory_controller` quando fizer
  sentido — `config/moveit_controllers.yaml` já declara o
  `arm_controller` previsto.

## Gravar o firmware na ESP32 (Windows)

O script `upload-esp.ps1` compila `espcontrol.ino` e grava a ESP32 usando
o ambiente `esp32dev` de `platformio.ini`. Ele procura o PlatformIO no PATH
e na instalação padrão da extensão PlatformIO IDE do VS Code.
Se não estiver instalado, instale essa extensão e aguarde sua configuração.
Na primeira compilação, o PlatformIO pode baixar as ferramentas e bibliotecas.

Conecte a ESP32 por USB e feche o backend e monitores seriais que estejam
usando a placa. No PowerShell, na raiz deste projeto, execute:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\upload-esp.ps1
```

A porta padrão é `COM7`. Para listar as portas ou selecionar outra:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\upload-esp.ps1 -ListPorts
powershell -NoProfile -ExecutionPolicy Bypass -File .\upload-esp.ps1 -Port COM8
```

O parâmetro `-ExecutionPolicy Bypass` vale apenas para esse processo.
Também é possível executar o script de outra pasta, informando seu caminho
completo entre aspas. O projeto é localizado pela pasta do próprio script.

Ao terminar com sucesso, a ESP32 é reiniciada. Se a porta não puder ser aberta,
reconecte o USB, confira a porta com `-ListPorts` e feche os programas que a
estejam utilizando. Se o gravador ficar em `Connecting`, segure o botão
**BOOT** da placa até começar a gravação.

## Pacotes

- `FinalURDF_description/` — modelo ativo, malhas novas e export CAD original
- `problemas2_urdf_description/` — modelo anterior, mantido para referência
- `problemas2_moveit_config/` — SRDF, cinemática, limites, launch do
  `move_group`
- `moveit_bridge/` — nó rclpy que expõe o MoveIt por HTTP
- `backend/` — FastAPI, loop PID 100 Hz, serial do ESP32
- `frontend/` — dashboard e viewer 3D

## Organização do código

O backend é composto em `backend/main.py`; as responsabilidades ficam em:

| Arquivo | Responsabilidade |
| --- | --- |
| `backend/config.py` | Caminhos, constantes e variáveis de ambiente |
| `backend/control.py` | Estado do robô, controle PID e gravação de testes |
| `backend/motor_controller.py` | Regras PID/PWM compartilhadas entre real e virtual |
| `backend/simulation/` | Carregador URDF/Xacro, dinâmica MuJoCo, atuadores e controle virtual |
| `backend/pid.py` | Algoritmo PID independente por motor |
| `backend/pid_config.py` | Validação e persistência atômica dos ganhos |
| `backend/serial_manager.py` | Protocolo serial, filtros, reconexão e garra |
| `backend/websocket_api.py` | Comandos, confirmações e transmissão de feedback |
| `backend/moveit_api.py` | Proxy HTTP para a ponte ROS |

Na ponte ROS, `bridge_node.py` cuida dos serviços e mensagens ROS,
`http_api.py` implementa o HTTP e `validation.py` valida juntas/limites e
gera sementes da cinemática inversa. Os dois últimos podem ser testados
sem instalar ROS.

Os HTMLs contêm a estrutura das páginas. Os estilos estão em
`frontend/static/css/` e os scripts em `frontend/static/js/`:

- `dashboard/`: estado, conexão, controles, perfis de teste, telemetria,
  gráficos e exportação CSV. A ordem das tags de script no HTML é
  importante: os scripts compartilham o estado usado pelos controles existentes.
- `viewer/`: módulos ES para cena/robô, área de trabalho e contornos,
  planejamento/reprodução, biblioteca de poses, gráfico, arraste do TCP,
  controles de juntas e modos RUN/MIRROR. `app.js` compõe os componentes.

Os recursos são servidos pelo FastAPI em `/static/`. Não há etapa de build
do frontend; Three.js e Chart.js continuam sendo carregados por CDN.

### Configuração

Além de `MOVEIT_URL`, podem ser definidos `SERIAL_PORT` (padrão `COM7`) e
`SERIAL_BAUDRATE` (padrão `115200`) antes de iniciar o backend.
`ROBOT_PROFILE` seleciona o perfil do simulador; caminhos internos são
relativos ao arquivo YAML. Gravidade/compensação são compartilhadas pelo
backend; a visibilidade das curvas é uma preferência local do navegador.
O controle de velocidade do viewer representa **10% a 100% dos limites
do MoveIt**, e não uma velocidade absoluta em rad/s.

### Verificação

Na raiz do projeto:

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python -m ruff check backend moveit_bridge/moveit_bridge moveit_bridge/tests frontend/tests
python -m ruff format --check backend moveit_bridge/moveit_bridge moveit_bridge/tests frontend/tests
```

Para verificar referências JavaScript e formatação (requer Node.js):

```bash
npm exec --yes --package=eslint@10 -- eslint --config frontend/eslint.config.mjs frontend/static/js/viewer
npm exec --yes --package=prettier@3.6.2 -- prettier --check "frontend/**/*.html" "frontend/static/**/*.js" "frontend/static/**/*.css"
```

Teste no navegador, com Chrome/Edge instalado (ou `python -m playwright
install chromium`):

```bash
python frontend/tests/smoke_browser.py
```

Esse teste inicia um backend numa porta própria, usa uma porta serial
inexistente e simula as respostas do MoveIt. Verifica as telas, reconexão,
gráfico, salvamento do alvo e execução virtual de trajetória/garra.
O hardware e os serviços ROS reais precisam de validação no ambiente do robô.
