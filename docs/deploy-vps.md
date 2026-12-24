# Deploy do gateway na VPS

O gateway sai do PC e vai para uma VPS da Hostinger, atrás de um proxy com TLS.
O aparelho (hoje o PC, depois a Pi) continua igual: só o `GATEWAY_URL` muda.

O que sobe na VPS: dois contêineres, o `gateway` e o `proxy` (Caddy). Nenhum
modelo roda lá. STT, TTS, wake word e timers continuam no aparelho, e o LLM é
uma API de nuvem.

**Estado:** o compose de produção roda no CI a cada push (com `localhost` no
lugar do domínio). Numa VPS de verdade ele ainda não rodou.

---

## O que contratar

- **Plano:** o menor KVM da Hostinger basta. O gateway só fala HTTP e
  WebSocket; não carrega modelo nenhum.
- **Sistema:** o template de Ubuntu **com Docker**. Ele já traz o Docker e o
  Compose, que é tudo o que este deploy usa.
- **Região:** a mais perto de casa que o painel oferecer. A latência
  Brasil → gateway entra em todo turno.

Se um dia o STT e o TTS de um cliente web forem para a VPS, o plano precisa
subir: Whisper `small` em CPU pede núcleos e uns 2 GB de memória só para ele.

## 1. DNS

No painel onde o DNS do `ideraldo.com` é gerenciado, crie um registro:

| Tipo | Nome | Valor |
|---|---|---|
| A | `ideraldinho` | o IPv4 da VPS |

O gateway fica em `ideraldinho.ideraldo.com`. O nome é livre: o que importa é
ser o mesmo do `GATEWAY_DOMAIN` no `.env`. Espere o DNS propagar antes do
primeiro `up` (`nslookup ideraldinho.ideraldo.com` tem que devolver o IP da
VPS), senão o proxy pede o certificado e a Let's Encrypt não acha a máquina.

## 2. Firewall

No hPanel, na seção de firewall da VPS, crie uma regra que aceite só:

| Porta | Protocolo | Para quê |
|---|---|---|
| 22 | TCP | SSH |
| 80 | TCP | emissão do certificado e redirecionamento para https |
| 443 | TCP e UDP | o gateway (`wss://`) |

A 8000 **não** entra na lista. No compose de produção ela nem é publicada.

No SSH, use chave em vez de senha.

## 3. O código e o `.env`

Na VPS:

```bash
git clone https://github.com/Ideraldo/Self-hosted-voice-assistant.git ideraldinho
cd ideraldinho
cp .env.example .env
nano .env
```

O que preencher no `.env` da VPS:

| Variável | Valor |
|---|---|
| `DEVICE_TOKEN` | um token sorteado (comando abaixo). O mesmo valor vai no `.env` do aparelho |
| `GATEWAY_DOMAIN` | `ideraldinho.ideraldo.com` |
| `LLM_PROVIDER` | `openai-compat` (na VPS não há Ollama) |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | os do provedor escolhido |
| `LLM_TIMEOUT` | algo como `30`: sem reserva, é o que limita um provedor mudo |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | os mesmos do PC |

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Em produção o gateway **recusa subir** com o token de exemplo ou com um token
de menos de 32 caracteres. Se o contêiner ficar reiniciando, é a primeira coisa
a olhar no log.

As variáveis da seção `device` do `.env` não fazem nada na VPS; podem ficar
como estão.

## 4. Subir

Da raiz do projeto:

```bash
docker compose --env-file .env -f gateway/docker-compose.prod.yml up -d --build
docker compose --env-file .env -f gateway/docker-compose.prod.yml logs -f
```

O primeiro `up` leva alguns segundos a mais: o proxy pede o certificado. Para
conferir, de qualquer máquina:

```bash
curl https://ideraldinho.ideraldo.com/health
```

A resposta mostra o modelo, e se Spotify e busca estão ligados.

O Docker Manager do hPanel serve para ver estado e logs. O deploy em si fica
pelo SSH, porque o compose precisa do `.env` e do `Caddyfile` ao lado dele.

## 5. O token do Spotify

A autorização do Spotify abre um navegador, e a VPS não tem um. O token nasce
no PC e viaja para o volume do contêiner.

No PC (onde `python -m gateway.tools.spotify_auth` já rodou):

```powershell
scp gateway\data\spotify_token.json root@IP_DA_VPS:/tmp/spotify_token.json
```

Na VPS:

```bash
cd ideraldinho
docker compose --env-file .env -f gateway/docker-compose.prod.yml exec -T gateway \
    sh -c 'cat > gateway/data/spotify_token.json' < /tmp/spotify_token.json
rm /tmp/spotify_token.json
docker compose --env-file .env -f gateway/docker-compose.prod.yml restart gateway
```

É pelo `exec`, e não pelo `docker cp`: o `cp` grava como root, e o gateway não
consegue regravar o arquivo quando o token é renovado. Depois do `restart`, o
`/health` tem que dizer `"spotify": "on"`.

O token do app de finanças (`financas_token.json`) entra pelo mesmo caminho, com
`FINANCAS_MCP_URL` no `.env` da VPS. Se o servidor de autorização não aceita
registro dinâmico (o Supabase vem com ele desligado), cadastre antes um cliente
OAuth público com o redirect `http://127.0.0.1:8765/callback` e ponha o id em
`FINANCAS_CLIENT_ID` no PC. O `/health` tem que dizer `"financas": "on"`.

## 6. Apontar o aparelho

No `.env` do PC:

```
GATEWAY_URL=wss://ideraldinho.ideraldo.com/ws
DEVICE_TOKEN=<o mesmo token da VPS>
```

E o de sempre:

```powershell
.\.venv\Scripts\python.exe -m device.main --verbose
```

O `--verbose` mostra o tempo de cada etapa. A meta do plano é a primeira frase
em mediana abaixo de 1,5 s, em 20 turnos reais.

## Falar pelo celular

O gateway também serve o cliente web: abra
`https://ideraldinho.ideraldo.com/app` no celular e cole o token. Detalhes em
[cliente-web.md](cliente-web.md).

## Atualizar

```bash
git pull
docker compose --env-file .env -f gateway/docker-compose.prod.yml up -d --build
```

Os tokens e o certificado ficam em volumes e sobrevivem.

Se o `git pull` trouxe mudança no `gateway/Caddyfile`, reinicie também o proxy:
o `up --build` só recria o gateway, e o Caddy continua com a configuração que
leu ao subir. Foi assim que o `/tts` respondeu 404 no dia em que entrou.

```bash
docker compose --env-file .env -f gateway/docker-compose.prod.yml restart proxy
```

## Medir a espera

```bash
docker compose --env-file .env -f gateway/docker-compose.prod.yml exec gateway python -m gateway.metricas
```

Mostra onde o tempo de cada resposta foi parar, nos últimos sete dias
(`--horas 24` olha só o último). As medidas ficam no volume e sobrevivem à
atualização. São números e nomes de ferramenta; o que foi dito não é guardado.

O resumo das últimas 24 horas também vai para o log do contêiner a cada seis, e
dali se lê pelo painel da Hostinger.

### A página /painel

Uma vez só, crie a senha e veja qual é:

```bash
echo "PAINEL_SENHA=$(openssl rand -hex 16)" >> .env
grep '^PAINEL_SENHA=' .env
docker compose --env-file .env -f gateway/docker-compose.prod.yml up -d --build
docker compose --env-file .env -f gateway/docker-compose.prod.yml restart proxy
```

Abra `https://ideraldinho.ideraldo.com/painel`: qualquer usuário, e a senha acima.

### Avaliar a qualidade

```bash
docker compose --env-file .env -f gateway/docker-compose.prod.yml exec -T gateway python - < lab/avaliar.py
```

O que cada número quer dizer está em [observabilidade.md](observabilidade.md).

Para comparar um ajuste do modelo sem mexer no `.env`, a bancada de conversa
aceita a variável na linha de comando e diz a espera no fim:

```bash
docker compose --env-file .env -f gateway/docker-compose.prod.yml \
  exec -T -e LLM_REASONING_EFFORT=medium gateway python - < lab/run_conversa.py
```

## O que este deploy ainda não tem

- **Backup do volume `gateway-data`.** Perder o volume é reautorizar o Spotify
  e o app de finanças.
- **Checagem externa de saúde.** Se a VPS cair, hoje ninguém avisa.
- **Limite de tentativas de autenticação.** Um token de 32 bytes não se
  adivinha, mas nada conta nem bloqueia quem tenta.
- **Reserva do LLM.** `LLM_FALLBACK_*` existe; o Ollama de casa por túnel
  ainda não foi montado.
