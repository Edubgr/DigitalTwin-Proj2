# Comparação A/B em repouso — 03/12/2026

**Conclusão neste cenário:** a variante concorrente não reduziu as perdas de
prazo e consumiu mais CPU e memória. Isso é um resultado válido do experimento,
não motivo para alterar os dados ou prejudicar artificialmente a referência.

## Método

- Raspberry Pi 4, aproximadamente 1 GB, mesmo firmware IR, modelo e ganhos.
- 5 execuções de 60 s por versão, após 10 s de aquecimento: 30.000 ciclos por modo.
- Ordem por pares: sequencial/concorrente, concorrente/sequencial, alternadamente.
- RUN, simulação e planejamento desligados; IR livre. Nenhum comando de movimento.
- Backend de teste em loopback; produção parada para garantir USB exclusiva.
- Mesma coleta GET/recursos a 1 Hz; clock monotônico e janela explícita.
- CPU soma backend e todos os descendentes, incluindo transporte e auxiliares IPC.
  PSS representa a soma proporcional de memória, não a soma RSS com páginas duplicadas.

Protocolo definido antes da coleta: [passive-ab-comparison.md](passive-ab-comparison.md).

## Resultados

| Métrica | Sequencial | Concorrente |
|---|---:|---:|
| Ciclos concluídos | 30.000 | 30.000 |
| Conclusões após prazo de 10 ms | 372 | 373 |
| Fração de prazos perdidos | 1,240% | 1,243% |
| Jitter de liberação p99 | 10,836 ms | 11,812 ms |
| Período observado p99 | 14,134 ms | 13,522 ms |
| Idade do feedback p99 | 10,774 ms | 16,258 ms |
| CPU — mediana das médias por execução | 8,51% de um núcleo | 38,06% de um núcleo |
| PSS — mediana das medianas por execução | 82,99 MiB | 98,36 MiB |
| Resets de agenda (>50 ms de atraso) | 0 | 0 |

Percentis temporais foram recalculados com os ciclos brutos agrupados, não pela
média dos percentis de cada execução. CPU de 100% nesta tabela equivale a um
núcleo totalmente utilizado, não a toda a Pi de quatro núcleos.

As diferenças pareadas de prazos perdidos mudaram de sinal entre execuções:
−0,017; +0,083; −0,033; −0,033; +0,017 pontos percentuais (concorrente − sequencial).
Não há evidência descritiva de vantagem consistente de prazo nessa amostra.
O custo adicional de CPU apareceu nos cinco pares: aproximadamente 29,4–30,0
pontos percentuais de um núcleo. Atribuir causas específicas exige perfilamento.

A execução interna mediana foi 0,308 ms no sequencial e 0,163 ms no concorrente,
mas os escopos são diferentes: o primeiro inclui serial no ciclo e o segundo a
executa em outro processo. **Isso não comprova menor latência de atuação.**

## Validade e limitações

- Nenhuma lacuna de coleta; nenhum novo descarte de chunks IPC nas janelas.
- Todos os ciclos registrados: feedback válido, IR livre, RUN/simulação desligados.
- Temperatura amostrada: 60,861–65,731 °C. Flags de throttling no início/fim de
  todas as execuções: zero. Nenhuma mudança de árvore de processos foi reportada.
- Mesmo hash das fontes centrais em todos os ensaios:
  `dd7c8312d0c878705b75bfb902634cfbff1af3c3d0c335facf93eb23646d581b`.
- Trabalho de fundo do SO não é totalmente controlado. A instrumentação acrescenta
  carga; seu custo deve ser investigado antes de atribuir todos os atrasos ao sistema.
- Comparação somente em repouso: não testa PID ativo, Path, garra em movimento,
  obstáculos, parada mecânica ou desempenho sob planejamento/carga adicional.
- Cinco pares suportam descrição, não uma afirmação universal de superioridade.
  Máximos são observados; não são WCET garantido. Só ciclos concluídos são contados.

O serviço operacional `current_asyncio_backend` foi restaurado e verificado com
telemetria válida, RUN desligado e PWM zero. O ensaio não mudou o modo permanente.

## Artefatos e reprodução

- [Gráficos offline — quatro painéis](experiments/ab-idle-5x60-2026-12-03/charts.html)
- [Relatório detalhado](experiments/ab-idle-5x60-2026-12-03/report.md)
- [Tabela das dez execuções](experiments/ab-idle-5x60-2026-12-03/runs.csv)
- [Análise estruturada e hashes](experiments/ab-idle-5x60-2026-12-03/analysis.json)
- [Plano/manifesto completo](experiments/ab-idle-5x60-2026-12-03/comparison.json)
- [Dados brutos compactados, saúde, recursos e logs](experiments/ab-idle-5x60-2026-12-03.zip)

Arquivo ZIP: 4.922.984 bytes; SHA-256
`cc342e1b81255dcf735bfaa7bbcf2b08263f1b50494cadad2f29006ee85af756`.

Extraia o ZIP para um diretório novo e execute
`backend/tools/analyze_comparison.py DIRETORIO` com a venv do projeto. A análise é
offline e não acessa o robô. O hash próprio do analisador é registrado no resultado;
os gráficos foram acrescentados após a coleta, sem alterar dados nem fontes do controle.

**Próximo ensaio:** comparar cenários com carga equivalente e, separadamente,
Path/sensor com supervisão física, documentando o custo da instrumentação. Não
adotar automaticamente a variante concorrente com base nesses resultados.
