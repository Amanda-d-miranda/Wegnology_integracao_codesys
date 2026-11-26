# Gateway PLC500 → Wegnology (Partida Estrela-Triângulo)

Gateway em Python que lê as variáveis de um **PLC500 (WEG/CODESYS)** por **OPC UA** e envia o estado para o **Wegnology** por **MQTT (TLS)**.

```
PLC500 (CODESYS)  --OPC UA-->  gateway.py  --MQTT/TLS-->  Wegnology
   servidor :4840              (Python)                   (dashboards, alarmes, workflows)
```

## Estrutura do projeto

| Arquivo | Função |
|---|---|
| `config.py` | Endereços, usuário, senha, certificado, variáveis e credenciais do Wegnology (**não vai para o GitHub**) |
| `certificado.py` | Gera `cliente_cert.der` e `cliente_key.pem` do cliente OPC UA (executar uma vez) |
| `descobrir_rede.py` | Diagnóstico: mostra endpoints e políticas de segurança do PLC |
| `listar_nos.py` | Lista os NodeIds das variáveis no PLC |
| `teste_leitura.py` | Lê as variáveis 5 vezes e mostra valor e tipo |
| `gateway.py` | Laço principal: lê o PLC e publica no Wegnology |
| `wegnology.py` | Cliente MQTT que envia o estado ao Wegnology |
| `requirements.txt` | Dependências (`asyncua`, `requests`, `paho-mqtt`) |

## Pré-requisitos

- Python 3.9+
- Computador do gateway na mesma faixa de rede do PLC (IP padrão da ETH1: `192.168.1.10`, então use `192.168.1.x`)
- Saída para a internet na porta **8883** (MQTT com TLS)
- Conta no Wegnology com permissão para criar dispositivos e chaves de acesso

## 1. Preparar o PLC500

1. No WPS/CODESYS, abra a **Configuração de Símbolos** e marque `Motor_1`, `Motor_2`, `M1`, `M2`, `M3` e `Tempo_1`.
2. Compile e baixe o projeto no PLC.
3. Crie um usuário no PLC com permissão de leitura.
4. Confirme que o servidor OPC UA está ativo (porta 4840). Use o **IP**, nunca o nome do host.

## 2. Instalar as dependências

```bash
pip install -r requirements.txt
```

O `requirements.txt` deve conter:

```
asyncua
requests
paho-mqtt
```

## 3. Configurar o `config.py`

Copie o modelo para `config.py` e preencha:

```python
# PLC
OPC_URL = "opc.tcp://192.168.1.10:4840"
USUARIO = "<usuario-criado-no-plc>"
SENHA = "<senha-do-usuario>"

# Wegnology
WEG_BROKER = "<endereco-do-broker-wegnology>"
WEG_PORTA = 8883
WEG_DEVICE_ID = "<id-do-dispositivo>"
WEG_ACCESS_KEY = "<access-key>"
WEG_ACCESS_SECRET = "<access-secret>"
WEG_TOPICO_ESTADO = "losant/{device_id}/state"   # confirme na sua instância
WEG_INTERVALO_S = 5.0                            # envio periódico (além de cada mudança de estado)
```

> Broker, porta e formato do tópico podem variar conforme a instância (cloud ou dedicada). Confirme na documentação da sua instalação do Wegnology.

## 4. Conectar ao PLC (OPC UA)

```bash
python descobrir_rede.py     # 1. confirma que o PLC responde e mostra os endpoints
python certificado.py        # 2. gera cliente_cert.der e cliente_key.pem (uma vez)
```

3. No PLC, em **Security Screen > Trusted Certificates**, mova o certificado do cliente para a lista de confiáveis.

```bash
python listar_nos.py         # 4. mostra os NodeIds; copie para VARIAVEIS e ajuste PREFIXO
python teste_leitura.py      # 5. confere valores e tipos (atenção ao Tempo_1)
```

## 5. Configurar o Wegnology

1. Crie um **dispositivo** (standalone) e anote o **Device ID**.
2. Cadastre os atributos, com os nomes **exatamente** iguais (maiúsculas/minúsculas, sem espaços):

   | Atributo | Tipo |
   |---|---|
   | `Motor_1`, `Motor_2`, `M1`, `M2`, `M3` | Booleano |
   | `Tempo_1` | Número (segundos) |
   | `Estado` | Número (0 = parado, 1 = estrela, 2 = triângulo) |

3. Crie uma **Access Key** e anote o **Access Key** e o **Access Secret** (o secret só aparece uma vez).

## 6. Enviar os dados ao Wegnology

O `wegnology.py` mantém a conexão MQTT em uma thread própria, com reconexão automática. Pontos importantes:

- O **Client ID** do MQTT é o próprio **Device ID**.
- Usuário = Access Key; senha = Access Secret.
- Payload publicado: `{"data": {"Motor_1": true, "Estado": 1, "Tempo_1": 3.2, ...}}`
- Envio a cada **mudança de estado** e a cada `WEG_INTERVALO_S` segundos.

No `gateway.py`, o `ciclo` recebe o publisher e envia os dados, e o `main` cria a conexão MQTT **fora** do laço de reconexão do OPC UA:

```python
import time
from wegnology import WegnologyPublisher

async def ciclo(weg):
    cliente = await criar_cliente()
    async with cliente as client:
        nos = {e: client.get_node(n) for e, n in VARIAVEIS.items()}
        anterior, ultimo_envio = None, 0.0
        while True:
            brutos = {e: await no.read_value() for e, no in nos.items()}
            dados = normalizar(brutos)
            mudou = anterior is not None and dados["Estado"] != anterior
            if mudou or time.monotonic() - ultimo_envio >= _opcao("WEG_INTERVALO_S", 5.0):
                weg.publicar_estado(dados)
                ultimo_envio = time.monotonic()
            anterior = dados["Estado"]
            await asyncio.sleep(INTERVALO_S)

async def main():
    weg = WegnologyPublisher()
    weg.iniciar()
    while True:
        try:
            await ciclo(weg)
        except Exception as erro:
            ...  # tratamento de erros existente
```

## 7. Executar

```bash
python gateway.py
```

Procure no terminal por **Conectado ao PLC500** e **Conectado ao Wegnology**. No Wegnology, abra o dispositivo e use o **log de depuração** para ver os estados chegando em tempo real.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| `BadUserAccessDenied` / `BadIdentityTokenRejected` | Usuário ou senha do PLC errados no `config.py` |
| `BadCertificateUseNotAllowed` | Gere o certificado de novo com `MODO_CA = False` |
| Certificado recusado pelo PLC | Certificado não foi movido para *Trusted Certificates* |
| Erro de conexão OPC UA | Está usando nome de host; use o IP do PLC |
| `Tempo_1` 1000x maior/menor | Ajuste `TEMPO_EM_MS` no `config.py` |
| Wegnology recusa a conexão (`rc` ≠ 0) | Access Key/Secret, Device ID ou Client ID incorretos |
| Conecta, mas não aparecem dados | Tópico, formato do payload ou nomes dos atributos divergentes |
| Timeout no MQTT | Porta 8883 bloqueada por firewall/proxy |
| Erro de certificado TLS no MQTT | Atualize os certificados raiz ou use `tls_set(ca_certs=...)` |

## Segurança

Nunca envie ao repositório: `config.py`, `cliente_key.pem` e `cliente_cert.der`. Adicione ao `.gitignore`:

```
config.py
cliente_key.pem
cliente_cert.der
__pycache__/
```

Use uma Access Key exclusiva para este gateway, para poder revogá-la sem afetar outros sistemas. Para uso contínuo, rode o gateway como serviço (systemd no Linux ou NSSM/Agendador de Tarefas no Windows).
