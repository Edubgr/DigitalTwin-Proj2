# Varredura da última junta após reposicionamento — 04/12/2026

**Ensaio iniciado e interrompido por desvio do ombro; varredura incompleta.**
O usuário pediu nova tentativa. O feedback mostrou uma nova pose, distinta da
referência anterior: [82,879°,−4,154°,−96,099°] no visualizador. Essa pose foi
usada como referência desta tentativa, sem retornar à pose anterior que gerava
colisão. **Não é comparação A/B nem repetição com a antiga condição inicial.**

## Protocolo e pré-check

- Serviço operacional `current_asyncio_backend`, sem reiniciar ou trocar modos.
- Dois alvos de `relink2`: 5° e 265° no atuador, −130° e +130° no visualizador.
- Referências de base/ombro mantidas em [82,879°,−4,154°]. MoveIt recebeu
  corredor de ±0,5° para essas duas coordenadas e faixa 5°–265° para a última.
- Ambos os planos aceitos, com duração nominal 6,330 s e 45,790 s. As maiores
  excursões planejadas de base/ombro foram [0,326°,0,477°] no primeiro e
  [0,008°,0,181°] no segundo. Planos fixos, sem replanejamento durante atuação.
- Escalas de planejamento 0,1; sem garra. Isso não limita PWM a 10%.
- Ganhos físicos esperados conferidos antes de RUN e em cada frame registrado:
  Kp [16,18,16], Ki [0,1;0;0,1], Kd [0,02;0,02;0,02].
- STOP adicional se base/ombro desviarem >2° da referência por 0,5 s, ou se
  a posição estimada da última junta sair de 2°–268°. Esses guards são do
  executor, não garantias instrumentais de distância de frenagem ou batente.
- Mantidos watchdog, sensor, proteções nativas, PID, PWM mínimo e limites.
  Antes do ensaio, **42 testes direcionados passaram**, não uma nova suíte completa.

## Resultado físico

| Etapa | Observado | Classificação |
|---|---|---|
| Alvo mínimo nominal 5° | Endpoint planejado 5,499°; medido 7,978°, em 7,335 s | Aproximação aceita; chegada exata não confirmada |
| Alvo máximo nominal 265° | Endpoint planejado 264,493°; movimento interrompido antes de chegar | Não concluído |
| Faixa estimada ativa da última junta | 7,648°–217,582° no atuador | Valores observados, não extremos mecânicos calibrados |
| Duração total, incluindo confirmação de STOP | 46,454 s | Não é tempo de ciclo concluído |

O executor interrompeu por **desvio de base ou ombro >2° por 0,5 s**. A análise
identificou o ombro: no último feedback ainda marcado como ativo, estava
aproximadamente em −6,297° contra referência −4,154° (desvio −2,143°);
a base estava a +0,099° da referência. Não atribuir a causa mecânica ou de
sintonia sem investigação. Os ganhos não foram alterados para compensar.

O passo 1 teve erros terminais base/ombro/terceira de
[+0,491°,−0,444°,−2,479°] relativos ao endpoint planejado, pelo feedback mapeado.
O critério aceitou aproximação de até 8° por junta após nominal+1 s, não precisão
externa ou estabilização. Não se atingiu nem confirmou o alvo máximo.

Foram registrados 896 feedbacks, todos com ganhos físicos iguais aos esperados;
nenhum frame de pausa por presença. Picos absolutos de PWM base/ombro/última:
[0,64,151]. Nenhum teste de atuação do IR foi realizado nesta varredura.

## Instrumentação temporal

Janela completa entre início do primeiro passo e último feedback ativo:
4620 ciclos, 12 misses de 10 ms (0,260%), jitter de liberação p99 7,211 ms.
Essa janela inclui o passo incompleto e o intervalo entre passos; não é ranking
de arquiteturas nem latência sensor→inibição. Não houve coleta de CPU/PSS.

## Encerramento e evidências

STOP confirmado por feedback novo, serviço padrão pronto, telemetria válida,
IR livre, RUN desligado e PWM [0,0,0]. O braço pode baixar ao perder torque,
conforme comportamento aceito pelo usuário. Sem novo flash, ajuste de ganhos,
relaxamento de tolerância ou repetição automática depois da falha.

- [Pré-check e ganhos](experiments/last-joint-sweep-retry-2026-12-04/preflight.json)
- [Planos aceitos](experiments/last-joint-sweep-retry-2026-12-04/planning-precheck.json)
- [Protocolo e hash do executor](experiments/last-joint-sweep-retry-2026-12-04/protocol.json)
- [Análise](experiments/last-joint-sweep-retry-2026-12-04/analysis.json)
- [Saúde final](experiments/last-joint-sweep-retry-2026-12-04/final-health.json)
- [ZIP bruto](experiments/last-joint-sweep-retry-2026-12-04.zip)
- [Manifesto e hashes](experiments/last-joint-sweep-retry-2026-12-04/evidence-manifest.json)

ZIP: 744.733 bytes; SHA-256
`c0b8ecee197bf0af38a3f0f4724f8af68d0e838904b9a0f4285a2ce649c8149f`.
Dados contêm feedback, planos, timing e saídas do executor, inclusive a falha.
Próximo ensaio deve rever a capacidade de manter o ombro nessa pose durante a
varredura; não simplesmente ignorar o guard ou aumentar ganhos/PWM para passar.
