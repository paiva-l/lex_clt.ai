"""Avaliação das respostas pelo público (2026-12-11): "Esta resposta ajudou?" no balão da página.

Fluxo:
  1. a API dá a cada resposta final um código de uso único (`Avaliacoes.emitir`) e guarda na memória, por até
     `VALIDADE` segundos, só os dados técnicos da resposta: versão, status, rótulos das fontes e o hash da pergunta
     (o mesmo do registro técnico, para o revisor achar a linha);
  2. a página manda `POST /api/avaliacao` com o código, o voto (`sim` ou `nao`) e, no "não", um motivo da lista
     fechada `MOTIVOS`. O código só vale uma vez: sem ele não há avaliação, e não dá para inventar votos;
  3. a avaliação vai para o registro (`logs/avaliacoes.jsonl`, LEXIA_REGISTRO_AVALIACOES) e para o e-mail de
     contato (`EnviadorEmail`, por SMTP, LEXIA_SMTP_*), numa thread, sem atrasar a resposta.

Sem texto da pergunta ou da resposta e sem IP, no registro e no e-mail, como no resto do serviço.
"""
from __future__ import annotations

import smtplib
import threading
import time
import uuid
from datetime import date
from email.message import EmailMessage

VALIDADE = 3600                 # o código da resposta vale 1 hora
MAX_PENDENTES = 50_000          # respostas esperando avaliação na memória
MOTIVOS = {'confusa': 'Ficou confusa', 'incompleta': 'Ficou incompleta', 'errada': 'Parece errada',
           'nao_respondeu': 'Não respondeu à pergunta'}
VOTOS = {'sim': 'Ajudou', 'nao': 'Não ajudou'}
DESTINO_PADRAO = 'digital.forensics.tracing@gmail.com'   # o contato da página de privacidade


class Avaliacoes:
    def __init__(self, validade=VALIDADE, relogio=time.monotonic):
        self.validade, self.relogio = validade, relogio
        self.pendentes: dict[str, tuple[float, dict]] = {}
        self.trava = threading.Lock()

    def emitir(self, dados: dict) -> str:
        codigo = uuid.uuid4().hex
        agora = self.relogio()
        with self.trava:
            if len(self.pendentes) >= MAX_PENDENTES:
                self.pendentes = {k: v for k, v in self.pendentes.items() if agora - v[0] < self.validade}
                while len(self.pendentes) >= MAX_PENDENTES:       # ainda cheio: sai o mais antigo
                    self.pendentes.pop(next(iter(self.pendentes)))
            self.pendentes[codigo] = (agora, dict(dados))
        return codigo

    def usar(self, codigo: str) -> dict | None:
        """Os dados da resposta, uma vez só; None se o código não existe, venceu ou já foi usado."""
        with self.trava:
            item = self.pendentes.pop(codigo, None)
        if item is None or self.relogio() - item[0] >= self.validade:
            return None
        return item[1]


def montar_email(reg: dict, remetente: str, destino: str) -> EmailMessage:
    voto = VOTOS.get(reg['voto'], reg['voto'])
    msg = EmailMessage()
    msg['Subject'] = f"[Lexo.AI] Avaliação: {voto}" + (f" ({MOTIVOS[reg['motivo']].lower()})" if reg.get('motivo') else '')
    msg['From'], msg['To'] = remetente, destino
    fontes = '\n'.join(f'  - {f}' for f in reg.get('fontes') or []) or '  (nenhuma)'
    msg.set_content(
        'Uma pessoa avaliou uma resposta da Lexo.AI.\n\n'
        f"Avaliação: {voto}\n"
        f"Motivo: {MOTIVOS.get(reg.get('motivo'), '(não informado)')}\n"
        f"Data: {reg['data']}\n"
        f"Versão: {reg.get('versao')}\n"
        f"Status da resposta: {reg.get('status')}\n"
        f"Fontes:\n{fontes}\n"
        f"Hash da pergunta (para achar a linha no registro técnico): {reg.get('pergunta_sha256')}\n\n"
        'O texto da pergunta e da resposta e o IP não são guardados nem enviados.\n')
    return msg


class EnviadorEmail:
    """SMTP com STARTTLS (padrão: Gmail, porta 587, com senha de app). No máximo `max_por_dia` e-mails por dia;
    acima disso, a avaliação só fica no registro. Falha de envio não derruba nada: vai para `aviso` sem a senha."""

    def __init__(self, host, porta, usuario, senha, destino=DESTINO_PADRAO, remetente=None, max_por_dia=200,
                 aviso=print, hoje=date.today, smtp=smtplib.SMTP, gmail=None):
        self.host, self.porta, self.usuario, self.senha = host, int(porta), usuario, senha
        self.destino, self.remetente = destino, remetente or usuario
        self.max_por_dia, self.aviso, self.hoje, self.smtp = max_por_dia, aviso, hoje, smtp
        self.gmail = gmail          # src.integracao.gmail_api.Gmail: manda pela API HTTPS em vez do SMTP
        self.dia, self.enviados = None, 0
        self.trava = threading.Lock()

    def _vaga(self) -> bool:
        with self.trava:
            if self.dia != self.hoje():
                self.dia, self.enviados = self.hoje(), 0
            if self.enviados >= self.max_por_dia:
                return False
            self.enviados += 1
            return True

    def _mandar(self, msg: EmailMessage, origem: str) -> bool:
        try:
            if self.gmail is not None:
                self.gmail.enviar(msg)
                return True
            with self.smtp(self.host, self.porta, timeout=20) as s:
                s.starttls()
                s.login(self.usuario, self.senha)
                s.send_message(msg)
            return True
        except Exception as ex:   # rede, senha, limite do provedor
            self.aviso(f'[{origem}] e-mail não enviado: {type(ex).__name__}')
            return False

    def enviar(self, reg: dict) -> bool:
        if not self._vaga():
            self.aviso(f'[avaliacao] limite de {self.max_por_dia} e-mails no dia: a avaliação ficou só no registro')
            return False
        return self._mandar(montar_email(reg, self.remetente, self.destino), 'avaliacao')

    def enviar_mensagem(self, assunto: str, corpo: str, responder_para: str | None = None) -> bool:
        """E-mail avulso para o contato (pedido do titular, por exemplo). Na hora, para quem chama saber se foi."""
        if not self._vaga():
            self.aviso(f'[mensagem] limite de {self.max_por_dia} e-mails no dia')
            return False
        msg = EmailMessage()
        msg['Subject'], msg['From'], msg['To'] = assunto, self.remetente, self.destino
        if responder_para:
            msg['Reply-To'] = responder_para
        msg.set_content(corpo)
        return self._mandar(msg, 'mensagem')

    def enviar_para(self, destino: str, assunto: str, corpo: str) -> bool:
        """E-mail para a própria pessoa (código de confirmação e redefinição de senha das contas)."""
        if not self._vaga():
            self.aviso(f'[conta] limite de {self.max_por_dia} e-mails no dia')
            return False
        msg = EmailMessage()
        msg['Subject'], msg['From'], msg['To'] = assunto, self.remetente, destino
        msg.set_content(corpo)
        return self._mandar(msg, 'conta')

    def enviar_depois(self, reg: dict) -> None:
        threading.Thread(target=self.enviar, args=(dict(reg),), daemon=True).start()
