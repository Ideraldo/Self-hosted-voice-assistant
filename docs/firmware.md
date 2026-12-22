# O firmware da caixinha

O aparelho de mesa é uma Waveshare **ESP32-S3-Touch-AMOLED-2.16**: tela de
480 x 480 com toque, dois microfones e alto-falante num cubo de 46 mm. O código
está em [`firmware/`](../firmware) e é um **cliente fino**: a placa grava,
manda, recebe e toca. Transcrição, modelo e voz ficam no gateway, nos mesmos
três endereços que o cliente web usa.

| etapa | onde roda | endereço |
|---|---|---|
| ouvir e detectar o fim da fala | placa | |
| transcrever | gateway | `POST /stt` (WAV cru, 16 kHz mono) |
| conversar | gateway | `wss://.../ws` |
| voz da resposta | gateway | `POST /tts`, tocado conforme chega |
| rosto | placa | o mesmo personagem do cliente web |

**Estado (22/12/2026): roda na placa.** Tela, toque, portal, Wi-Fi e conexão com
o gateway funcionam. A volta completa (ouvir, transcrever, responder em voz
alta) ainda está sendo acertada com o modo debug.

## Gravar

Precisa de um cabo USB-C **de dados** e de Python no PC. Cabo só de carga acende
a tela e o PC não vê nada: foram três até achar um que servisse.

```powershell
pip install esptool
cd $HOME\Downloads
curl.exe -L -o ideraldinho-caixinha.bin https://github.com/Ideraldo/Self-hosted-voice-assistant/releases/download/caixinha/ideraldinho-caixinha.bin
python -m esptool --chip esp32s3 write-flash 0x0 ideraldinho-caixinha.bin
```

O `esptool` acha a porta sozinho. Se ele não achar a placa, tire o cabo, segure
**BOOT**, ligue o cabo de novo com o botão apertado, solte e repita o comando.

Para voltar ao programa de fábrica, o binário está no repositório da Waveshare
(`ESP32-S3-Touch-AMOLED-2.16`, pasta `firmware/`) e se grava do mesmo jeito.

### Atualizar sem perder a configuração

O arquivo completo apaga o Wi-Fi e o token gravados na placa. Depois da primeira
vez, use o de atualização, que vai em **0x10000**:

```powershell
cd $HOME\Downloads
curl.exe -L -o ideraldinho-atualizacao.bin https://github.com/Ideraldo/Self-hosted-voice-assistant/releases/download/caixinha/ideraldinho-atualizacao.bin
python -m esptool --chip esp32s3 write-flash 0x10000 ideraldinho-atualizacao.bin
```

## Primeira configuração

Sem configuração, a caixinha vira um ponto de acesso e mostra na tela o nome da
rede (`Ideraldinho`) e uma senha de oito dígitos, nova a cada vez.

1. No celular, entre nessa rede com a senha da tela.
2. Abra `http://192.168.4.1`.
3. Preencha o Wi-Fi de casa (**2,4 GHz**), o endereço do gateway e o token do
   aparelho, e salve. Ela reinicia e entra no Wi-Fi.

Para refazer: segure o botão **KEY** enquanto liga.

Os três valores ficam na memória da placa, não no binário: o binário é público.

## Uso

| gesto | quando | o que faz |
|---|---|---|
| toque na tela | parado | começa a ouvir |
| toque | ouvindo | manda o que já foi dito, sem esperar o silêncio |
| toque | falando | interrompe a resposta |
| botão **+** (KEY) | ligado | aumenta o volume, com barra na tela e bipe |
| botão **−** (BOOT) | ligado | diminui o volume |
| segurar **+** por 1 s | ligado | mostra ou esconde o debug |
| segurar **+** | ao ligar | refaz a configuração |

Quando ele termina com uma pergunta, o microfone **reabre sozinho**, sem toque:
é só responder. Sem resposta em 7 s, ele desiste. Isso é do gateway
(`REABRIR_EM_PERGUNTA`, 0 desliga) e vale até três vezes seguidas.

O volume fica guardado. O botão do meio (PWR) é da placa: ainda não tem função aqui.

O rosto diz o estado sem texto: antena acesa e ondas é ouvindo, reticências na
boca é pensando, boca mexendo é falando, cinza de olhos fechados é sem conexão.

## Modo debug

Vem ligado por enquanto. Três linhas embaixo do rosto contam cada passo do
turno, e o mesmo texto sai pela USB. Segurar **+** esconde e mostra.

| linha | o que diz |
|---|---|
| `mic 640 (fala > 210) ouvindo` | nível do microfone agora e o limite para contar como fala |
| `gravei 3.2s pico 900 ruido 80` | o que foi gravado |
| `/stt 200 em 1.8s` | o gateway transcreveu |
| `ouvi: ...` | o texto que ele entendeu |
| `digo: ...` | a frase que veio do modelo |
| `voz: 22050 Hz, 1 canal` | começou a tocar |

Ao conectar, a caixinha toca **duas notas**: provam o alto-falante sem depender
da rede.

Pela USB: `python -m serial.tools.miniterm COM5 115200` (sai com `Ctrl+]`).

## O dia em que ela chegar

A ordem importa: cada passo isola uma peça, e o primeiro que falhar diz onde
está o problema.

1. **Antes de gravar nada**, ligue e veja o programa de fábrica: prova que tela
   e toque funcionam e que a placa não veio com defeito.
2. Grave o firmware. A tela deve mostrar a rede e a senha do portal.
3. Faça a configuração. O rosto aparece cinza e, em segundos, azul.
   Ficou cinza: Wi-Fi errado, endereço errado ou gateway fora do ar.
   Apareceu "recusou o token": o token está errado.
4. Toque e fale. A antena acende e as ondas andam; depois de 1,6 s de silêncio
   ele passa a pensar.
5. Ele responde em voz alta.

## O que é palpite até a placa chegar

- **Ganho do microfone e limiar de fala** (`som.c`): os números de partida são
  os do exemplo oficial. Dentro da caixa impressa o microfone pode precisar de
  mais ganho.
- **Brilho** (`rosto.c`): 90% conversando, 35% em repouso, e o rosto anda alguns
  pixels a cada minuto para a tela AMOLED não marcar.

## O que ainda não tem

- **Palavra de ativação.** Hoje é toque. O caminho é o microWakeWord (roda no
  ESP32-S3), com uma palavra pronta primeiro e "Ideraldinho" treinado depois.
- **Timer e alarme.** A placa se apresenta com `local_tools: false`, então o
  gateway não oferece essas ferramentas. A placa tem relógio próprio (RTC), que
  é onde o alarme deve morar para não depender da internet.
- **Atualização pelo Wi-Fi.** Hoje é pelo cabo.
- **Pré-carregar a próxima frase.** Entre uma frase e outra da resposta há a
  ida e volta ao `/tts`.
