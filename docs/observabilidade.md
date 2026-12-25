# Observabilidade, custos e evals: como funciona e por quê

Um guia para estudar com o código do lado. Cada parte diz a ideia, onde ela está
aqui, e como se faz em sistemas maiores.

## 1. O que muda quando há um modelo no meio

Num serviço comum, "está no ar e respondeu 200" quase basta. Com um modelo, dá para
estar no ar, responder rápido e responder errado. Por isso são quatro perguntas:

| Pergunta | Quem responde |
|---|---|
| Está demorando? Onde? | rastro do turno |
| Está falhando? | registro de erros |
| Quanto custa? | contagem de tokens |
| A resposta presta? | evals |

## 2. O rastro: uma conversa, várias etapas

Uma ida e volta passa por três pedidos separados (`/stt`, WebSocket, `/tts`). Sozinhos,
os tempos não dizem nada; é preciso juntá-los. A ideia padrão é o **trace** (a
operação inteira) feito de **spans** (cada etapa), todos com o mesmo código.

Aqui o trace é o `turno`, um código de 8 letras criado em `Metricas.comecar_turno`:

```
turno 3f9a1c20                                            (exemplo)
  stt     ouvir a fala        2,20 s
  llm     pedir a resposta    1,28 s   6.300 tokens, US$ 0,00012
  voz     gerar o áudio       0,33 s
  espera  o que a pessoa sentiu, medido na caixinha: 5,80 s
```

**Por que um `ContextVar`.** Quem faz o pedido ao modelo está várias funções abaixo de
quem abriu o turno. Passar o código por todas sujaria as assinaturas; uma variável
global misturaria duas conversas ao mesmo tempo. O `ContextVar` do Python é uma
global por tarefa. O OpenTelemetry faz igual.

**Por que medir na caixinha.** A soma das etapas do servidor nunca dá a espera real:
falta o silêncio que encerra a fala, a rede e a folga do áudio. Só a ponta sabe.

## 3. Metade e 9 em 10, e não a média

Com nove respostas de 2 s e uma de 20 s, a média é 3,8 s, um valor que ninguém viveu.
Usa-se:

- **p50 (mediana)**: metade foi até aqui. É o dia normal.
- **p90**: 9 em 10 foram até aqui. É o que irrita.

A distância entre os dois é um diagnóstico. **Os dois altos**: a etapa é lenta. **Só o
p90 alto**: algo ocasional, como fila, disputa de CPU ou nova tentativa. Em 24/12 o
Whisper tinha p50 de 2,2 s e p90 de 10,9 s: a causa é ocasional, e trocar o modelo de
voz não resolveria. Por isso cada turno passou a gravar a `carga` da máquina. Se os
lentos tiverem carga acima de 1 (um núcleo), é disputa.

Com 19 medidas, o p90 depende de duas delas. Trate como pista, não como prova.

## 4. Custo: quatro contadores, quatro preços

O modelo cobra por **token**, um pedaço de palavra. Haiku 5.5, por milhão de tokens,
[conferido em 24/12/2026](https://platform.claude.com/docs/en/about-claude/pricing):

| Contador | O que é | Preço |
|---|---|---|
| entrada | o que é mandado e não estava no cache | US$ 0,10 |
| escrita no cache (1 h) | o prompt fixo, na primeira vez | US$ 0,20 |
| leitura do cache | o prompt fixo, nas seguintes | US$ 0,01 |
| saída | o que ele escreve, inclusive pensando | US$ 0,50 |

Três coisas saem daí:

1. **O modelo não lembra de nada.** Cada pergunta manda de novo o prompt, a descrição
   das ferramentas e a conversa. São uns 6 mil tokens para ouvir "que horas são".
2. **O cache é o que segura a conta.** Ler custa 10 vezes menos que mandar. Só vale se o
   começo do pedido for idêntico: um horário no prompt jogaria tudo fora.
3. **Saída é o token mais caro**, então resposta curta economiza dinheiro e tempo.

A conta está em `gateway/custos.py`. As decisões:

- **Medir na saída** (`AnthropicProvider`), e não no turno. O aquecimento e a resposta
  que a pessoa interrompe são cobrados e não aparecem em turno nenhum.
- **Gravar tokens e dólares.** Token permite recalcular; dólar não muda quando a tabela
  mudar.
- **Modelo sem preço vira "sem preço", nunca zero.** Zero pareceria de graça.
- **Limite diário como disjuntor.** É conferido antes do pedido e relido do disco ao
  subir, senão um servidor reiniciando sem parar nunca chegaria nele.

É estimativa. A verdade é a fatura, no Console da Anthropic, onde também dá para pôr
um limite que não depende deste código.

## 5. Erros

Falha tratada é invisível: ele diz "deu um erro aqui", a sessão continua, e ninguém
fica sabendo que a busca falha toda noite. Cada `except` que vira frase agora também
vira linha. Vai só **onde** e **que tipo**, porque a mensagem pode trazer o que foi dito.

## 6. A versão do prompt

O prompt é código: mudar uma frase muda o comportamento. Cada pedido grava um código
curto (hash) do prompt com as ferramentas. No painel, a tabela de versões compara
tempo, tamanho e custo antes e depois, sem ninguém lembrar que dia mudou.

## 7. Evals: teste para o que não tem resposta exata

Teste comum: mesma entrada, mesma saída. O modelo responde diferente a cada vez, e
"Foi o Machado" e "Machado de Assis!" estão certas. Um eval tem três partes:

1. **Casos** (`CASOS` em `lab/avaliar.py`): o que se diz e o que se espera. Os melhores
   nascem de defeito real. Ele errou com você? Vira uma linha.
2. **Conferência**, da mais barata para a mais cara:
   - **por código**: citou o nome, coube em 14 palavras, chamou `criar_alarme` com 7 e
     30. De graça e não erra. Tudo o que der, vai aqui.
   - **por modelo-juiz**: "soa como um amigo?". Só para o que código não vê.
3. **Nota comparada** com a rodada anterior.

As decisões, e o erro que cada uma evita:

- **Três vezes cada caso.** Uma rodada só mede sorte. Cair de 3 para 2 é ruído; de 3
  para 1 é aviso.
- **O juiz é um modelo mais forte.** Do mesmo tamanho, tende a aprovar os próprios erros.
- **Sim ou não, com um critério por caso.** Nota de 1 a 10 varia sem motivo, e critério
  vago ("é boa?") premia resposta longa e educada, o contrário do que se quer aqui.
- **O motivo vem antes da nota**, para ele raciocinar antes de decidir.
- **O juiz também é testado** (`GABARITO`). Se erra o que já tem resposta, a nota não vale.
- **Ferramentas de mentira.** Avaliar "toca Evidências" não pode tocar música na sala. O
  que se mede é se ele **pediu** a certa.
- **Aviso de pane reprova.** No primeiro ensaio, com o modelo fora do ar, "Nao consegui
  falar com o modelo" passou em vários casos: era curta e educada.

**Como usar.** Rode antes de mexer no prompt, mexa, rode depois. Melhorou o caso que
você queria sem piorar outro? Fica. Quando a nota chega a 100%, os casos ficaram
fáceis: junte outros.

**Um exemplo real.** A primeira rodada, em 25/12/2026, deu 91% e achou dois defeitos.
"Manda parabéns pra ele" foi 0 de 3: ele perguntava "Quem é ele?" e emendava "Me fala
o nome". Parece bom de ler, mas o microfone só reabre quando a pergunta é a última
coisa dita. A causa era uma linha do prompt: "termine com afirmação".

**Não cole a frase do teste no prompt.** Ele passaria naquele caso e só nele. A correção
descreveu o comportamento, e cada caso corrigido ganhou um **primo** com outra frase.
Se o original passa e o primo não, o prompt decorou a prova.

**O que ele não mede:** o Whisper, a voz e a vida real. Ele começa do texto. Nota boa
com você irritado quer dizer que falta caso.

## 8. O que não é guardado

Nem áudio nem conversa. O preço dessa escolha: vendo uma linha estranha, não dá para
saber o que foi dito. Em produto com muitos usuários o comum é guardar uma amostra,
com consentimento e prazo para apagar, e montar os evals a partir dela.

## 9. O mesmo, em escala

| Aqui | Em time grande |
|---|---|
| `turno`, linha JSON | trace e span, OpenTelemetry |
| `metricas.jsonl` | ClickHouse, Prometheus |
| `/painel` | Grafana, Langfuse, LangSmith, Datadog |
| `lab/avaliar.py` | promptfoo, Braintrust, rodando no CI |
| limite diário | orçamento por cliente e alerta |

Estudar por estes nomes: *LLM tracing*, *token accounting*, *LLM-as-a-judge*, *golden
dataset*, *regression evals*, *offline e online evaluation*.
