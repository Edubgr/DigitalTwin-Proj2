# Path nativo a 50% nas duas arquiteturas — 04/12/2026

**Sequencial e concorrente concluíram uma passagem pelos mesmos três passos
da interface, com partidas equivalentes pelo critério pré-definido de 2° por
junta.** STOP confirmado entre modos e ao final; serviço padrão restaurado.
Concluir a lista temporizada não confirma chegada exata/estabilizada.

Este é **um par em ordem sequencial→concorrente**, não evidência estatística
de superioridade. Os atrasos de controle foram altos nas duas versões.

## Método e equivalência

- Poses da imagem, em graus do visualizador:
  [0,5;0;−122,2]→[0,5;0;0,8]→[0,5;0;125,3]. Valores visíveis arredondados,
  não exportação dos números completos do navegador original.
- Planejamento com velocidade e aceleração 50%, intervalo 1 s, uma passagem,
  sem repetição/garra. Simulação simultânea nativa ligada nos dois modos.
- Chrome abriu `/urdf` real da Pi; clicados RUN e Execute Sequence. Sem mocks,
  trajetórias Python substitutas ou alteração dos timers. Contextos novos não
  sobrescrevem os dados salvos no navegador do usuário.
- USB exclusiva, um backend por vez, unidade systemd transitória com limpeza
  de todo o grupo e restauração do serviço padrão. Aquecimento 10 s/modo.
- Preparação pelo botão individual **Position 1**, excluída da lista medida.
  Gate: dez frames novos em ≥0,4 s, amplitude ≤2° por junta, dentro de 8° da
  pose nominal de preparação. No concorrente, todos os frames também a ≤2° da
  partida medida do sequencial. Diferença novamente conferida antes do clique.
- Ganhos físicos iguais antes de RUN, entre modos e em todos os feedbacks:
  Kp [16,18,16], Ki [0,1;0;0,1], Kd [0,02;0,02;0,02]. Sem ajuste de ganhos/PWM.
- Mesmo modelo e hash das fontes centrais:
  `dd7c8312d0c878705b75bfb902634cfbff1af3c3d0c335facf93eb23646d581b`.
  Não é identificação de novo binário de firmware; não houve flash.
- Onze testes JS direcionados passaram; scripts compilados sintaticamente.
  Não foi novamente executada toda a suíte do backend.

| Partida medida, visualizador | Base | Ombro | Última junta |
|---|---:|---:|---:|
| Sequencial | 4,846° | 1,681° | −122,407° |
| Concorrente | 5,044° | 1,286° | −121,615° |
| Concorrente−sequencial | +0,198° | −0,396° | +0,791° |

Maior diferença absoluta **0,791°**, abaixo de 2°. Os primeiros pontos dos
planos nativos têm essas mesmas diferenças. Equivalência é aproximada pelo
feedback ADC mapeado, não igualdade exata ou calibração externa.

A base permaneceu perto de 5°, não exatamente no alvo nominal de 0,5°.
**Equivalência entre partidas não é precisão de posicionamento.**

## Resultado funcional

| Métrica | Sequencial | Concorrente |
|---|---:|---:|
| Clique em Path → `sequence finished` | **12,720 s** | **12,897 s** |
| Duração nominal dos passos 1 / 2 / 3 | 0,536 / 4,782 / 4,873 s | 0,575 / 4,759 / 4,859 s |
| Trajetórias medidas aceitas | 3 | 3 |
| Confirmações `complete` observadas | 0 | 0 |
| Pico absoluto PWM base / ombro / última | [83,60,175] | [81,0,160] |
| STOP confirmado | Sim | Sim |

O passo 1 é curto porque a preparação já deixou o robô perto da Position 1.
Não comparar esses ~12,8 s aos 21,064 s do ensaio anterior no modo padrão,
que partiu longe do primeiro alvo. A diferença de 0,177 s neste par não prova
superioridade universal. O Path replaneja a partir do feedback: mesmos alvos
e velocidade não impõem planos ou trajetórias físicas inteiramente idênticos.

Último feedback ativo de cada trajetória antes da próxima ou de STOP, podendo
incluir o intervalo. Erros = endpoint planejado−posição medida, em graus do
atuador; não são erros aferidos externamente numa janela idêntica de chegada.

| Modo | Passo | Erros base / ombro / última |
|---|---:|---|
| Sequencial | 1 | −4,242 / +1,782 / +0,488 |
| Sequencial | 2 | −4,433 / +1,961 / +0,218 |
| Sequencial | 3 | −4,935 / −1,482 / +6,659 |
| Concorrente | 1 | −4,733 / +0,431 / −0,268 |
| Concorrente | 2 | −4,721 / +0,218 / +0,222 |
| Concorrente | 3 | −4,226 / −0,441 / +6,846 |

Última junta ao final estimada em +118,253° / +117,923°, respectivamente,
para alvo nominal +125,3°. Últimos estados ativos `settling`, sem `complete`
observado. A lista terminou pela regra nativa temporizada, não por novo gate
externo de erro ≤8°. Nenhum evento de pausa física por presença na janela.

## Temporalidade: resultado desfavorável nas duas versões

Janela do clock do host: primeiro feedback após o primeiro ACK físico **da
lista medida** até o último feedback ativo, excluindo preparação. Ring completo.
Duração do cliente acima usa outro relógio monotônico, sem subtrair clocks.

| Métrica | Sequencial | Concorrente |
|---|---:|---:|
| Ciclos registrados | 1251 | 923 |
| Conclusões após prazo de 10 ms | 994 | 906 |
| Fração de misses | **79,456%** | **98,158%** |
| Resets de agenda | 3 | 66 |
| Jitter de liberação p99 | 38,881 ms | 49,661 ms |
| Execução mediana | 8,228 ms | 13,973 ms |
| Execução máxima observada | 22,442 ms | 31,266 ms |
| Idade do feedback p99 | 10,638 ms | 17,342 ms |

O menor **número absoluto** de misses em B não é melhora: B concluiu menos
ciclos e perdeu uma **fração maior** de prazos. Rapidez da lista não garante
deadline. Neste par, B não demonstrou benefício temporal. A carga inclui
MuJoCo, planejamento e navegador; atribuir causas exatas exige isolamento e
perfilamento. Sem CPU/PSS, garantia de WCET, repetição ou ordem contrabalançada.

![Measured native Path comparison](experiments/browser-path-ab-50pct-2026-12-04/comparison.svg)

## Artefatos e reprodução offline

- [Protocolo prévio](experiments/browser-path-ab-50pct-2026-12-04/protocol.json)
- [Análise](experiments/browser-path-ab-50pct-2026-12-04/analysis.json) e
  [CSV](experiments/browser-path-ab-50pct-2026-12-04/summary.csv)
- [Supervisor / fontes efetivas](experiments/browser-path-ab-50pct-2026-12-04/server-comparison.json)
- [Resultado A](experiments/browser-path-ab-50pct-2026-12-04/sequential/result.json) e
  [resultado B](experiments/browser-path-ab-50pct-2026-12-04/concurrent/result.json)
- [Saúde restaurada](experiments/browser-path-ab-50pct-2026-12-04/restored-health.json)
- [Manifesto de hashes](experiments/browser-path-ab-50pct-2026-12-04/evidence-manifest.json)
- [ZIP completo com feedback, planos, screenshots, timing e logs](experiments/browser-path-ab-50pct-2026-12-04.zip)

ZIP: 2.576.263 bytes; SHA-256
`bd7e7f9f089fbb76154f8d7ab56de2add8c4227d50c324f0122c9fc3feea8043`.
Hashes dos executores no protocolo; hash do analisador em `analysis.json`.
Recalcular sem operar o robô:

```powershell
.\.venv\Scripts\python.exe backend/tools/analyze_browser_path.py docs/experiments/browser-path-ab-50pct-2026-12-04
```

Ao final, `current_asyncio_backend` restaurado, telemetria válida, IR livre,
RUN falso/PWM [0,0,0]. Nenhum ganho/firmware alterado. Queda por gravidade
sem torque continua aceita; STOP não significa retenção mecânica.
