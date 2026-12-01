import asyncio
import json
import logging
import sqlite3

import requests
from asyncua import Client, ua

# ================== CONFIGURAÇÃO (ajuste aqui) ==================
OPC_URL = "opc.tcp://192.168.0.10:4840"
MES_URL = "https://192.168.0.30/api"          # URL base do OpenMES
TOKEN   = "COLE_SEU_TOKEN_AQUI"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

# Prefixo do NodeId copiado do UaExpert (tudo ANTES do nome da variável)
PREFIXO = "ns=4;s=|var|CODESYS Control Win V3 x64.Application.GVL_MES."

INTERVALO = 1.0   # segundos entre ciclos
# ================================================================

logging.basicConfig(
    filename="middleware.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

# ---------- Fila local (para não perder dados se o MES cair) ----------
db = sqlite3.connect("fila.db")
db.execute("CREATE TABLE IF NOT EXISTS fila (id INTEGER PRIMARY KEY, payload TEXT)")
db.commit()


def enfileirar(dado: dict):
    db.execute("INSERT INTO fila (payload) VALUES (?)", (json.dumps(dado),))
    db.commit()


def esvaziar_fila():
    """Envia os itens na ordem. Para no primeiro erro e tenta de novo depois."""
    for rid, payload in db.execute("SELECT id, payload FROM fila ORDER BY id").fetchall():
        try:
            r = requests.post(f"{MES_URL}/apontamentos",
                              json=json.loads(payload),
                              headers=HEADERS, timeout=5, verify=False)
            r.raise_for_status()
            db.execute("DELETE FROM fila WHERE id=?", (rid,))
            db.commit()
            logging.info("Enviado ao MES: %s", payload)
        except requests.RequestException as e:
            logging.warning("MES indisponível, mantendo na fila: %s", e)
            break


# ---------- Programa principal ----------
async def ciclo(cli: Client, estado: dict):
    no = lambda nome: cli.get_node(PREFIXO + nome)

    # ===== 1) CLP -> MES: houve evento novo? =====
    evento = await no("EventoID").read_value()
    if evento != estado["ultimo_evento"]:
        dado = {
            "evento_id":  evento,
            "timestamp":  str(await no("EventoTimestamp").read_value()),
            "ordem":      await no("OrdemAtivaID").read_value(),
            "qtd_boas":   await no("QtdBoas").read_value(),
            "qtd_refugo": await no("QtdRefugo").read_value(),
            "estado":     await no("Estado").read_value(),
            "cod_parada": await no("CodigoParada").read_value(),
        }
        enfileirar(dado)
        estado["ultimo_evento"] = evento
        logging.info("Evento %s guardado na fila", evento)

    esvaziar_fila()

    # ===== 2) MES -> CLP: tem ordem nova? =====
    nova    = await no("NovaOrdem").read_value()
    recebida = await no("OrdemRecebida").read_value()

    if not nova and not recebida:           # CLP livre
        try:
            r = requests.get(f"{MES_URL}/ordens/proxima",
                             headers=HEADERS, timeout=5, verify=False)
            if r.ok and r.json():
                o = r.json()
                await no("OrdemID").write_value(
                    ua.DataValue(ua.Variant(str(o["id"]), ua.VariantType.String)))
                await no("Produto").write_value(
                    ua.DataValue(ua.Variant(str(o["produto"]), ua.VariantType.String)))
                await no("QtdPlanejada").write_value(
                    ua.DataValue(ua.Variant(int(o["quantidade"]), ua.VariantType.Int32)))
                await no("NovaOrdem").write_value(
                    ua.DataValue(ua.Variant(True, ua.VariantType.Boolean)))
                logging.info("Ordem %s enviada ao CLP", o["id"])
        except requests.RequestException as e:
            logging.warning("Falha ao buscar ordem: %s", e)

    # ===== 3) Fecha o aperto de mão =====
    if nova and recebida:
        await no("NovaOrdem").write_value(
            ua.DataValue(ua.Variant(False, ua.VariantType.Boolean)))
        logging.info("Handshake concluído")


async def main():
    estado = {"ultimo_evento": None}
    while True:                      # se cair a conexão, reconecta sozinho
        try:
            async with Client(OPC_URL) as cli:
                logging.info("Conectado ao CLP")
                # na primeira conexão, considera o EventoID atual como já enviado
                if estado["ultimo_evento"] is None:
                    estado["ultimo_evento"] = await cli.get_node(
                        PREFIXO + "EventoID").read_value()
                while True:
                    await ciclo(cli, estado)
                    await asyncio.sleep(INTERVALO)
        except Exception as e:
            logging.error("Erro de conexão com o CLP: %s. Tentando em 5s...", e)
            await asyncio.sleep(5)


asyncio.run(main())
