# Apresentação — roteiro de 13 slides

Material editável; preencher identificação e adequar ao tempo exigido. Usar
SVGs de `figuras/` nos slides. Roteiro sugerido: 10–12 min + demonstração.

| Slide | Conteúdo essencial | Figura / fala |
|---|---|---|
| 1 — Tema e equipe | Gêmeo digital; SEM0544; autor/turma/docente a preencher | Não apresentar rascunho como entrega certificada |
| 2 — Problema | Visualizar, planejar e controlar na Pi; comparar A/B | Pergunta: concorrência melhora prazo a que custo? |
| 3 — Sistema completo | Navegador, Pi, ESP32, atuadores e feedback | `01-sistema.svg`; navegador não calcula PWM |
| 4 — Hardware | Três servos modificados, drivers externos, ADC, IR 3,3 V | `07-eletrica.svg`; esquema funcional, potência pendente |
| 5 — Malha de controle | Referência, três PID, PWM, ADC, mapeamento | `04-controle.svg`; 10 ms nominal, sem garantia hard RT |
| 6 — Referência A | Aquisição→parser→PID→envio no ciclo | `02-sequencial.svg`; resto do sistema não é single-thread |
| 7 — Variante B | Processo serial + IPC; PID/parser/API no pai | `03-concorrente.svg`; não é processo por motor |
| 8 — Sensor e STOP | Pausa, 2 s livre, rearmamento/ACK; falhas cancelam | `05-estados.svg` e `06-sequencia.svg`; PWM zero não retém braço |
| 9 — Método | 5×60 s/modo; warmup 10 s; pares alternados; 30 mil ciclos/modo | Mesma carga, USB exclusiva, monotônico e dados brutos |
| 10 — A/B em repouso | 372/373 misses; jitter p99 10,836/11,812 ms | `08-resultados.svg`; mostrar gráficos originais de apoio |
| 11 — Custo e interpretação | CPU 8,51/38,06%; PSS 82,99/98,36 MiB | Não demonstrou vantagem temporal de B; causas pedem profiling |
| 12 — Teste físico e limitações | Dois alvos por modo, ≤8°; nenhum endpoint exato | Inícios diferentes: 24,147/26,731 s não são ranking |
| 13 — Conclusão e demo | Implementação funcional + comparação honesta | Pendentes: sensor medido, falhas, potência, calibração |

## Perguntas esperadas

- **Por que não FreeRTOS com várias tarefas?** O escopo A/B escolhido é o host
  Linux; o firmware mantém a mesma proteção local e usa superloop Arduino.
- **Qual a prioridade de STOP?** Lógica, por gerações/invalidação de pendências;
  não prioridade especial do escalonador Linux.
- **Por que B não ganhou?** O resultado medido não mostra vantagem; IPC tem
  custos, mas a atribuição causal exata exige perfilamento, não suposição.
- **O que o ACK confirma?** Aceitação/aplicação do comando identificado, não
  chegada ao alvo ou frenagem mecânica.
- **O que ocorre com o torque?** STOP zera PWM; o braço pode baixar por gravidade,
  comportamento aceito pelo operador para este protótipo em área livre.
- **Qual é a latência de parada?** Ainda não medida instrumentalmente. Não
  responder 10 ms ou 250 ms como se fossem uma medição sensor→inibição.
- **O relatório já está final?** Não: faltam campos acadêmicos, potência real e
  validações claramente listadas. O material é base técnica revisável.
