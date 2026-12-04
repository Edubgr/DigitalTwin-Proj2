# Pacote documental — SEM0544

**Estado: versão técnica para revisão, não entrega final certificada.** O conteúdo
descreve o que está implementado e medido, sem transformar pendências em resultados.

## Arquivos

| Material | Conteúdo |
|---|---|
| [relatorio.md](relatorio.md) | Relatório-base nas 13 seções do roteiro registrado |
| [diagramas.md](diagramas.md) | Diagramas Mermaid editáveis e links para figuras SVG |
| [tabelas.md](tabelas.md) | Hardware, pinagem, tarefas, prazos, sincronização, comunicação e evidências |
| [apresentacao.md](apresentacao.md) | Roteiro de 13 slides, com notas para apresentação |
| [demonstracao.md](demonstracao.md) | Checklist e roteiro de demonstração, sem execução automática |
| [anexo-tecnico.html](anexo-tecnico.html) | Diagramas e tabelas em inglês, offline e imprimíveis |
| [anexo-tecnico.pdf](anexo-tecnico.pdf) | Exportação do anexo visual, em formato paisagem |
| `figuras/*.svg` | Figuras vetoriais para inserir no relatório/slides |
| `evidencias.json` | Valores extraídos dos artefatos e hashes usados na geração |
| `gerar_anexos.py` | Gerador offline das figuras, HTML e evidências; não acessa o robô |

A narrativa principal está em português. As figuras/anexo HTML usam inglês para
manter a terminologia da aplicação e a acessibilidade da página `lang="en"`.

## O que pode ser afirmado

- Existem três modos: padrão assíncrono/threaded, referência sequencial do trecho
  aquisição–controle–envio e variante concorrente com **transporte serial** em processo.
- O PID, API e parser não foram separados em processos próprios na variante B.
- A escrita SQLite já tem uma **thread** dedicada no processo pai, em ambos os modos.
- A/B em repouso: cinco execuções de 60 s por modo, 30.000 ciclos por modo.
- Ensaio físico funcional: um ciclo por modo, mesmos dois alvos, aproximação
  autorizada de até 8°; nenhuma chegada exata/estabilizada foi confirmada.
- O usuário confirmou que o braço baixa por gravidade quando o torque é removido;
  esse comportamento foi aceito para o protótipo pequeno em área livre. PWM zero
  deve ser descrito como inibição elétrica, não retenção mecânica.

## Confirmações ainda necessárias antes da entrega

**Atualização de 04/12/2026:** houve uma
[nova tentativa com retorno automático à mesma posição inicial](../matched-start-results.md).
O sequencial completou o ciclo, mas a preparação concorrente foi interrompida
por `arrival_timeout`. **Não há novo par físico comparável**; os resultados
anteriores deste pacote continuam identificados como históricos.

Também foi realizada uma [passagem pelo Path nativo a 50%](../browser-path-50pct-results.md),
concluída em 21,064 s pela progressão temporizada da interface. Não confirma
chegada exata nem constitui par A/B; a carga com simulação simultânea apresentou
alto número de misses, documentado no resultado. Não substituir tabelas históricas
por essa condição de carga diferente.

**Resultado posterior:** [Path nativo a 50% em A e B, com partidas equivalentes](../browser-path-ab-50pct-results.md).
Um par concluído: 12,720 s / 12,897 s, diferença inicial máxima 0,791°.
Não há confirmação de chegada exata nem ranking estatístico. Frações de misses
sob essa carga: 79,456% / 98,158%; resultado negativo preservado. Esse novo par
não torna bem-sucedida a tentativa anterior que abortou na preparação.

1. Nome completo, identificação acadêmica, turma, docente e formato exigido.
2. Modelos dos três motores modificados, drivers e servo da garra.
3. Tensões/correntes e identificação das fontes, proteções e fiação de potência.
4. Foto final da montagem e conferência do esquema funcional com o circuito real.
5. Ensaios de sensor/retomada e falhas com evidência temporal; boot/hotspot da demo.
6. Conferir a rubrica original: a referência deste pacote é a transcrição no diário.
7. Congelar uma revisão final e registrar qual binário está efetivamente na ESP32.

As últimas medições usaram o firmware IR já instalado. A limpeza posterior dos
fontes removeu o ultrassom, mas **não foi gravada na placa**. A revisão publicada
conhecida é `c0bdd65`; os ensaios físicos posteriores e este pacote precisam de
novo checkpoint quando revisados. Não inventar que um commit posterior gerou os
dados históricos: usar os hashes presentes nos manifestos.

## Regeneração

Na raiz do repositório:

```powershell
.\.venv\Scripts\python.exe docs/entrega-sem0544/gerar_anexos.py
```

Para também atualizar o PDF, com Playwright da venv e Chrome já instalado:

```powershell
.\.venv\Scripts\python.exe docs/entrega-sem0544/gerar_anexos.py --pdf
```

O gerador lê apenas fontes/resultados locais. O PDF é exportado do HTML com
impressão do navegador; não é uma nova medição. Arquivos de potência/credenciais
privadas não são incluídos. Nenhum comando deste pacote habilita RUN.
