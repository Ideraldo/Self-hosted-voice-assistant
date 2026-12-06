# O cliente web

Uma página que faz as vezes do aparelho enquanto o aparelho não existe: abre no
celular ou no PC, conversa por texto ou por voz, e mostra o mesmo robozinho do
rosto. O gateway a serve em `/app`.

```
http://localhost:8000/app                      # com o gateway rodando no PC
https://ideraldinho.ideraldo.com/app           # na VPS
```

Na primeira vez ela pede o token: é o `DEVICE_TOKEN` do gateway, o mesmo do
aparelho. Ele fica guardado só naquele navegador; "trocar token" o apaga.

No celular, "Adicionar à tela inicial" deixa a página com cara de aplicativo.

---

## O que é diferente do aparelho

O protocolo é o mesmo (`session_start`, `utterance`, `transcript`, `state`). O
que muda é onde a voz acontece e o que o cliente sabe fazer sozinho.

| | Aparelho (`device/`) | Cliente web |
|---|---|---|
| Ouvir | Whisper local | o reconhecimento de voz do navegador |
| Falar | Piper, com a voz treinada | a voz de síntese do navegador |
| Timer e alarme | locais, funcionam sem rede | não tem |
| Hora, sem rede | nível 0, por regex | não tem |
| Wake word | sim | não: é toque no microfone |

**A voz passa pelo navegador, e isso é uma exceção à D2.** No Chrome o
reconhecimento manda o áudio para o serviço do Google; no Safari, para o da
Apple. É de graça, não pede nada da VPS e resolve o celular hoje, mas não é o
"só offline" do aparelho. Onde o navegador não tem reconhecimento (Firefox, por
exemplo) o microfone some e sobra o teclado, que funciona em qualquer lugar.

**Sem timer nem alarme.** A página manda `local_tools: false` no
`session_start`, e o gateway deixa de oferecer essas ferramentas ao modelo
naquela sessão: uma aba de navegador não toca alarme com a tela bloqueada, e
oferecer o que vai falhar é pior que não oferecer (D19). Spotify e busca
funcionam normalmente, porque quem executa é o gateway.

**O modelo não sabe que horas são.** No aparelho, "que horas são" nem chega ao
gateway. Aqui chega, e o modelo não tem relógio. Fica para quando incomodar.

## O que foi conferido, e o que não foi

Conferido num Chrome de verdade, contra o gateway rodando com um modelo falso:
token recusado, token aceito e guardado, envio por texto, resposta na tela,
reconexão depois de recarregar.

Não conferido: microfone e voz, que precisam de um celular e de um ouvido; e o
Safari do iPhone, onde a síntese de voz tem regras próprias.
