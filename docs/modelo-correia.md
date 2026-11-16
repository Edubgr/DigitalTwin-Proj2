# FinalURDF e acionamento por correia

## Arquivos ativos

- `FinalURDF_description/urdf/FinalURDF.xacro`: descrição usada pelo programa/ROS.
- `FinalURDF_description/urdf/FinalURDF.export.xacro`: export CAD original preservado.
- `FinalURDF_description/meshes/`: cinco malhas do novo braço.
- `backend/robot_profile.yaml`: calibração, limites e parâmetros dos motores.
- `problemas2_moveit_config/`: configuração MoveIt atualizada; o nome do pacote foi
  mantido por compatibilidade, mas o robô e a descrição agora são FinalURDF.
- `archive/loose_cad_export/`: arquivos de exportação com nomes incorretos que
  estavam na raiz. O pacote antigo também foi preservado, mas não entra no Docker.

## Ângulos independentes e ângulos relativos

O export descreve juntas seriais. Os eixos de elevação e cotovelo são opostos.
Os ângulos públicos `a = [base, primeiro braço, segundo braço]` são independentes,
em radianos após a calibração dos motores. Para o URDF:

```text
q_base     = a_base
q_shoulder = a_shoulder
q_elbow    = a_shoulder + a_elbow
```

Logo, a orientação do segundo braço é `q_shoulder - q_elbow = -a_elbow`.
Ela não soma o ângulo do primeiro braço. A adição na coordenada **relativa** do
URDF cancela a rotação herdada da cadeia; não soma ângulos no comando dos motores.
A relação 1:1 está declarada em `<twin_coordinates>` no próprio Xacro, lida pelo
backend e pela ponte ROS. Os IDs `revbase`, `revlink1` e `relink2` foram mantidos;
correspondem, respectivamente, a `Revolute 6`, `Revolute 7` e `Revolute 8` no CAD.

O zero do primeiro braço no novo CAD é vertical. Por isso o perfil usa
`revlink1.direction = -1` e `zero_degrees = 90`, preservando o sentido físico
calibrado anteriormente com o novo referencial geométrico. A calibração ADC e
a ordem dos canais do ESP32 não foram alteradas. Os parâmetros continuam
marcados como não calibrados até serem medidos no mecanismo real.

## Consistência dos componentes

- Viewer, fantasmas e FK/workspace usam `q = A*a` antes de compor as rotações.
- MIRROR e posições salvas usam os ângulos independentes medidos.
- MuJoCo integra as juntas relativas e converte posições/velocidades por `A^-1`.
  Torques são projetados por `A^-T`, gravidade por `A^T`. Armaturas em tendões
  fixos representam a inércia acoplada dos rotores, sem juntas fictícias.
- A ponte ROS converte estados, sementes de IK e planos nos dois sentidos.
  O MoveIt limita a orientação absoluta do segundo braço, valida os limites dos
  motores em todos os pontos e retemporiza o plano nas coordenadas independentes.
- Replay restaura também as velocidades nas coordenadas relativas corretas.
- O TCP foi reposicionado no centro da faixa distal de 0,2 mm da nova malha da
  garra, em vez de reutilizar o deslocamento da garra antiga.

## Atualização

```powershell
docker compose up -d --build moveit
```

Reinicie o backend e atualize o navegador com Ctrl+F5. As posições salvas com o
modelo anterior são identificadas pelo hash cinemático e devem ser capturadas
novamente em MIRROR. Não é necessário regravar o ESP32: o protocolo, os pinos e
os canais dos motores permanecem os mesmos. Confira os zeros em MIRROR antes de
usar posições ensinadas no mecanismo novo.

## Validação

`backend/tests/test_belt_model.py` verifica a orientação independente do segundo
braço, FK versus MuJoCo, conversões da ponte ROS, limites, conservação de potência
e inércia dos rotores. `backend/tools/check_moveit_integration.py` verifica a ponte
real, incluindo IK, plano, cena e carga. O smoke test do navegador usa serial
desconectada e não comanda o robô físico.
