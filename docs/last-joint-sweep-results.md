# Varredura da última junta — pré-check de 04/12/2026

**Ensaio físico não iniciado: varredura rejeitada no planejamento.**

Após novo pedido e reposicionamento, houve outra tentativa, com planos aceitos
e atuação parcial, documentada [separadamente](last-joint-sweep-retry-results.md).
O presente registro preserva o pré-check anterior que não enviou movimento.

O usuário autorizou testar `relink2` em 5° e 265° no domínio do atuador,
equivalentes a −130° e +130° no visualizador, com margem de 5° dos limites
configurados. A referência inicial mantida foi
[81,198°,52,846°,−37,451°] do visualizador. Os alvos pedidos foram:

- Mínimo com margem: [81,198°,52,846°,−130°].
- Máximo com margem: [81,198°,52,846°,+130°].

Base e ombro deveriam permanecer nas referências, sem alterar ganhos, limites,
firmware, watchdog ou intertravamento. O pré-check usou escalas 0,1 e apenas
requisições de planejamento; não enviou RUN, PWM ou comandos de trajetória.

| Etapa planejada | Resultado |
|---|---|
| Pose física atual → referência inicial | Plano aceito, duração nominal 10,246 s; **não executado** |
| Referência inicial → mínimo 5° | Rejeitado, `error_code=99999` |
| Mínimo 5° → máximo 265° | Rejeitado, `error_code=-2`; parte de uma pose mínima já inválida |

Os logs ROS mostram colisão **modelada entre `base_link` e `gripper_1`**:
falha em obter estados válidos para a árvore de destino no primeiro trecho e
colisão inicial/estados inválidos na tentativa seguinte. O planejador tentou
ajustar internamente o estado inicial, mas a validação final rejeitou o plano;
nenhum resultado inválido foi usado para atuação.

Isso não é inspeção visual de contato real nem prova de que o máximo isolado
seja inalcançável a partir de outra pose. A validação independente da trajetória
referência inicial→máximo não foi realizada neste pré-check. Não afirmar que
o curso 0°–270° inteiro é livre de colisão apenas porque aparece no perfil.

**Nenhum novo movimento ocorreu.** Serviço padrão permaneceu ativo; estado
final: telemetria válida, IR livre, RUN falso e PWM [0,0,0]. Nenhuma troca de
arquitetura, reinício ou gravação de firmware nesta tentativa. Nenhuma nova
medição de precisão/tempo de atuação foi produzida.

Para prosseguir, é necessário escolher uma faixa menor livre de colisão ou
uma referência de base/ombro diferente, validada no modelo e pelo operador.
Não desabilitar colisões para forçar o curso solicitado. Se o contato modelado
não corresponder à montagem, revisar geometria/calibração antes de repetir.

Evidências locais:
[planos e pré-check](experiments/last-joint-sweep-2026-12-04/planning-precheck.json),
[saúde final](experiments/last-joint-sweep-2026-12-04/final-health.json) e
[ZIP com diagnóstico ROS](experiments/last-joint-sweep-2026-12-04.zip).
