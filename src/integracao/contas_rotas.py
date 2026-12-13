"""Rotas das contas da página (2026-12-12; regras em src/integracao/contas.py).

  POST /api/conta/cadastro   {"nome", "email", "senha", "aceite": true} → 202, a mesma resposta exista ou não o e-mail
  POST /api/conta/confirmar  {"email", "codigo"} → {"nome", "email"} e o cookie da sessão
  POST /api/conta/reenviar   {"email"} → 202 (código novo, se a conta existir e ainda não estiver confirmada)
  POST /api/conta/entrar     {"email", "senha", "desafio"?, "resposta"?} → {"nome", "email"} e o cookie;
                             401 com erro único; 403 com "confirmar": true quando falta o código (um novo é enviado);
                             200 com "segundo_fator": token quando a 2FA está ligada; 428 com um desafio a resolver
                             depois de algumas senhas erradas; 429 durante o bloqueio temporário
  POST /api/conta/entrar/2fa {"token", "codigo"} → {"nome", "email"} e o cookie
  POST /api/conta/sair       → 204, apaga a sessão e o cookie
  GET  /api/conta            → {"nome", "email", "dois_fatores", "dois_fatores_disponivel", "sessoes"}, ou 401
  POST /api/conta/sessoes/encerrar-outras → {"sessoes": 1}; as sessões dos outros dispositivos caem
  POST /api/conta/2fa/iniciar   {"senha"} → {"segredo", "uri", "qr"} (QR em SVG base64)
  POST /api/conta/2fa/ativar    {"codigo"} → {"recuperacao": [...]} (mostrados só desta vez)
  POST /api/conta/2fa/desativar {"senha", "codigo"} → 200
  POST /api/conta/nome       {"nome"} → {"nome", "email"}
  POST /api/conta/senha      {"atual", "nova"} → 200; os outros dispositivos saem
  POST /api/conta/email      {"senha", "email"} → 202; código no e-mail novo (resposta igual se ele já tiver conta)
  POST /api/conta/email/confirmar {"codigo"} → {"nome", "email"}; aviso no e-mail antigo
  POST /api/conta/preferencias {"avisar_entrada"?, "guardar_conversas"?} → 200; desligar a guarda apaga as conversas
  GET  /api/conta/conversas  → {"conversas": [{"id", "titulo", "trocas", "atualizada_em", "apaga_em"}]}
  GET  /api/conta/conversas/{id} → {"id", "titulo", "mensagens": [{"pergunta", "resposta", "fontes", "quando"}]}, ou 404
  DELETE /api/conta/conversas/{id} → 204, ou 404
  POST /api/conta/conversas/apagar → {"apagadas": n} (todas)
  GET  /api/conta/dados      → cópia dos dados da conta em JSON, para baixar (LGPD, art. 18, II e V)
  POST /api/conta/esqueci    {"email"} → 202, a mesma resposta exista ou não o e-mail
  POST /api/conta/redefinir  {"token", "senha"} → 200; todas as sessões da conta caem
  POST /api/conta/excluir    {"senha", "codigo"?} → 200; a conta, os códigos e as sessões saem do banco
  GET  /redefinir            página da nova senha (o token vem no fragmento #t=..., que não vai ao servidor nem a logs)

HTTPS: com `exigir_https`, as rotas das contas e a página de redefinição recusam pedido sem TLS (403), menos no
próprio computador (127.0.0.1/localhost, para desenvolver), e toda resposta em HTTPS leva Strict-Transport-Security.
Cookie da sessão: HttpOnly (o JavaScript da página não lê), SameSite=Lax, Secure em HTTPS (sempre, com
`exigir_https`). Pedido de outro site (cabeçalho Origin de outro endereço) é recusado. Respostas das contas: no-store.

Contra força bruta e "credential stuffing" (proteção progressiva, sem serviço de terceiros):
  1. limites por hora por IP e por e-mail em todas as rotas;
  2. depois de `DESAFIO_APOS` senhas erradas para o mesmo e-mail (ou `DESAFIO_APOS_IP` do mesmo IP) na última hora,
     a entrada exige um desafio de prova de trabalho: o navegador acha um número cujo SHA-256, junto com o desafio,
     começa com `bits` zeros (16 a 18 bits: menos de um segundo para quem digita, caro para quem testa milhares de
     senhas). O desafio é assinado (HMAC), vale `DESAFIO_SEGUNDOS` e serve uma vez só;
  3. com `BLOQUEIO_APOS` senhas erradas para o mesmo e-mail, a entrada nesse e-mail fica bloqueada por
     `BLOQUEIO_MINUTOS` (exista ou não a conta, para não revelar quais e-mails têm conta).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .api import LimitePorHora, _ip
from .contas import COOKIE, SESSAO_DIAS, ErroConta, PrecisaConfirmar, PrecisaSegundoFator, normalizar_email

PAGINA_REDEFINIR = Path(__file__).with_name('web') / 'redefinir.html'
ENVIADO = ('Se o e-mail puder ser usado, enviamos para ele um código de confirmação. Ele vale por 15 minutos. '
           'Confira também a caixa de spam.')
DESAFIO_APOS, DESAFIO_APOS_IP, BLOQUEIO_APOS = 3, 10, 10
BLOQUEIO_MINUTOS, DESAFIO_SEGUNDOS = 15, 120
DESAFIO_BITS_MIN, DESAFIO_BITS_MAX = 16, 18
LOCAIS = frozenset({'127.0.0.1', 'localhost', '::1', '[::1]'})
HSTS = 'max-age=31536000'


class PedidoCadastro(BaseModel):
    nome: str
    email: str
    senha: str
    aceite: bool = False


class PedidoConfirmar(BaseModel):
    email: str
    codigo: str


class PedidoEmail(BaseModel):
    email: str


class PedidoEntrar(BaseModel):
    email: str
    senha: str
    desafio: str = ''
    resposta: str = ''


class PedidoSegundoFator(BaseModel):
    token: str
    codigo: str


class PedidoSenha(BaseModel):
    senha: str


class PedidoCodigo(BaseModel):
    codigo: str


class PedidoSenhaCodigo(BaseModel):
    senha: str
    codigo: str = ''


class PedidoNome(BaseModel):
    nome: str


class PedidoTrocarSenha(BaseModel):
    atual: str
    nova: str


class PedidoTrocarEmail(BaseModel):
    senha: str
    email: str


class PedidoPreferencias(BaseModel):
    avisar_entrada: bool | None = None
    guardar_conversas: bool | None = None


class PedidoRedefinir(BaseModel):
    token: str
    senha: str


def zeros_iniciais(digest: bytes) -> int:
    n = 0
    for byte in digest:
        if byte == 0:
            n += 8
            continue
        return n + 8 - byte.bit_length()
    return n


def resolver_desafio(token: str, bits: int) -> str:
    """O que o navegador faz (aqui para os testes)."""
    n = 0
    while zeros_iniciais(hashlib.sha256(f'{token}:{n}'.encode()).digest()) < bits:
        n += 1
    return str(n)


class ProtecaoEntrada:
    """Senhas erradas por e-mail e por IP na última hora, desafio de prova de trabalho e bloqueio temporário."""

    def __init__(self, relogio=time.monotonic, chave: bytes | None = None):
        self.relogio = relogio
        self.chave = chave or secrets.token_bytes(32)
        self.erros: dict[str, list[float]] = {}
        self.bloqueado_ate: dict[str, float] = {}
        self.usados: dict[str, float] = {}
        self.trava = threading.Lock()

    def _recentes(self, chave, agora):
        lista = [t for t in self.erros.get(chave, []) if agora - t < 3600]
        if lista:
            self.erros[chave] = lista
        else:
            self.erros.pop(chave, None)
        return len(lista)

    def bloqueado(self, email) -> bool:
        with self.trava:
            ate = self.bloqueado_ate.get('e:' + email)
            if ate is not None and ate <= self.relogio():
                self.bloqueado_ate.pop('e:' + email, None)
                ate = None
            return ate is not None

    def bits_exigidos(self, email, ip) -> int:
        """0 se não precisa de desafio."""
        with self.trava:
            agora = self.relogio()
            n_email, n_ip = self._recentes('e:' + email, agora), self._recentes('i:' + ip, agora)
        if n_email < DESAFIO_APOS and n_ip < DESAFIO_APOS_IP:
            return 0
        extra = max(n_email - DESAFIO_APOS, n_ip - DESAFIO_APOS_IP, 0) // 3
        return min(DESAFIO_BITS_MIN + extra, DESAFIO_BITS_MAX)

    def errou(self, email, ip):
        with self.trava:
            agora = self.relogio()
            for chave in ('e:' + email, 'i:' + ip):
                self.erros.setdefault(chave, []).append(agora)
            if self._recentes('e:' + email, agora) >= BLOQUEIO_APOS:
                self.bloqueado_ate['e:' + email] = agora + BLOQUEIO_MINUTOS * 60
                self.erros.pop('e:' + email, None)
            if len(self.erros) > 100_000:                        # memória limitada sob ataque espalhado
                for chave in list(self.erros)[:50_000]:
                    self.erros.pop(chave, None)

    def acertou(self, email):
        with self.trava:
            self.erros.pop('e:' + email, None)

    def _assinar(self, texto):
        return hmac.new(self.chave, texto.encode(), hashlib.sha256).hexdigest()[:32]

    def novo_desafio(self, email, bits) -> dict:
        corpo = f'{int(self.relogio() + DESAFIO_SEGUNDOS)}.{bits}.{secrets.token_hex(8)}.' \
                f'{hashlib.sha256(email.encode()).hexdigest()[:16]}'
        return dict(token=f'{corpo}.{self._assinar(corpo)}', bits=bits)

    def conferir(self, email, token, resposta, bits) -> bool:
        partes = (token or '').split('.')
        if len(partes) != 5 or len(resposta or '') > 20:
            return False
        expira, bits_token, _, dono, assinatura = partes
        corpo = '.'.join(partes[:4])
        if not hmac.compare_digest(assinatura, self._assinar(corpo)):
            return False
        try:
            expira, bits_token = int(expira), int(bits_token)
        except ValueError:
            return False
        agora = self.relogio()
        if expira <= agora or bits_token < bits or dono != hashlib.sha256(email.encode()).hexdigest()[:16]:
            return False
        if zeros_iniciais(hashlib.sha256(f'{token}:{resposta}'.encode()).digest()) < bits_token:
            return False
        with self.trava:
            self.usados = {k: v for k, v in self.usados.items() if v > agora}
            if token in self.usados:
                return False
            self.usados[token] = expira
        return True


def instalar(app, contas, abuso, confiar_proxy=False, limites=None, exigir_https=False, protecao=None):
    """Põe as rotas das contas no `app`. `limites`: por hora, por IP (e por e-mail na entrada e nos envios)."""
    lim = dict(cadastro=10, confirmar=30, entrar_ip=30, entrar_email=20, envio_ip=10, envio_email=5, redefinir=20,
               conta=60, **(limites or {}))
    por_ip = {k: LimitePorHora(lim[k]) for k in ('cadastro', 'confirmar', 'entrar_ip', 'envio_ip', 'redefinir', 'conta')}
    por_email = {k: LimitePorHora(lim[k]) for k in ('entrar_email', 'envio_email')}
    protecao = protecao or ProtecaoEntrada()
    app.state.protecao_contas = protecao

    def https(request):
        if confiar_proxy and request.headers.get('x-forwarded-proto'):
            return request.headers['x-forwarded-proto'].split(',')[0].strip() == 'https'
        return request.url.scheme == 'https'

    @app.middleware('http')
    async def seguranca(request: Request, chamar):
        caminho = request.url.path
        das_contas = caminho.startswith('/api/conta') or caminho == '/redefinir'
        seguro = https(request)
        if exigir_https and das_contas and not seguro and (request.url.hostname or '') not in LOCAIS:
            return JSONResponse({'detail': 'Use o endereço com https://.'}, status_code=403)
        resposta = await chamar(request)
        if exigir_https and seguro:
            resposta.headers.setdefault('Strict-Transport-Security', HSTS)
        if caminho.startswith('/api/conta'):
            resposta.headers['Cache-Control'] = 'no-store'
        return resposta

    def conferir(request, limite, email=None, limite_email=None):
        ip = _ip(request, confiar_proxy)
        origem = request.headers.get('origin')
        if origem and urlsplit(origem).netloc != request.url.netloc:
            abuso.anotar('conta_outra_origem', ip, request.url.path)
            raise HTTPException(403, 'Pedido de outro site recusado.')
        if not por_ip[limite].permitir(ip) or (email is not None and not por_email[limite_email].permitir(email)):
            abuso.anotar('conta_limite', ip, request.url.path)
            raise HTTPException(429, 'Muitas tentativas. Espere um pouco e tente de novo.')
        return ip

    def abrir_sessao(request, response, conta):
        response.set_cookie(COOKIE, contas.nova_sessao(conta['id']), max_age=SESSAO_DIAS * 86400, httponly=True,
                            samesite='lax', secure=exigir_https or https(request), path='/')
        return dict(nome=conta['nome'], email=conta['email'])

    def da_sessao(request):
        try:
            conta = contas.conta_da_sessao(request.cookies.get(COOKIE))
        except Exception:
            raise HTTPException(503, 'Não foi possível conferir a sua sessão agora. Tente de novo.') from None
        if conta is None:
            raise HTTPException(401, 'Você não entrou.')
        return conta

    def erro(ex: ErroConta, codigo=400):
        raise HTTPException(codigo, str(ex)) from None

    @app.post('/api/conta/cadastro', status_code=202)
    def cadastro(dados: PedidoCadastro, request: Request):
        conferir(request, 'cadastro')
        if not dados.aceite:
            raise HTTPException(400, 'Para criar a conta, leia e aceite os Termos de Uso e a Política de Privacidade.')
        try:
            contas.cadastrar(dados.nome, dados.email, dados.senha)
        except ErroConta as ex:
            erro(ex)
        return dict(mensagem=ENVIADO)

    @app.post('/api/conta/confirmar')
    def confirmar(dados: PedidoConfirmar, request: Request, response: Response):
        conferir(request, 'confirmar')
        try:
            conta = contas.confirmar(dados.email, dados.codigo)
        except ErroConta as ex:
            erro(ex)
        return abrir_sessao(request, response, conta)

    @app.post('/api/conta/reenviar', status_code=202)
    def reenviar(dados: PedidoEmail, request: Request):
        conferir(request, 'envio_ip', normalizar_email(dados.email), 'envio_email')
        contas.reenviar(dados.email)
        return dict(mensagem=ENVIADO)

    @app.post('/api/conta/entrar')
    def entrar(dados: PedidoEntrar, request: Request, response: Response):
        email = normalizar_email(dados.email)
        ip = conferir(request, 'entrar_ip', email, 'entrar_email')
        if protecao.bloqueado(email):
            abuso.anotar('conta_limite', ip, request.url.path)
            raise HTTPException(429, f'Muitas senhas erradas para este e-mail. Por segurança, a entrada fica '
                                     f'bloqueada por {BLOQUEIO_MINUTOS} minutos. Se esqueceu a senha, use '
                                     '"Esqueci a senha".')
        bits = protecao.bits_exigidos(email, ip)
        if bits and not protecao.conferir(email, dados.desafio, dados.resposta, bits):
            raise HTTPException(428, dict(mensagem='Confirmando que é uma pessoa…',
                                          desafio=protecao.novo_desafio(email, bits)))
        try:
            conta = contas.entrar(email, dados.senha)
        except PrecisaConfirmar as ex:
            protecao.acertou(email)
            raise HTTPException(403, dict(mensagem=str(ex), confirmar=True)) from None
        except PrecisaSegundoFator as ex:
            protecao.acertou(email)
            return dict(segundo_fator=ex.token, mensagem=str(ex))
        except ErroConta as ex:
            protecao.errou(email, ip)
            abuso.anotar('conta_senha_errada', ip, request.url.path)
            erro(ex, 401)
        protecao.acertou(email)
        contas.avisar_entrada(conta)
        return abrir_sessao(request, response, conta)

    @app.post('/api/conta/entrar/2fa')
    def entrar_2fa(dados: PedidoSegundoFator, request: Request, response: Response):
        ip = conferir(request, 'confirmar')
        try:
            conta = contas.entrar_segundo_fator(dados.token, dados.codigo)
        except ErroConta as ex:
            abuso.anotar('conta_senha_errada', ip, request.url.path)
            erro(ex, 401)
        contas.avisar_entrada(conta)
        return abrir_sessao(request, response, conta)

    @app.post('/api/conta/sair', status_code=204)
    def sair(request: Request, response: Response):
        conferir(request, 'conta')
        contas.sair(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path='/')

    @app.get('/api/conta')
    def eu(request: Request):
        conta = da_sessao(request)
        return dict(nome=conta['nome'], email=conta['email'], dois_fatores=bool(conta['totp_segredo']),
                    dois_fatores_disponivel=contas.dois_fatores_disponivel, sessoes=contas.sessoes_abertas(conta),
                    avisar_entrada=bool(conta.get('avisar_entrada', True)), email_pendente=conta.get('email_pendente'),
                    guardar_conversas=contas.guarda_conversas(conta), conversas_disponivel=contas.conversas_disponivel,
                    versao_documentos=conta['versao_documentos'])

    @app.post('/api/conta/nome')
    def nome(dados: PedidoNome, request: Request):
        conferir(request, 'conta')
        try:
            conta = contas.atualizar_nome(da_sessao(request), dados.nome)
        except ErroConta as ex:
            erro(ex)
        return dict(nome=conta['nome'], email=conta['email'])

    @app.post('/api/conta/senha')
    def senha(dados: PedidoTrocarSenha, request: Request):
        conferir(request, 'confirmar')
        try:
            contas.trocar_senha(da_sessao(request), dados.atual, dados.nova, request.cookies.get(COOKIE))
        except ErroConta as ex:
            erro(ex)
        return dict(mensagem='Senha trocada. Os outros dispositivos foram desconectados.')

    @app.post('/api/conta/email', status_code=202)
    def email(dados: PedidoTrocarEmail, request: Request):
        conferir(request, 'envio_ip', normalizar_email(dados.email), 'envio_email')
        try:
            contas.pedir_troca_email(da_sessao(request), dados.senha, dados.email)
        except ErroConta as ex:
            erro(ex)
        return dict(mensagem='Se o e-mail puder ser usado, enviamos para ele um código. Ele vale por 15 minutos.')

    @app.post('/api/conta/email/confirmar')
    def email_confirmar(dados: PedidoCodigo, request: Request):
        conferir(request, 'confirmar')
        try:
            conta = contas.confirmar_troca_email(da_sessao(request), dados.codigo)
        except ErroConta as ex:
            erro(ex)
        return dict(nome=conta['nome'], email=conta['email'])

    @app.post('/api/conta/preferencias')
    def preferencias(dados: PedidoPreferencias, request: Request):
        conferir(request, 'conta')
        try:
            conta = contas.preferencias(da_sessao(request), dados.avisar_entrada, dados.guardar_conversas)
        except ErroConta as ex:
            erro(ex)
        return dict(avisar_entrada=bool(conta['avisar_entrada']), guardar_conversas=contas.guarda_conversas(conta),
                    mensagem='Preferência salva.')

    @app.get('/api/conta/conversas')
    def conversas(request: Request):
        conferir(request, 'conta')
        return dict(conversas=contas.listar_conversas(da_sessao(request)))

    @app.get('/api/conta/conversas/{id_conversa}')
    def conversa(id_conversa: str, request: Request):
        conferir(request, 'conta')
        achada = contas.abrir_conversa(da_sessao(request), id_conversa)
        if achada is None:
            raise HTTPException(404, 'Conversa não encontrada (talvez já tenha passado o prazo de guarda).')
        return achada

    @app.delete('/api/conta/conversas/{id_conversa}', status_code=204)
    def apagar_conversa(id_conversa: str, request: Request):
        conferir(request, 'conta')
        if not contas.apagar_conversa(da_sessao(request), id_conversa):
            raise HTTPException(404, 'Conversa não encontrada.')

    @app.post('/api/conta/conversas/apagar')
    def apagar_conversas(request: Request):
        conferir(request, 'conta')
        return dict(apagadas=contas.apagar_conversas(da_sessao(request)), mensagem='Conversas apagadas.')

    @app.get('/api/conta/dados')
    def dados_da_conta(request: Request):
        conta = da_sessao(request)
        return JSONResponse(contas.exportar(conta),
                            headers={'Content-Disposition': 'attachment; filename="lexo-ai-meus-dados.json"'})

    @app.post('/api/conta/sessoes/encerrar-outras')
    def encerrar_outras(request: Request):
        conferir(request, 'conta')
        conta = da_sessao(request)
        contas.sair_dos_outros(conta, request.cookies.get(COOKIE))
        return dict(sessoes=contas.sessoes_abertas(conta), mensagem='Pronto: as sessões dos outros dispositivos foram '
                                                                    'encerradas.')

    @app.post('/api/conta/2fa/iniciar')
    def iniciar_2fa(dados: PedidoSenha, request: Request):
        conferir(request, 'confirmar')
        conta = da_sessao(request)
        try:
            return contas.iniciar_2fa(conta, dados.senha)
        except ErroConta as ex:
            erro(ex)

    @app.post('/api/conta/2fa/ativar')
    def ativar_2fa(dados: PedidoCodigo, request: Request):
        conferir(request, 'confirmar')
        conta = da_sessao(request)
        try:
            codigos = contas.ativar_2fa(conta, dados.codigo, request.cookies.get(COOKIE))
        except ErroConta as ex:
            erro(ex)
        return dict(recuperacao=codigos, mensagem='Verificação em duas etapas ligada. Guarde os códigos de '
                                                  'recuperação: cada um vale uma vez, se você perder o celular.')

    @app.post('/api/conta/2fa/desativar')
    def desativar_2fa(dados: PedidoSenhaCodigo, request: Request):
        conferir(request, 'confirmar')
        conta = da_sessao(request)
        try:
            contas.desativar_2fa(conta, dados.senha, dados.codigo)
        except ErroConta as ex:
            erro(ex)
        return dict(mensagem='Verificação em duas etapas desligada.')

    @app.post('/api/conta/esqueci', status_code=202)
    def esqueci(dados: PedidoEmail, request: Request):
        conferir(request, 'envio_ip', normalizar_email(dados.email), 'envio_email')
        contas.esqueci(dados.email)
        return dict(mensagem='Se houver uma conta com esse e-mail, enviamos para ele um link para criar uma senha '
                             'nova. O link vale por 30 minutos.')

    @app.post('/api/conta/redefinir')
    def redefinir(dados: PedidoRedefinir, request: Request, response: Response):
        conferir(request, 'redefinir')
        try:
            conta = contas.redefinir(dados.token, dados.senha)
        except ErroConta as ex:
            erro(ex)
        protecao.acertou(conta['email'])
        response.delete_cookie(COOKIE, path='/')
        return dict(mensagem='Senha nova criada. Entre com ela.')

    @app.post('/api/conta/excluir')
    def excluir(dados: PedidoSenhaCodigo, request: Request, response: Response):
        conferir(request, 'confirmar')
        conta = da_sessao(request)
        try:
            contas.excluir(conta, dados.senha, dados.codigo)
        except ErroConta as ex:
            erro(ex, 401)
        response.delete_cookie(COOKIE, path='/')
        return dict(mensagem='Conta excluída. Os seus dados de cadastro foram apagados.')

    @app.get('/redefinir')
    def pagina_redefinir():
        return FileResponse(PAGINA_REDEFINIR, media_type='text/html; charset=utf-8',
                            headers={'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'})
