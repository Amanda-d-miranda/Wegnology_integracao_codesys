"""
wegnology.py
Publica o estado do PLC500 no Wegnology via MQTT (TLS).
Usado pelo gateway.py: o gateway lê o OPC UA e chama publicar_estado(dados).

O paho-mqtt roda em uma thread própria (loop_start), então publicar_estado()
não bloqueia o loop asyncio do gateway. A reconexão é automática.
"""
import json
import logging

import paho.mqtt.client as mqtt

import config

log = logging.getLogger("wegnology")


class WegnologyPublisher:
    def __init__(self):
        self.device_id = config.WEG_DEVICE_ID
        self.topico = config.WEG_TOPICO_ESTADO.format(device_id=self.device_id)
        self.conectado = False

        # paho-mqtt 2.x exige CallbackAPIVersion; a 1.x não tem.
        try:
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.device_id)
        except AttributeError:
            self.client = mqtt.Client(client_id=self.device_id)

        self.client.username_pw_set(config.WEG_ACCESS_KEY, config.WEG_ACCESS_SECRET)
        self.client.tls_set()                       # usa os certificados do sistema
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    def _on_connect(self, client, userdata, flags, rc, *args):
        self.conectado = (rc == 0)
        if self.conectado:
            log.info("Conectado ao Wegnology (%s)", config.WEG_BROKER)
        else:
            log.error("Wegnology recusou a conexão (rc=%s). Confira key/secret e o device_id.", rc)

    def _on_disconnect(self, client, userdata, *args):
        self.conectado = False
        log.warning("Desconectado do Wegnology; reconectando sozinho...")

    def iniciar(self):
        self.client.connect_async(config.WEG_BROKER, config.WEG_PORTA, keepalive=60)
        self.client.loop_start()

    def parar(self):
        self.client.loop_stop()
        self.client.disconnect()

    def publicar_estado(self, dados):
        """dados: dict com os atributos (nomes iguais aos atributos do dispositivo no Wegnology)."""
        payload = json.dumps({"data": dados})
        info = self.client.publish(self.topico, payload, qos=1)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            log.warning("Falha ao publicar no Wegnology (rc=%s)", info.rc)
