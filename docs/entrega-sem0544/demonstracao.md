# Demonstração — checklist e coleta pendente

**Este roteiro não executa comandos.** Movimento, desconexões e reinicializações
dependem de nova autorização/supervisão do operador; não fazem parte da geração
documental. Não colocar mãos/pessoas na trajetória para provocar o IR.

## Antes da apresentação

- [ ] Preencher autor/turma/docente e conferir rubrica original.
- [ ] Conferir montagem e dados de fonte/driver; fotografar etiquetas sem segredos.
- [ ] Área livre inclusive para a descida por gravidade; corte de alimentação acessível.
- [ ] Confirmar telemetria válida, IR disponível/livre, RUN falso e PWM zero.
- [ ] Um único dono da USB; não abrir monitor serial em paralelo ao backend.
- [ ] Conferir modo ativo na saúde/diagnóstico; mudar modo exige reinício, não hot swap.
- [ ] Ensaiar boot, serviços, rede/hotspot e navegador offline, sem presumir persistência.
- [ ] Ter PDF/HTML e gráficos locais como contingência; identificá-los como dados gravados.

## Roteiro ao vivo, 5–7 min

| Etapa | Mostrar | Critério / cuidado |
|---|---|---|
| 1 | Acesso pelo navegador; modelo, dashboard e diagnóstico | Assets locais; distinguir simulado e físico |
| 2 | Aquisição de posição/IR, PWM zero e RUN desligado | Mostrar idade/validade; não só números se movendo |
| 3 | Planejamento e visualização de Path pequeno previamente aprovado | Rejeição não deve ser ignorada; sem forçar limites |
| 4 | RUN explícito, se autorizado e ensaiado | Explicar que PID roda na Pi; operador acompanha |
| 5 | Evento IR com objeto apropriado fora da trajetória | Demonstrar inibição e pausa; não confundir descida com PWM ativo |
| 6 | Remover objeto; aguardar 2 s continuamente livre | Nova presença reinicia; rearmamento e ACK antes de retomar |
| 7 | STOP manual e diagnóstico final | Não retoma automaticamente após STOP; PWM zero confirmado |
| 8 | Mostrar dados A/B gravados | Não executar benchmark longo nem trocar arquitetura durante movimento |

Se uma etapa não tiver sido previamente validada, apresentá-la como pendência
e mostrar a máquina de estados, não improvisar um teste físico durante a banca.

## Ensaios ainda necessários — ficha de evidência

Para cada ensaio registrar data, operador, revisão do host, identidade do
firmware efetivo, modo, pose inicial, alimentação, carga, objetivo, eventos,
observado/esperado, STOP final, artefato e resultado (passou/falhou/não testado).

| Ensaio proposto | Aceitação a verificar | Estado atual |
|---|---|---|
| IR durante Path repetido no navegador | Pausa e preservação do passo; 2 s livres; continuação sem pular passos/garra | Pendente físico documentado |
| Nova presença durante contagem | Contagem reinicia; sem PWM indevido | Pendente medição física |
| STOP durante pausa | Cancela; liberar sensor não reinicia | Mecanismo/testes de software; demo física pendente |
| Perda de USB/telemetria | Inibe/cancela; reconexão não restaura RUN antigo | Série física completa pendente |
| Perda de Wi-Fi/lease | Cancela após política de lease; sem retomada indevida | Série física completa pendente |
| Reboot ESP/host | Identidade/estado inválido cancelam; RUN explícito após recuperação | Demo final pendente |
| Boot/hotspot offline | Serviços e acesso local recuperam após reinício | Persistência da configuração ainda a validar |

## Medição da latência de inibição elétrica

Proposta, **não resultado**: capturar OUT do IR e EN/PWM dos drivers com um único
analisador lógico/osciloscópio, respeitando níveis e referência elétrica da
montagem. Definir t0 = transição válida LOW; t1 = início da condição de inibição
mantida nas saídas relevantes. Documentar frequência de amostragem, incerteza,
polaridade e qual sinal confirma realmente ausência de acionamento no driver.
Também distinguir t1 da recepção no host e do deslocamento mecânico posterior.

O plano do diário sugere inicialmente 30 eventos por modo, com fases variadas;
executar apenas quando a instrumentação e a montagem forem conferidas. Reportar
n, mediana, p95, p99 e máximo observado; não prometer WCET ou segurança certificada.

## Encerramento / contingência

- Confirmar RUN desligado e PWM zero com feedback novo; braço pode baixar.
- Em telemetria inválida, não assumir que a tela comprova o estado físico.
- Em comportamento inesperado, usar corte físico sob responsabilidade do operador.
- Registrar falha, sem esconder o ensaio nem alterar ganhos/limites para passar.
- Não publicar senhas, endereços privados de acesso ou chaves na apresentação.
