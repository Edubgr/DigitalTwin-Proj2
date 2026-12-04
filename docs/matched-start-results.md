# Nova aquisição com retorno à posição inicial — 04/12/2026

**Resultado: tentativa incompleta; não há um novo par A/B comparável.**
O sequencial completou o ciclo após qualificar a pose inicial. O concorrente
foi interrompido durante o retorno de preparação, antes de executar qualquer
passo da janela medida. Os dados e a falha foram preservados; não substituem
a comparação anterior em repouso nem completam a comparação física pareada.

## Autorização e protocolo anterior à execução

O usuário pediu nova aquisição com a mesma posição inicial para as duas
arquiteturas e escolheu **retorno automático**. Mantidos PID, PWM mínimo,
firmware, limites, sensor, watchdog e STOP com PWM zero. Nenhuma sustentação
automática foi adicionada ao STOP; o braço pode baixar por gravidade.

- Referência inicial, obtida pela mediana de 30 feedbacks em repouso:
  visualizador **[81,198°, 52,846°, −37,451°]**.
- Um ciclo de dois alvos por modo, na ordem sequencial→concorrente:
  [130°,33,8°,4,4°]→[76,5°,48,1°,−37,5°]. Sem garra; escalas de planejamento 0,1.
- Aquecimento em repouso de 10 s por modo; um único dono físico da USB.
- Movimento de preparação planejado pelo MoveIt, excluído da janela medida.
- Gate: 10 frames novos ao longo de pelo menos 0,4 s; variação ≤1° por junta
  nessa janela; cada posição dentro de 2° da referência comum e da partida
  medida do primeiro ensaio. Verificação adicional imediatamente antes do envio.
- Mesmo primeiro plano reservado para os dois modos; os passos posteriores
  replanejam a partir do feedback real, como no ensaio anterior. Portanto mesmo
  com gate aprovado não seria correto alegar trajetória física inteira idêntica.
- Preparação aborta por advertência/cancelamento, presença, perda de RUN/dados,
  tracking >10° por 0,5 s ou timeout nominal+10 s. Não relaxar o gate para passar.
- Endpoints dos passos medidos continuam aproximados: até 8° após nominal+1 s,
  aborto após nominal+3 s se não atendido; chegada nativa não foi redefinida.

Uma checagem inicial mais curta recusou a hipótese de estabilidade em repouso.
A aquisição seguinte de 30 frames mostrou amplitudes estimadas de
[1,055°,1,451°,0,725°]. Esses dados são ruído/movimento estimado pelo mapeamento,
não prova de deslocamento angular externo. O gate ativo de 10 frames foi mantido.

## Dados obtidos

| Item | Sequencial | Concorrente |
|---|---|---|
| Retorno de preparação | Qualificado em 0,570 s | Interrompido após aproximadamente 9,122 s |
| Partida medida do ciclo | [81,264°,52,846°,−37,418°] | Não qualificada |
| Ciclo medido de dois alvos | Concluído por aproximação | Não iniciado |
| Janela entre início do passo 1 e fim do passo 2 | 21,352 s | Não disponível |
| Ciclos temporais nessa janela | 2136 | Não disponível |
| Misses de 10 ms | 4 (0,187%) | Não disponível |
| Jitter de liberação p99 | 6,193 ms | Não disponível |
| STOP confirmado | Sim | Sim |

Não usar 9,122 s como tempo de ciclo concorrente: é preparação abortada,
incluindo espera de chegada. Não comparar essa duração aos 21,352 s do
sequencial. CPU/PSS não foram coletados nesta tentativa.

| Passo sequencial | Duração observada | Erros terminais base / ombro / terceira junta |
|---|---:|---|
| 1 | 9,998 s | +4,285° / +5,971° / +3,490° |
| 2 | 10,149 s | −4,453° / +3,022° / +0,398° |

Ambos os endpoints foram aproximações; nenhuma chegada exata/estabilizada foi
confirmada. Os erros são relativos ao plano pelo feedback ADC mapeado, não
medição angular externa calibrada.

## Motivo da interrupção

A preparação concorrente tinha duração planejada de aproximadamente 0,991 s.
O backend emitiu **`arrival_timeout`** durante a espera de chegada. O executor
respeitou a advertência e enviou STOP antes de iniciar o ciclo de comparação.
Na janela anterior à interrupção, várias leituras do ombro estavam perto de
56–57°, fora da faixa de ±2° em torno de 52,846°. A pose inicial não foi
qualificada; não se atribui essa falha à arquitetura sem ensaios adicionais.

O serviço padrão `current_asyncio_backend` foi restaurado: backend pronto,
telemetria válida, IR livre, RUN falso e PWM [0,0,0]. Nenhum firmware foi gravado.
Não houve tentativa adicional nem aumento automático de ganhos/PWM para forçar
a convergência. Para outro par, definir uma posição inicial mais reproduzível
ou uma preparação supervisionada revisada, mantendo critérios e proteções.

## Evidências e reprodução offline

- [Protocolo registrado](experiments/matched-start-2026-12-04/protocol.json)
- [Feedback de pré-check](experiments/matched-start-2026-12-04/preflight.json)
- [Resultado geral](experiments/matched-start-2026-12-04/comparison.json)
- [Análise com hashes dos executores](experiments/matched-start-2026-12-04/analysis.json)
- [Manifesto sequencial](experiments/matched-start-2026-12-04/sequential-manifest.json)
- [Manifesto concorrente](experiments/matched-start-2026-12-04/concurrent-manifest.json)
- [Estado restaurado](experiments/matched-start-2026-12-04/restored-health.json)
- [ZIP bruto de ambos, incluindo a preparação abortada](experiments/matched-start-2026-12-04.zip)

ZIP: 327.715 bytes; SHA-256
`230beb55479aa5db478e74a8a88b731e043c0169bc75afabb837acbdc941258f`.
Os brutos descompactados locais estão em
`backend/data/timing/matched-start-2026-12-04/` (ignorado pelo Git).

Antes do acionamento, **40 testes direcionados passaram**, cobrindo executor,
gate inicial, pausa por presença e transportes A/B. Isso não equivale a uma
nova execução da suíte completa, nem validação física da pausa por IR.

## Conferência posterior dos ganhos físicos

A pedido do usuário, conferidos sem movimento o arquivo persistido da Pi e o
feedback em execução do serviço restaurado. Ambos têm Kp [16,18,16],
Ki [0,1;0;0,1] e Kd [0,02;0,02;0,02]. Os 30 feedbacks do pré-check também
contêm esses ganhos físicos. Ki=12 pertence ao domínio de simulação, não ao PID
físico. Ambos os backends de teste carregam o mesmo arquivo físico no startup.

Limitação de rastreabilidade: o executor não incluiu `physical_pid` em cada
amostra compactada, e as tabelas `runs` dos SQLite de teste estão vazias. Logo
não há snapshot independente dos ganhos em execução dentro de cada modo desta
tentativa. Arquivo, pré-check e estado atual são consistentes, mas não devem ser
apresentados como auditoria contínua de ambos os processos. Conferência salva em
[pid-verification.json](experiments/matched-start-2026-12-04/pid-verification.json).
Os valores conferidos não comprovam que a sintonia seja suficiente para o gate
de posição inicial; nenhuma alteração de ganhos foi realizada nesta verificação.
