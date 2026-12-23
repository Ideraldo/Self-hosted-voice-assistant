# O firmware da caixinha

O aparelho de mesa é uma Waveshare **ESP32-S3-Touch-AMOLED-2.16**: tela de
480 x 480 com toque, dois microfones e alto-falante num cubo de 46 mm. O código
está em [`firmware/`](../firmware) e é um **cliente fino**: a placa grava,
manda, recebe e toca. Transcrição, modelo e voz ficam no gateway, nos mesmos
três endereços que o cliente web usa.

| etapa | onde roda | endereço |
|---|---|---|
| ouvir e detectar o fim da fala | placa | |
| atender pelo nome | placa | |
| guardar e tocar timer e alarme | placa | |
| transcrever | gateway | `POST /stt` (16 kHz mono, comprimido) |
| conversar | gateway | `wss://.../ws` |
| voz da resposta | gateway | `POST /tts`, tocado conforme chega |
| rosto | placa | olhos e boca na tela inteira: a caixinha já é o corpo |

**Estado (23/12/2026): em uso na mesa.** A conversa inteira funciona, por nome ou
por toque.

**O que comprar:** a placa, com ou sem bateria, e um cabo USB-C de dados. Tela,
microfones e alto-falante já vêm nela. Os módulos e como se ligam estão
desenhados em [arquitetura.md](arquitetura.md#1-visão-geral).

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
| segurar **−** por 3 s | ligado | desliga; o botão do meio liga de novo |
| segurar o **do meio** (PWR) por 4 s | sempre, até travado | reinicia |
| tocar no **do meio** | ligado | troca entre atender pelo nome e só pelo toque na tela |
| segurar **+** por 1 s | ligado | mostra ou esconde o debug |
| segurar **+** | ao ligar | refaz a configuração |

Quando ele termina com uma pergunta, o microfone **reabre sozinho**, sem toque:
é só responder. Sem resposta em 7 s, ele desiste. Isso é do gateway
(`REABRIR_EM_PERGUNTA`, 0 desliga) e vale até três vezes seguidas.

O volume fica guardado. Quem reinicia pelo botão do meio é o chip de energia
(AXP2101), e não o programa: por isso funciona com tudo congelado.

O rosto diz o estado sem texto:

| estado | cor | rosto |
|---|---|---|
| parado | azul | olhar cerrado, sobrancelha cortada e sorriso de canto |
| ouvindo | âmbar | olhos grandes e barras dos dois lados, com o volume da sua voz |
| pensando | lilás | olha para cima, três pontos no lugar da boca |
| falando | verde | a boca abre com o volume real da voz dele e mostra um dente de ouro |
| contente | azul | uma piscadela |
| sem conexão | cinza | olhos e boca em traço |
| cochilando | azul fraco | depois de 5 min parado (1 min de noite): ronca, solta "z" e, de noite, ganha uma lua; continua atendendo pelo nome |
| dormindo | tela apagada | só na bateria: ver abaixo |

### Dormir na bateria

Fora da tomada e parado por 10 minutos de noite (23h às 7h) ou 30 de dia, ele
apaga de verdade: tela, Wi-Fi, microfone e processador. Nesse sono **ele não ouve
o nome**. Um toque na tela, o **+** ou o botão do meio o acordam, e ele leva alguns
segundos para se conectar; as duas notas dizem que está pronto.

- **Na tomada ele nunca apaga**: só cochila, e continua atendendo pelo nome. Posto
  no cabo já dormindo, percebe em até cinco minutos.
- **Alarme e lembrete tocam.** Ele religa sozinho antes, de tela apagada, acerta o
  relógio pela internet e espera a hora.
- Com o modo debug ligado ele não dorme.

Ao acordar, o debug mostra `dormi 7h10 e gastei 3%`, e o número vai para
`python -m gateway.metricas`. As regras estão em `firmware/main/sono.c`.

A bateria fica no canto superior direito: cinza no uso normal, verde com o cabo
(com raio enquanto carrega), etiqueta vermelha a partir de 15%.

## Modo debug

Vem desligado. Três linhas embaixo do rosto contam cada passo do
turno, e o mesmo texto sai pela USB. Segurar **+** esconde e mostra.

| linha | o que diz |
|---|---|
| `mic 640 (fala > 210) ouvindo` | nível do microfone agora e o limite para contar como fala |
| `gravei 3.2s pico 900 ruido 80` | o que foi gravado |
| `/stt 200 em 1.8s` | o gateway transcreveu |
| `ouvi: ...` | o texto que ele entendeu |
| `digo: ...` | a frase que veio do modelo |
| `voz 2.1s, 0 falhas, ram 71k` | tocou a frase inteira; `falhas` são as vezes que o som acabou antes de chegar mais; `ram` é o maior pedaço livre da memória interna |
| `liguei: a tela tinha travado` | por que ele reiniciou da última vez |

Ao conectar, a caixinha toca **duas notas**: provam o alto-falante sem depender
da rede.

Pela USB: `python -m serial.tools.miniterm COM5 115200` (sai com `Ctrl+]`).

## A primeira vez, passo a passo

A ordem importa: cada passo isola uma peça, e o primeiro que falhar diz onde
está o problema.

1. **Antes de gravar nada**, ligue e veja o programa de fábrica: prova que tela
   e toque funcionam e que a placa não veio com defeito.
2. Grave o firmware. A tela deve mostrar a rede e a senha do portal.
3. Faça a configuração. O rosto aparece cinza e, em segundos, azul.
   Ficou cinza: Wi-Fi errado, endereço errado ou gateway fora do ar.
   Apareceu "recusou o token": o token está errado.
4. Toque e fale. O rosto fica âmbar, com barras que seguem a sua voz; depois de
   1,1 s de silêncio ele passa a pensar.
5. Ele responde em voz alta.

## O que talvez precise de ajuste na sua

- **Ganho do microfone e limiar de fala** (`som.c`): os números de partida são
  os do exemplo oficial. Dentro da caixa impressa o microfone pode precisar de
  mais ganho.
- **Brilho** (`rosto.c`): 90% conversando, 35% em repouso, e o rosto anda alguns
  pixels a cada minuto para a tela AMOLED não marcar.

## Atender pelo nome

Diga "Ideraldinho" e fale o pedido, junto ou depois de uma pausa. As três
barrinhas no canto esquerdo dizem que o microfone está aberto. Um toque no botão
do meio desliga isso e volta ao toque na tela; a escolha fica salva.

A detecção roda na placa (`chamado.c`): nenhum som sai dela antes do nome. São 40
faixas de frequência a cada 20 ms e uma rede de 33 mil pesos escrita à mão em C,
sem biblioteca. Depois do nome, a gravação leva também o segundo e meio anterior,
e se a transcrição não tiver nada parecido com "Ideraldinho" o pedido é ignorado.

Acorda sozinho, ou não atende? `CERTEZA`, em `assistente.c`. Com o debug ligado,
`quase: 0.72` mostra quanto faltou.

Treinar de novo (as falas saem das vozes do Piper em `lab/models/piper/`):

```powershell
python -m lab.wakeword.caixinha.gerar pt_BR-ideraldo-medium pt_BR-faber-medium ...
python -m lab.wakeword.caixinha.treinar --ruidos ESC-50\audio
python -m lab.wakeword.caixinha.medir --ruidos ESC-50\audio
```

O treino usa o próprio `chamado.c` para transformar som em faixas, então o que se
mede no PC é o que roda na placa.

## Timer, alarme e lembrete

"Timer de dez minutos", "me acorda às sete e meia de segunda a sexta", "me lembra de
tomar o remédio às oito", "o que tá marcado?", "cancela o das sete". Um toque na tela
faz parar.

A internet entra para entender o pedido e para falar o lembrete. Quem guarda, conta o
tempo e toca é a placa (`agenda.c`, `tarefas.c`): marcado, o alarme toca sem internet e
sobrevive a um reinício. Depois de ficar sem energia nenhuma ela precisa de internet
uma vez, para acertar o relógio. O alarme toca alto mesmo com o volume baixo, e vai
subindo por 30 s.

## Atualizar pelo Wi-Fi

"Ideraldinho, se atualiza." Ele baixa o binário da release `caixinha`, que o CI publica
a cada mudança na `main`, confere e reinicia. Se a versão nova não falar com o gateway
em cinco minutos, ou reiniciar antes disso, a anterior volta sozinha.

Quem instalou antes de 22/12/2026 precisa do cabo mais uma vez: a memória passou a ter
dois lugares para o programa. O Wi-Fi e o token ficam onde estavam.

```powershell
python -m esptool --chip esp32s3 write-flash 0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 ideraldinho.bin 0x810000 ota_data_initial.bin
```

## O rosto no PC

`python firmware/simulador/gerar.py` compila o mesmo `rosto.c` da placa e grava um
GIF por estado e uma folha com todos em `firmware/simulador/saida/`. Precisa de
CMake, um compilador C e Pillow; na primeira vez baixa o LVGL.

## A tela que congelava (22/12/2026)

Depois de uma reunião parada, a tela não respondia ao toque nem mostrava o volume,
que mudava mesmo assim. A foto mostrava pedaços repetidos do rosto. Duas causas,
achadas lendo as bibliotecas:

- **A trava não travava.** O cabeçalho do BSP diz que `bsp_display_lock(0)` espera
  para sempre; o adaptador novo lê 0 como "não espere". Duas tarefas mexiam no
  LVGL ao mesmo tempo. Use sempre `tela_travar()`.
- **Faixas perdidas.** Com buffers na PSRAM, o driver SPI pede até 48 KB contíguos
  de RAM interna a cada faixa. Sem memória, a faixa é descartada em silêncio.
  Agora são dois buffers internos de 19 KB, reservados ao ligar.

Se mesmo assim a tela parar por 10 s, o aparelho reinicia sozinho.

A voz picotava por outro motivo: tocava direto da rede, com 65 ms de folga. Agora
cada frase é baixada inteira enquanto a anterior toca, e só começa com 400 ms
guardados (`voz.c`).

## A voz que gaguejava e cortava (22/12/2026, a segunda vez)

O log do proxy mostrou o motivo: 15 downloads de voz interrompidos no meio num dia,
alguns parados por mais de 10 s. O servidor estava ocioso; o problema era o caminho
até a placa. O que mudou:

- **Som comprimido** (`adpcm.c`): 11 KB/s em vez de 44, nos dois sentidos.
- **Uma conexão só, que fica aberta** (`nuvem.c`). Antes cada frase abria a sua, com
  um aperto de mão de TLS. Ela é aberta enquanto a pessoa ainda está falando.
- **Retomada:** 3 s sem nenhum byte e o pedido é refeito, continuando de onde parou.
- **Começa conforme o Wi-Fi:** com rede boa, na hora; com rede ruim, espera juntar o
  bastante para não parar no meio (`da_para_tocar`, em `voz.c`).
- **1,1 s de silêncio** encerra a sua fala, em vez de 1,6.

A placa conta o estado dela em cada pedido, e o gateway anota:
`caixinha: wifi=-61dBm ram=70k falhas=0 cortadas=0 refeitos=1`. Sinal abaixo de
-75 dBm é Wi-Fi fraco: aproxime o roteador antes de procurar defeito no código.
