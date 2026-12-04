# Path físico nas duas arquiteturas — 03/12/2026

**Os dois modos executaram um ciclo pelos mesmos dois alvos**, com critério de
aproximação explicitamente autorizado pelo usuário. As quatro transições foram
aceitas com erro de até 8° por junta; **nenhuma recebeu confirmação de chegada
exata/estabilizada do backend**. Não confundir completar a sequência com precisão.

## Condições

- Operador confirmou reposicionamento após rejeição anterior por colisão inicial.
- Alvos do visualizador: Position 1 = [130°, 33,8°, 4,4°];
  Position 2 = [76,5°, 48,1°, −37,5°]. Sem comandos de garra.
- Ampliação moderada perto das poses fornecidas: até 5° de alteração por junta,
  mantendo os alvos nominais a pelo menos 5° dos limites configurados. A tolerância
  terminal de planejamento MoveIt continua 0,01 rad; os endpoints planejados podem
  diferir ligeiramente dos alvos nominais.
- Velocidade/aceleração de planejamento a 10%. Não significa limitar PWM a 10%:
  o PID continua usando o intervalo de PWM previamente configurado.
- Mesmos PID, limites, firmware e intertravamento. Replanejamento a partir da
  medição antes de cada passo; nenhuma verificação de colisão foi desativada.
- Após tempo nominal +1 s, aceitar aproximação somente se erro máximo por junta
  for ≤8°. Após nominal +3 s sem atender, interromper. STOP obrigatório entre
  ensaios e no final, confirmado com feedback novo e PWM zero.

## Resultados funcionais

Erros abaixo são estimados pelo feedback/mapeamento ADC e relativos ao endpoint
do plano, não uma medição angular externa calibrada.

| Modo | Passo | Duração observada do passo | Erros terminais base / ombro / terceira junta | Resultado |
|---|---:|---:|---|---|
| Sequencial | 1 | 12,260 s | +4,499° / +1,628° / +3,305° | Aproximação aceita |
| Sequencial | 2 | 10,171 s | +0,736° / +7,769° / −0,692° | Aproximação aceita |
| Concorrente | 1 | 14,696 s | +1,563° / +6,870° / +3,350° | Aproximação aceita |
| Concorrente | 2 | 10,407 s | −4,260° / +4,444° / +0,005° | Aproximação aceita |

- Sequencial: ensaio 24,147 s, 474 mensagens de feedback; STOP confirmado.
- Concorrente: ensaio 26,731 s, 516 mensagens de feedback; STOP confirmado.
- Intertravamento de presença não foi acionado durante esses ciclos. Portanto
  este ensaio não valida ainda a pausa/retomada física por obstáculo.
- Pico absoluto de PWM base/ombro/terceira junta: [115,156,135] no sequencial e
  [124,255,131] no concorrente, sem aumento de parâmetros pelo executor.

## Temporalidade — descrição, não ranking

| Modo | Ciclos na janela de movimento | Deadlines de 10 ms perdidos | Jitter p99 |
|---|---:|---:|---:|
| Sequencial | 2377 | 3 (0,126%) | 6,775 ms |
| Concorrente | 2631 | 2 (0,076%) | 6,529 ms |

São apenas um ciclo por modo, com **poses iniciais diferentes**. Sequencial:
[125,70°,11,84°,−57,66°]; concorrente: [75,86°,110,34°,−36,03°]. O percurso inicial
foi replanejado a partir dessas medições, e não houve reset idêntico. Logo os
tempos totais não demonstram que uma arquitetura é mais rápida. A carga de coleta
também difere da comparação em repouso, que incluía amostragem de recursos.

## Observação física importante

A última posição estimada do ombro no sequencial foi 79,45° no domínio do servo;
ao iniciar o concorrente, a leitura era aproximadamente 24,73°. Essa mudança
entre STOP e o ensaio seguinte foi posteriormente contextualizada pelo usuário:
**o braço cai por gravidade quando o torque é retirado**. O usuário confirmou
que esse comportamento é esperado e aceito para o protótipo pequeno com a área
livre. Mantido STOP/PWM zero, sem acrescentar sustentação automática. Isso é
compatível com a mudança observada, sem constituir aferição independente de toda
a trajetória ou calibração. Distinguir inibição elétrica de retenção mecânica;
não apresentar STOP como imobilização ou garantia universal de segurança.

## Artefatos

- [Resumo completo](experiments/powered-ab-two-poses-summary.json)
- [Análise compacta](experiments/powered-ab-two-poses-analysis.json)
- [Aprovação dos alvos](experiments/powered-ab-approved-poses.json)
- [Feedback, planos, timing e logs](experiments/powered-ab-two-poses-2026-12-03.zip)
- [Estado restaurado](experiments/powered-ab-retry-restored-health.json)

ZIP: 666.060 bytes; SHA-256
`0e73727212f5664355ec6c95ec7acf1fdd6c2e5aea17e60c65c4247109facb9b`.
Originais descompactados em
`backend/data/timing/powered-ab-two-poses-retry-2026-12-03/` (ignorado).

Ao final: serviço padrão `current_asyncio_backend` restaurado, telemetria válida,
IR livre, RUN desligado e PWM [0,0,0]. Nenhuma gravação de firmware foi realizada.
