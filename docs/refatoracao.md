# Análise e refatoração

## Problemas identificados e corrigidos

1. **Responsabilidades concentradas**: controle PID, protocolo WebSocket,
   persistência e proxy HTTP estavam no mesmo arquivo. Foram separados em
   componentes com dependências explícitas.
2. **Reconexão serial inoperante**: a leitura definia `running = False` e
   chamava um laço que só executava com `running = True`. A interrupção de
   reconexão agora usa um evento próprio de encerramento.
3. **Configuração PID dependente do hardware**: o carregamento ficava dentro
   da tentativa de conexão serial. Agora ocorre mesmo sem ESP32.
4. **Atualização parcial de dados inválidos**: uma lista de alvos ou arquivo
   PID inválido podia atualizar somente alguns motores. A validação agora
   antecede a alteração do estado.
5. **Gravação PID não atômica**: uma falha durante a escrita podia truncar o
   JSON. Agora se escreve um arquivo temporário e se substitui o anterior;
   falhas de persistência restauram os ganhos em memória.
6. **Mensagens WebSocket inválidas derrubavam a sessão**: objetos inesperados,
   conversões inválidas e valores não finitos agora geram uma resposta de erro
   e permitem que a sessão continue.
7. **Listeners duplicados na reconexão**: eventos do gráfico/resize eram
   registrados dentro de `connect()`. Agora são registrados na inicialização.
8. **Histórico do gráfico ilimitado**: mover apenas o eixo X mantinha todos os
   pontos em memória. Agora os pontos fora da janela são descartados.
9. **Comandos redundantes**: o viewer enviava a lista completa e três comandos
   individuais iguais em cada atualização. Agora envia um único `set_targets`.
10. **Pose salva diferente do alvo escolhido**: o botão usava a posição atual
    apesar de a interface/documentação indicar o alvo. Agora salva `goalQ`.
11. **Cache PID com chaves incompatíveis**: o backend enviava `motor_0`, mas o
    seletor procurava `0`. As chaves são normalizadas ao receber o estado.
12. **Escala do MoveIt incorreta**: a interface oferecia até `3.0 rad/s` em um
    campo que é um fator entre zero e um. Agora mostra porcentagem e a ponte
    valida o intervalo.
13. **Validação incompleta no HTTP da ponte**: agora são verificados valores
    finitos, formato/ordem dos limites e alvos fora dos limites operacionais.
14. **Código e recursos duplicados**: datasets do gráfico e linhas CSV passaram
    a ser gerados a partir de listas; o material da trajetória é liberado junto
    da geometria quando substituído.
15. **Encerramento do servidor HTTP**: a ponte chamava `shutdown()` na mesma
    thread de `serve_forever()`, o que podia bloquear o encerramento. Agora usa
    `server_close()` depois da interrupção do laço.

## Critério de redução

Comparação com os arquivos encontrados no início da análise, incluindo as
alterações locais que já estavam presentes:

| Arquivo | Antes (linhas) | Depois (linhas) |
| --- | ---: | ---: |
| `backend/main.py` | 1.251 | 74 |
| `frontend/index.html` | 3.899 | 406 |
| `frontend/urdf.html` | 4.351 | 352 |
| `moveit_bridge/moveit_bridge/bridge_node.py` | 494 | 309 |

A redução foi feita por separação de responsabilidades, remoção de repetição
e formatação legível. Extrair CSS/JavaScript do HTML reduz o tamanho das
páginas-fonte, mas não elimina o código extraído. Os algoritmos de cinemática
e volume alcançável continuam explícitos em módulos próprios.

As alterações locais já existentes na garra, no protocolo e nos testes foram
incorporadas à organização nova. O firmware não foi refatorado nesta etapa.

## Limites da validação

- Foram executados **128 testes Python**, cobrindo controle, persistência, protocolo,
  reconexão e validação da ponte sem depender de equipamento.
- O teste Chrome passou com WebSocket real e MoveIt simulado: dashboard,
  reconexão, gráfico, salvamento de pose-alvo, trajetória e garra virtuais.
- Ruff e ESLint passaram nos componentes verificados; o frontend foi formatado
  com Prettier.
- A execução ROS/MoveIt em container e o movimento físico não foram exercitados.
- A calibração ADC/juntas continua provisória; a frequência de 100 Hz é um
  intervalo solicitado ao event loop, não uma garantia de tempo real.
