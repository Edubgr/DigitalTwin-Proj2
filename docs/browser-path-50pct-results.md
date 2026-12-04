# Path nativo da interface a 50% — 04/12/2026

**Uma passagem pelos três passos foi concluída pela lógica nativa do Path.**
Tempo entre clique em Path e indicação `sequence finished`: **21,064 s**.
STOP confirmado ao final. Isso não é confirmação de chegada exata/estabilizada,
nem nova comparação A/B: o serviço usado foi `current_asyncio_backend`.

Posteriormente foi concluído [um par sequencial/concorrente com partidas
equivalentes](browser-path-ab-50pct-results.md). Este registro preserva a
execução anterior no modo padrão, sem mesclar amostras ou condições iniciais.

## Correção de método solicitada pelo usuário

O usuário apontou lentidão no executor anterior e pediu copiar o caminho e
executar exatamente como os Paths. Informou uma imagem com três posições e
autorizou velocidade de 50%. O intervalo adotado e anunciado antes de executar
foi o padrão de 1 s, sem repetição. Não houve comando de garra.

| Passo | Coordenadas do visualizador, em graus | Duração nominal do plano nativo |
|---|---|---:|
| Position 1 | [0,5; 0; −122,2] | 8,860 s |
| Position 2 | [0,5; 0; +0,8] | 4,770 s |
| Position 3 | [0,5; 0; +125,3] | 4,867 s |

As posições foram transcritas dos números visíveis da imagem, arredondados a
0,1°, não exportadas do armazenamento original do navegador do usuário.

## Como foi executado

- Chrome/Playwright abriu a **página real `/urdf` servida pela Pi**, em contexto
  novo. Os dados do navegador do usuário não foram sobrescritos.
- Foram cadastradas as três poses em `twin.poses`, velocidade 0,5 e intervalo
  1 s. `Repeat path` permaneceu desmarcado. Limites operacionais padrão do modelo.
- Pré-check real MoveIt de todos os trechos antes de habilitar RUN, sem movimento.
  Depois foram clicados os **botões reais RUN e Path**. A página fez seu próprio
  planejamento a partir do feedback em cada passo, sem reutilizar os pré-checks.
- Captura passiva das mensagens WebSocket e dos pedidos/respostas de planejamento;
  sem simular respostas, substituir handlers, modificar tempos ou enviar
  trajetórias por um cliente Python separado.
- Pedidos nativos verificados em `velocity_scale=0.5` e
  `acceleration_scale=0.5`. Isso não significa limitar PWM a 50%.
- A opção nativa de simulação simultânea estava ligada. Os cinco módulos
  principais do frontend consultados após o ensaio coincidem com as fontes locais.
- Ao aparecer `sequence finished`, RUN foi desligado pelo botão da interface;
  feedback posterior confirmou execução desligada/PWM zero.

A reprodução está em `backend/tools/run_browser_path.py`, protegida por
`--execute`, com caminho fixo aprovado, contexto isolado e captura de evidências.
Antes do ensaio passaram **11 testes JavaScript direcionados** de playback,
pausa/garra e configurações. Não é nova execução de toda a suíte.

## Por que o comportamento difere dos executores anteriores

O Path usa `poses.js → runGoal → physicalPlayback`, replaneja a partir da posição
atual e avança ao fim do tempo nominal, com o intervalo configurado. A ausência
de confirmação estabilizada não impede, por si só, a progressão temporizada.

Nesta execução não foram adicionados: escala 0,1, espera nominal+1 s, aceitação
obrigatória de erro ≤8°, preparação de pose comum A/B ou guard externo de desvio
de base/ombro do executor de varredura. Não houve alteração do firmware,
watchdog, IR, ganhos físicos ou proteções nativas do backend. A progressão
temporizada deve continuar distinta da aferição de precisão.

## Posições observadas, sem alegação de chegada exata

Último feedback ativo associado a cada trajetória antes da próxima trajetória
ou de STOP. Nos passos 1 e 2 pode incluir o intervalo de 1 s após o nominal;
portanto a tabela não é uma medição de erro numa janela idêntica pós-chegada.

| Passo | Última posição estimada do visualizador | Erros base / ombro / última, relativos ao endpoint do plano |
|---|---|---|
| 1 | [4,714°;2,670°;−122,143°] | [−4,757°;+2,663°;+0,498°] |
| 2 | [4,714°;2,209°;−0,297°] | [−3,953°;+1,939°;+0,617°] |
| 3 | [5,242°;−0,824°;+117,857°] | [−4,549°;−0,457°;+7,341°] |

As três trajetórias tiveram ACK, mas não foi observado estado nativo `complete`
nas amostras ativas; os últimos estados eram `settling`. Concluir a lista de
passos não comprova que as três juntas atingiram os alvos. Os valores usam ADC
e mapeamento do perfil, não aferição angular externa.

Foram capturados 415 feedbacks e três comandos nativos de trajetória. Ganhos
físicos iguais em **todos os frames**: Kp [16,18,16], Ki [0,1;0;0,1],
Kd [0,02;0,02;0,02]. Picos absolutos PWM [87,60,193]. Nenhum frame de pausa
por presença; o ensaio não valida reação física ao IR.

## Resultado temporal negativo também preservado

Na janela do clock do host entre o primeiro feedback após o primeiro ACK físico
e o último feedback ativo, houve 1799 ciclos registrados, **1736 misses de
10 ms (96,498%) e 53 resets de agenda**. Jitter p99 48,967 ms, execução mediana
11,593 ms e máximo observado de execução 96,946 ms. Janela presente no ring.

O robô percorreu os passos mais rapidamente que nos testes deliberadamente a
10%, mas isso **não significa cumprimento do deadline de 10 ms**. A condição de
carga é diferente, incluindo simulação simultânea; não comparar diretamente
esses números ao ensaio A/B em repouso nem atribuir a causa exata sem isolar
cargas/perfilar. Não foram coletados CPU/PSS. Não foram subtraídos clocks
absolutos de navegador e Pi; a duração de 21,064 s é do relógio monotônico local
do cliente e a instrumentação de ciclos usa exclusivamente o relógio do host.

## Evidências e encerramento

- [Resultado e planos nativos](experiments/browser-path-50pct-2026-12-04/result.json)
- [Análise](experiments/browser-path-50pct-2026-12-04/analysis.json)
- [Captura WebSocket](experiments/browser-path-50pct-2026-12-04/browser-trace.json.gz)
- [Captura antes do RUN](experiments/browser-path-50pct-2026-12-04/before-run.png)
- [Captura após STOP](experiments/browser-path-50pct-2026-12-04/after-stop.png)
- [Hashes do frontend](experiments/browser-path-50pct-2026-12-04/frontend-source-manifest.json)
- [Manifesto](experiments/browser-path-50pct-2026-12-04/evidence-manifest.json)
- [ZIP completo](experiments/browser-path-50pct-2026-12-04.zip)

ZIP: 1.377.031 bytes; SHA-256
`af9c7b4e13ea362ed900b53701ab803f91ff4f34a77f6fa9e05194331eac5514`.
Serviço padrão mantido, sem reinício/flash. Saúde final com feedback válido,
RUN falso e PWM zero. O braço pode baixar ao perder torque, conforme aceito
pelo usuário; não foi acrescentada sustentação automática ao STOP.
