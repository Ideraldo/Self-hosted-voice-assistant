# O cliente web

Uma página que faz as vezes do aparelho enquanto o aparelho não existe. Abre no
celular ou no PC e se comporta como uma Alexa com rosto: a tela inteira é o
robozinho, toca-se nele para falar, e a resposta vem por voz. Nada da conversa
aparece escrito. O gateway a serve em `/app`.

```
http://localhost:8000/app                      # com o gateway rodando no PC
https://ideraldinho.ideraldo.com/app           # na VPS
```

Na primeira vez ela pede o token: é o `DEVICE_TOKEN` do gateway, o mesmo do
aparelho. Ele fica guardado só naquele navegador; abrir `/app?sair` o apaga.

Como usar:

- **Tocar no rosto** abre o microfone (a antena acende). Parou de falar, ele
  envia sozinho depois de 1,6 s sem palavra nova.
- **Tocar de novo enquanto ele ouve** envia na hora o que já foi ouvido. É a
  saída para lugar barulhento, onde o silêncio não chega.
- **Tocar enquanto ele fala** interrompe a resposta e já abre o microfone.
- Quando o gateway faz uma pergunta ("Qual eu cancelo?"), o microfone reabre
  sozinho depois da fala.
- A única coisa escrita é uma linha de aviso que aparece e some: "toque para
  falar", microfone negado, erro do servidor.
- Onde o navegador deixa, a tela fica acesa enquanto a página está aberta.
- `/app?debug` mostra na linha de aviso o que a página ouviu, enviou e recebeu.
  É o jeito de diagnosticar a voz num celular, que não tem console.
- `/app?teclado` mostra um campo de texto. É ferramenta de teste, não parte do
  aparelho.

No celular, "Adicionar à tela inicial" deixa a página com cara de aplicativo.

---

## O que é diferente do aparelho

O protocolo é o mesmo (`session_start`, `utterance`, `transcript`, `state`). O
que muda é onde a voz acontece e o que o cliente sabe fazer sozinho.

| | Aparelho (`device/`) | Cliente web |
|---|---|---|
| Ouvir | Whisper local | a página grava e o gateway transcreve (`POST /stt`); o reconhecimento do navegador fica de reserva |
| Falar | Piper local, com a voz treinada | Piper no gateway (`POST /tts`); a voz do navegador fica de reserva |
| Timer e alarme | locais, funcionam sem rede | não tem |
| Hora, sem rede | nível 0, por regex | não tem |
| Wake word | sim | não: é toque no rosto |

**Quem ouve também é o gateway.** A primeira versão usava o reconhecimento de
voz do navegador. No Safari do iPhone ele funcionava no primeiro turno e
morria depois que a página tocava a resposta: a segunda frase nunca chegava ao
servidor. Agora a página só grava (mp4 no iPhone, webm no Chrome), fecha a
gravação quando a pessoa para de falar ou toca de novo, e manda o arquivo; o
gateway transcreve com o faster-whisper. O microfone é solto antes de a
resposta tocar, porque com ele aberto o iPhone manda o som para o fone do
aparelho. `WEB_STT_MODEL` escolhe o tamanho do modelo; vazio desliga e a página
volta ao navegador. O `/health` mostra o modelo em `ouvido_web`.

É o mesmo caminho que o aparelho pequeno (o da caixinha) vai usar: gravar,
mandar, tocar o que volta.

**A conexão se refaz sozinha.** No celular o WebSocket morre calado quando a
tela apaga ou a aba é suspensa. Toda frase espera um sinal de vida do gateway;
se não vier em 4 s, a página refaz a conexão e manda a frase de novo, uma vez.

**O texto abaixo vale para a reserva.** A voz passa pelo navegador, e isso é
uma exceção à D2. No Chrome o
reconhecimento manda o áudio para o serviço do Google; no Safari, para o da
Apple. É de graça, não pede nada da VPS e resolve o celular hoje, mas não é o
"só offline" do aparelho. Onde o navegador não tem reconhecimento (Firefox, por
exemplo) a página avisa e só o `?teclado` funciona.

**Quem fala é o gateway, e isso é uma exceção à D15.** A primeira versão usava
a síntese de voz do navegador. No iPhone ela fica muda depois que o microfone é
usado, e nenhum ajuste de página resolveu. Então, só para este cliente, o
gateway gera o áudio de cada frase com o Piper e a página toca como mídia
comum. O gateway passa a carregar um modelo, que é o que a D15 proibia; o custo
é contido porque a voz só é carregada na primeira frase pedida.

A voz padrão é `pt_BR-cadu-medium`, baixada sozinha na primeira frase. Para
usar a voz treinada, copie `pt_BR-ideraldo-medium.onnx` e o `.onnx.json` para o
diretório de vozes no volume do gateway e ponha o nome em `WEB_TTS_VOICE`:

```bash
for f in pt_BR-ideraldo-medium.onnx pt_BR-ideraldo-medium.onnx.json; do
  docker compose --env-file .env -f gateway/docker-compose.prod.yml exec -T gateway \
      sh -c "mkdir -p gateway/data/vozes && cat > gateway/data/vozes/$f" < /tmp/$f
done
```

`WEB_TTS_VOICE` vazio desliga a voz do servidor; a página então usa a do
navegador. O `/health` mostra a voz em uso em `voz_web`.

**Sem timer nem alarme.** A página manda `local_tools: false` no
`session_start`, e o gateway deixa de oferecer essas ferramentas ao modelo
naquela sessão: uma aba de navegador não toca alarme com a tela bloqueada, e
oferecer o que vai falhar é pior que não oferecer (D19). Spotify e busca
funcionam normalmente, porque quem executa é o gateway.

**O modelo não sabe que horas são.** No aparelho, "que horas são" nem chega ao
gateway. Aqui chega, e o modelo não tem relógio. Fica para quando incomodar.

## O que foi conferido, e o que não foi

Conferido num Chrome de verdade, contra o gateway rodando com um modelo falso e
com microfone e voz simulados: token recusado, token aceito e guardado, toque,
rosto ouvindo, frase enviada, resposta falada frase a frase, rosto de volta ao
repouso, e nenhum texto da conversa na tela.

Não conferido: o microfone e a voz de verdade, que precisam de um celular e de
um ouvido; e o Safari do iPhone, onde a síntese de voz tem regras próprias.
