"""Cifra do documento e do resultado da leitura enquanto estão no Redis (docs/lgpd.md, "Segurança").

O arquivo enviado e o resultado (que pode ter nome, CPF, salário) passam pelo Redis entre a API e o worker. Com
LEXIA_CHAVE_FILA definida nos dois, eles ficam lá só cifrados com AES-256-GCM: quem ler o Redis (um despejo da
memória, um comando MONITOR, outro programa na mesma máquina) vê bytes sem sentido. A chave nunca vai para o Redis.

O id da tarefa entra como dado associado: um texto cifrado copiado para outra tarefa não abre, então não dá para
trocar o resultado de uma pessoa pelo de outra.

  python -c "import secrets, base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
"""
from __future__ import annotations

import base64
import binascii
import json
import os

PREFIXO = b'LXC1'          # marca do formato; muda se o formato mudar
VARIAVEL = 'LEXIA_CHAVE_FILA'


class CifraInvalida(Exception):
    """Texto cifrado adulterado, de outra tarefa ou de outra chave."""


class Cifra:
    def __init__(self, chave: bytes):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        if len(chave) != 32:
            raise ValueError(f'{VARIAVEL} precisa ter 32 bytes (AES-256), em base64')
        self._aes = AESGCM(chave)

    @classmethod
    def do_ambiente(cls, ambiente=None) -> 'Cifra | None':
        valor = (ambiente if ambiente is not None else os.environ).get(VARIAVEL, '').strip()
        if not valor:
            return None
        try:
            chave = base64.urlsafe_b64decode(valor + '=' * (-len(valor) % 4))
        except (binascii.Error, ValueError):
            raise ValueError(f'{VARIAVEL} não é base64 válido') from None
        return cls(chave)

    def cifrar(self, dados: bytes, tarefa: str) -> bytes:
        nonce = os.urandom(12)
        return PREFIXO + nonce + self._aes.encrypt(nonce, dados, tarefa.encode())

    def decifrar(self, blob: bytes, tarefa: str) -> bytes:
        from cryptography.exceptions import InvalidTag
        if not cifrado(blob):
            raise CifraInvalida('não está cifrado')
        try:
            return self._aes.decrypt(blob[4:16], blob[16:], tarefa.encode())
        except InvalidTag:
            raise CifraInvalida('não abre com esta chave e esta tarefa') from None

    def cifrar_resultado(self, resultado: dict, tarefa: str) -> dict:
        return dict(cifrado=self.cifrar(json.dumps(resultado, ensure_ascii=False).encode(), tarefa))

    def decifrar_resultado(self, valor: dict, tarefa: str) -> dict:
        return json.loads(self.decifrar(valor['cifrado'], tarefa))


def cifrado(blob) -> bool:
    return isinstance(blob, (bytes, bytearray)) and bytes(blob[:4]) == PREFIXO
