"""Contas de usuário da página (2026-12-12): cadastro, confirmação por código, entrada, sessão, redefinição de senha
e verificação em duas etapas (2FA).

O cadastro pede só nome, e-mail e senha. A conta só vale depois que a pessoa digita o código de 6 dígitos que vai
para o e-mail (confirma que o e-mail é dela e que foi digitado certo).

Senha (NIST SP 800-63B): no mínimo `SENHA_MIN` caracteres e no máximo `SENHA_MAX`, qualquer caractere (espaço e
acento valem), sem regra de "uma maiúscula, um número, um símbolo". Recusa só o que é fácil de adivinhar: senha
comum ou palavra comum com números no fim, sequência (123456…, abcdef…, qwerty…), poucos caracteres diferentes e
senha que contém o nome ou o e-mail. Guardada só como hash **Argon2id** (parâmetros da OWASP: 19 MiB, 2 passadas),
nunca em claro. Hash antigo (scrypt, da primeira versão) ainda confere e é refeito em Argon2id na próxima entrada.

Códigos e links: o banco guarda só o SHA-256. Código de confirmação: 6 dígitos, vale `CODIGO_MINUTOS`, no máximo
`CODIGO_TENTATIVAS` tentativas, e um novo só depois de `REENVIO_SEGUNDOS`. Link de redefinição: 32 bytes aleatórios,
vale `LINK_MINUTOS`, uso único; ao redefinir, todas as sessões da conta caem.

Sem enumeração de contas: cadastro, reenvio do código e "esqueci a senha" respondem igual exista ou não o e-mail, e
o e-mail sai em segundo plano (o tempo da resposta não denuncia). Na entrada, o erro é um só ("e-mail ou senha
incorretos") e a senha é conferida contra um hash falso quando o e-mail não existe.

Sessão: token aleatório no cookie HttpOnly (o banco guarda o SHA-256). Vence em `SESSAO_DIAS`, ou antes, depois de
`SESSAO_PARADA_DIAS` sem uso. A pessoa vê quantas sessões tem abertas e pode encerrar as dos outros dispositivos.

Verificação em duas etapas (opcional, por aplicativo autenticador; TOTP, RFC 6238): o segredo vai cifrado para o
banco (AES-256-GCM, chave em LEXIA_CHAVE_CONTAS, com o id da conta como dado associado). Um código já usado não vale
de novo. Ao ativar, a pessoa recebe `RECUPERACAO_QTD` códigos de recuperação de uso único (o banco guarda o
SHA-256). Com a 2FA ligada, a entrada pede a senha e depois o código; o passo intermediário vale
`SEGUNDO_FATOR_MINUTOS` e aceita `CODIGO_TENTATIVAS` tentativas.

Controle da pessoa: trocar o nome, o e-mail (com código no e-mail novo e aviso no antigo) e a senha (pede a atual;
os outros dispositivos saem); ligar ou desligar o aviso de nova entrada por e-mail; baixar uma cópia dos dados da
conta; excluir a conta.

Conversas guardadas (opcional, desligado por padrão; 2026-12-12): com `guardar_conversas` ligado, cada pergunta
feita com a sessão aberta e a resposta vão para a conta, com os dados pessoais mascarados (CPF, e-mail, telefone,
endereço...) e cifradas (AES-256-GCM, mesma chave da 2FA, com o id da conta e o da conversa como dado associado).
Cada conversa some `CONVERSAS_DIAS` dias depois da última mensagem; no máximo `CONVERSAS_MAX` conversas por conta
(a mais antiga sai) e `TROCAS_MAX` perguntas por conversa (depois disso começa outra). Desligar a opção apaga todas.
Sem a chave, a opção fica indisponível (as conversas nunca vão para o banco em claro).

Prazos de guarda: conta não confirmada some em `PENDENTE_DIAS`; códigos, links e sessões vencidos saem na poda;
a pessoa pode excluir a conta a qualquer momento (com a senha, e o código da 2FA se ela estiver ligada).

Dois armazenamentos com a mesma interface: `ContasPostgres` (tabelas `lexia_contas*`, criadas ou atualizadas se
preciso) e `ContasMemoria` (testes e uso local sem banco).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import re
import secrets
import struct
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

SENHA_MIN, SENHA_MAX = 12, 128
NOME_MAX = 80
CODIGO_MINUTOS, CODIGO_TENTATIVAS, REENVIO_SEGUNDOS = 15, 5, 60
LINK_MINUTOS = 30
SESSAO_DIAS, SESSAO_PARADA_DIAS = 30, 7
PENDENTE_DIAS = 7
SEGUNDO_FATOR_MINUTOS = 5
RECUPERACAO_QTD = 10
CONVERSAS_DIAS, CONVERSAS_MAX, TROCAS_MAX = 30, 50, 30
COOKIE = 'lexo_sessao'
ID_CONVERSA = re.compile(r'^cv_[A-Za-z0-9_-]{16}$')
EMISSOR = 'Lexo.AI'
EMAIL = re.compile(r'^[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[A-Za-z]{2,}$')

# Senhas e palavras que aparecem no topo das listas de senhas vazadas (inclusive as brasileiras). Palavra daqui com
# números ou símbolos no fim ("flamengo2024!") também é recusada.
COMUNS = frozenset('''
senha password passw0rd qwerty qwertyuiop asdfgh asdfghjkl zxcvbnm abc abcd abcdef iloveyou admin administrador
welcome bemvindo brasil brazil flamengo corinthians palmeiras saopaulo santos gremio vasco cruzeiro botafogo
internacional jesus deus amor amorzinho familia felicidade gabriel gabriela lucas mateus matheus pedro maria joao
jose ana juliana fernanda camila amanda bruna leticia rafael rafaela daniel daniela carlos marcos paulo
monkey dragon master shadow sunshine princess football baseball superman batman starwars pokemon minecraft
letmein trustno1 whatever freedom secret segredo mudar mudar123 trocar teste test changeme default usuario
lexo lexoai lexia trabalho trabalhista advogado direito justica
'''.split())
SEQUENCIAS = ('0123456789', 'abcdefghijklmnopqrstuvwxyz', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm', '1qaz2wsx3edc')


class ErroConta(Exception):
    """Erro que pode ir para a pessoa como está (não revela se um e-mail tem conta)."""


class PrecisaConfirmar(ErroConta):
    """Senha certa, mas a conta ainda não foi confirmada: um código novo foi enviado."""


class PrecisaSegundoFator(ErroConta):
    """Senha certa e 2FA ligada: falta o código do aplicativo. `token` identifica este passo intermediário."""

    def __init__(self, token):
        super().__init__('Digite o código do seu aplicativo autenticador.')
        self.token = token


def _agora():
    return datetime.now(timezone.utc)


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def normalizar_email(email: str) -> str:
    return unicodedata.normalize('NFKC', (email or '').strip()).lower()


def _normalizar_senha(senha: str) -> str:
    return unicodedata.normalize('NFKC', senha or '')


_PARES_SEGUIDOS = frozenset(a + b for seq in SEQUENCIAS + ('90',) for a, b in zip(seq, seq[1:])) | \
    frozenset(b + a for seq in SEQUENCIAS + ('90',) for a, b in zip(seq, seq[1:]))


def _quase_toda_sequencia(s: str) -> bool:
    """123456789012, abcdefghijkl, qwertyuiop12, 987654321098: 70% ou mais dos pares vizinhos seguem uma sequência."""
    if len(s) < 2:
        return False
    seguidos = sum(1 for a, b in zip(s, s[1:]) if a + b in _PARES_SEGUIDOS)
    return seguidos >= 0.7 * (len(s) - 1)


def problemas_senha(senha: str, email: str = '', nome: str = '') -> list[str]:
    """Motivos para recusar a senha, em frases para a pessoa. Lista vazia: a senha serve."""
    s = _normalizar_senha(senha)
    if len(s) < SENHA_MIN:
        return [f'Use pelo menos {SENHA_MIN} caracteres. Uma frase com palavras que só você associa funciona bem.']
    if len(s) > SENHA_MAX:
        return [f'Use no máximo {SENHA_MAX} caracteres.']
    baixa = s.lower()
    so_letras = re.sub(r'[^a-zà-ÿ]', '', baixa)
    resto = re.sub(r'[a-zà-ÿ]', '', baixa)
    motivos = []
    if baixa in COMUNS or (so_letras in COMUNS and not re.search(r'[a-zà-ÿ]', resto) and len(resto) <= 8):
        motivos.append('Essa senha está entre as mais usadas. Escolha outra, menos previsível.')
    compacta = re.sub(r'\s+', '', baixa)
    if _quase_toda_sequencia(compacta):
        motivos.append('Evite sequências do teclado ou do alfabeto.')
    if len(set(compacta)) < 5:
        motivos.append('Use mais caracteres diferentes (a senha repete muito os mesmos).')
    partes = [p for p in re.split(r'[^a-zà-ÿ0-9]+', normalizar_email(email).split('@')[0]) if len(p) >= 4]
    partes += [p for p in re.split(r'\s+', unicodedata.normalize('NFKC', nome or '').lower()) if len(p) >= 4]
    if any(p in baixa for p in partes):
        motivos.append('A senha não pode conter o seu nome nem o seu e-mail.')
    return motivos


# ------------------------------------------------------------------------------------------------------ senha
def novo_hasher(rapido: bool = False):
    """Argon2id com os parâmetros mínimos da OWASP (19 MiB, 2 passadas, 1 linha). `rapido`: só para os testes."""
    from argon2 import PasswordHasher, Type
    if rapido:
        return PasswordHasher(time_cost=1, memory_cost=8, parallelism=1, type=Type.ID)
    return PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)


def _conferir_scrypt(senha: str, guardado: str) -> bool:
    """Hash da primeira versão (scrypt$n$r$p$sal$hash): só para conferir e trocar por Argon2id."""
    try:
        _, n, r, p, sal, esperado = guardado.split('$')
        feito = hashlib.scrypt(_normalizar_senha(senha).encode(), salt=base64.b64decode(sal), n=int(n), r=int(r),
                               p=int(p), maxmem=64 * 1024 * 1024, dklen=32)
        return hmac.compare_digest(feito, base64.b64decode(esperado))
    except (ValueError, TypeError):
        return False


def hash_senha(senha: str, hasher=None) -> str:
    return (hasher or novo_hasher()).hash(_normalizar_senha(senha))


def conferir_senha(senha: str, guardado: str, hasher=None) -> bool:
    if (guardado or '').startswith('scrypt$'):
        return _conferir_scrypt(senha, guardado)
    from argon2.exceptions import InvalidHashError, VerificationError
    try:
        return (hasher or novo_hasher()).verify(guardado, _normalizar_senha(senha))
    except (VerificationError, InvalidHashError, ValueError, TypeError):
        return False


def precisa_refazer(guardado: str, hasher=None) -> bool:
    if (guardado or '').startswith('scrypt$'):
        return True
    try:
        return (hasher or novo_hasher()).check_needs_rehash(guardado)
    except Exception:
        return True


# ------------------------------------------------------------------------------------------------- TOTP (2FA)
def totp(segredo: bytes, passo: int, digitos: int = 6) -> str:
    """RFC 6238 com HMAC-SHA1 e passos de 30 s (o que os aplicativos autenticadores usam)."""
    feito = hmac.new(segredo, struct.pack('>Q', passo), hashlib.sha1).digest()
    deslocamento = feito[-1] & 0x0F
    numero = struct.unpack('>I', feito[deslocamento:deslocamento + 4])[0] & 0x7FFFFFFF
    return f'{numero % 10 ** digitos:0{digitos}d}'


def passo_totp(quando: datetime) -> int:
    return int(quando.timestamp()) // 30


def conferir_totp(segredo: bytes, codigo: str, quando: datetime, ultimo_passo: int | None) -> int | None:
    """Passo do código, se ele vale agora (aceita 30 s de relógio adiantado ou atrasado) e não foi usado; senão None."""
    codigo = re.sub(r'\D', '', codigo or '')
    if len(codigo) != 6:
        return None
    agora = passo_totp(quando)
    for passo in (agora - 1, agora, agora + 1):
        if (ultimo_passo is None or passo > ultimo_passo) and hmac.compare_digest(totp(segredo, passo), codigo):
            return passo
    return None


def _codigo_recuperacao() -> str:
    bruto = secrets.token_hex(5)
    return f'{bruto[:5]}-{bruto[5:]}'


def _normalizar_recuperacao(codigo: str) -> str:
    return re.sub(r'[^0-9a-f]', '', (codigo or '').lower())


def qr_svg(texto: str) -> str:
    import qrcode
    import qrcode.image.svg
    saida = io.BytesIO()
    qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2).save(saida)
    return saida.getvalue().decode()


# ----------------------------------------------------------------------------------------------- armazenamento
CAMPOS_ATUALIZAVEIS = {'nome', 'senha_hash', 'versao_documentos', 'confirmado_em', 'totp_segredo', 'totp_pendente',
                       'totp_ultimo_passo', 'recuperacao', 'email_pendente', 'avisar_entrada',
                       'guardar_conversas'}


class ContasMemoria:
    """Contas, códigos e sessões em dicionários (testes e uso local; some ao reiniciar)."""

    def __init__(self):
        self.contas, self.codigos, self.sessoes, self.conversas = {}, {}, {}, {}
        self.trava = threading.Lock()

    def criar(self, nome, email, senha_hash, versao_documentos, agora):
        with self.trava:
            if any(c['email'] == email for c in self.contas.values()):
                return None
            conta = dict(id='us_' + secrets.token_urlsafe(12), nome=nome, email=email, senha_hash=senha_hash,
                         versao_documentos=versao_documentos, criado_em=agora, confirmado_em=None, totp_segredo=None,
                         totp_pendente=None, totp_ultimo_passo=None, recuperacao=[], email_pendente=None,
                         avisar_entrada=True, guardar_conversas=False)
            self.contas[conta['id']] = conta
            return dict(conta)

    def por_email(self, email):
        c = next((c for c in self.contas.values() if c['email'] == email), None)
        return dict(c, recuperacao=list(c['recuperacao'])) if c else None

    def por_id(self, id_conta):
        c = self.contas.get(id_conta)
        return dict(c, recuperacao=list(c['recuperacao'])) if c else None

    def atualizar(self, id_conta, **campos):
        if set(campos) - CAMPOS_ATUALIZAVEIS:
            raise ValueError(f'campos não permitidos: {set(campos) - CAMPOS_ATUALIZAVEIS}')
        with self.trava:
            if id_conta in self.contas:
                self.contas[id_conta].update(campos)

    def trocar_email(self, id_conta, novo) -> bool:
        with self.trava:
            if any(c['email'] == novo for k, c in self.contas.items() if k != id_conta):
                return False
            if id_conta in self.contas:
                self.contas[id_conta].update(email=novo, email_pendente=None)
            return True

    def apagar(self, id_conta):
        with self.trava:
            self.contas.pop(id_conta, None)
            self.codigos = {k: v for k, v in self.codigos.items() if k[0] != id_conta}
            self.sessoes = {k: v for k, v in self.sessoes.items() if v['conta_id'] != id_conta}
            self.conversas = {k: v for k, v in self.conversas.items() if v['conta_id'] != id_conta}

    def guardar_codigo(self, id_conta, tipo, hash_codigo, expira_em, agora):
        with self.trava:
            self.codigos[(id_conta, tipo)] = dict(hash=hash_codigo, expira_em=expira_em, tentativas=0, criado_em=agora)

    def obter_codigo(self, id_conta, tipo):
        c = self.codigos.get((id_conta, tipo))
        return dict(c) if c else None

    def codigo_por_hash(self, tipo, hash_codigo):
        for (id_conta, t), c in self.codigos.items():
            if t == tipo and hmac.compare_digest(c['hash'], hash_codigo):
                return id_conta, dict(c)
        return None

    def tentativa_codigo(self, id_conta, tipo):
        with self.trava:
            if (id_conta, tipo) in self.codigos:
                self.codigos[(id_conta, tipo)]['tentativas'] += 1

    def apagar_codigo(self, id_conta, tipo):
        with self.trava:
            self.codigos.pop((id_conta, tipo), None)

    def criar_sessao(self, hash_token, id_conta, expira_em, agora):
        with self.trava:
            self.sessoes[hash_token] = dict(conta_id=id_conta, expira_em=expira_em, usado_em=agora)

    def obter_sessao(self, hash_token):
        s = self.sessoes.get(hash_token)
        return dict(s) if s else None

    def tocar_sessao(self, hash_token, agora):
        with self.trava:
            if hash_token in self.sessoes:
                self.sessoes[hash_token]['usado_em'] = agora

    def apagar_sessao(self, hash_token):
        with self.trava:
            self.sessoes.pop(hash_token, None)

    def apagar_sessoes_da_conta(self, id_conta, menos=None):
        with self.trava:
            self.sessoes = {k: v for k, v in self.sessoes.items() if v['conta_id'] != id_conta or k == menos}

    def sessoes_da_conta(self, id_conta, agora) -> int:
        limite = agora - timedelta(days=SESSAO_PARADA_DIAS)
        return sum(1 for v in self.sessoes.values()
                   if v['conta_id'] == id_conta and v['expira_em'] > agora and v['usado_em'] > limite)

    # conversas: `dados` chega cifrado (texto base64); aqui só se guarda
    def gravar_conversa(self, id_conta, id_conversa, dados, agora):
        with self.trava:
            atual = self.conversas.get(id_conversa)
            if atual is not None and atual['conta_id'] != id_conta:
                return
            self.conversas[id_conversa] = dict(id=id_conversa, conta_id=id_conta, dados=dados,
                                               criada_em=atual['criada_em'] if atual else agora, atualizada_em=agora)

    def conversas_da_conta(self, id_conta, desde):
        return sorted((dict(c) for c in self.conversas.values() if c['conta_id'] == id_conta and c['atualizada_em'] > desde),
                      key=lambda c: c['atualizada_em'], reverse=True)

    def obter_conversa(self, id_conta, id_conversa, desde):
        c = self.conversas.get(id_conversa)
        return dict(c) if c and c['conta_id'] == id_conta and c['atualizada_em'] > desde else None

    def apagar_conversa(self, id_conta, id_conversa) -> bool:
        with self.trava:
            c = self.conversas.get(id_conversa)
            if c is None or c['conta_id'] != id_conta:
                return False
            del self.conversas[id_conversa]
            return True

    def apagar_conversas(self, id_conta) -> int:
        with self.trava:
            antes = len(self.conversas)
            self.conversas = {k: v for k, v in self.conversas.items() if v['conta_id'] != id_conta}
            return antes - len(self.conversas)

    def podar(self, agora) -> int:
        with self.trava:
            antes = len(self.contas) + len(self.codigos) + len(self.sessoes) + len(self.conversas)
            limite = agora - timedelta(days=PENDENTE_DIAS)
            parada = agora - timedelta(days=SESSAO_PARADA_DIAS)
            pendentes = {k for k, c in self.contas.items() if c['confirmado_em'] is None and c['criado_em'] < limite}
            self.contas = {k: v for k, v in self.contas.items() if k not in pendentes}
            self.codigos = {k: v for k, v in self.codigos.items() if v['expira_em'] > agora and k[0] not in pendentes}
            self.sessoes = {k: v for k, v in self.sessoes.items()
                            if v['expira_em'] > agora and v['usado_em'] > parada and v['conta_id'] not in pendentes}
            velhas = agora - timedelta(days=CONVERSAS_DIAS)
            self.conversas = {k: v for k, v in self.conversas.items()
                              if v['atualizada_em'] > velhas and v['conta_id'] in self.contas}
            return antes - len(self.contas) - len(self.codigos) - len(self.sessoes) - len(self.conversas)

    def fechar(self):
        pass


CRIAR_TABELAS = """
CREATE TABLE IF NOT EXISTS lexia_contas (
    id                text PRIMARY KEY,
    nome              text NOT NULL,
    email             text NOT NULL UNIQUE,
    senha_hash        text NOT NULL,
    versao_documentos text NOT NULL,
    criado_em         timestamptz NOT NULL DEFAULT now(),
    confirmado_em     timestamptz
);
ALTER TABLE lexia_contas ADD COLUMN IF NOT EXISTS totp_segredo text,
                         ADD COLUMN IF NOT EXISTS totp_pendente text,
                         ADD COLUMN IF NOT EXISTS totp_ultimo_passo bigint,
                         ADD COLUMN IF NOT EXISTS recuperacao text[] NOT NULL DEFAULT '{}',
                         ADD COLUMN IF NOT EXISTS email_pendente text,
                         ADD COLUMN IF NOT EXISTS avisar_entrada boolean NOT NULL DEFAULT true,
                         ADD COLUMN IF NOT EXISTS guardar_conversas boolean NOT NULL DEFAULT false;
COMMENT ON TABLE lexia_contas IS
    'Contas da página: nome, e-mail, hash Argon2id da senha, segredo da 2FA cifrado e hash dos códigos de recuperação. Sem IP, sem perguntas. src/integracao/contas.py';
CREATE TABLE IF NOT EXISTS lexia_contas_codigos (
    conta_id   text NOT NULL REFERENCES lexia_contas(id) ON DELETE CASCADE,
    tipo       text NOT NULL,
    hash       char(64) NOT NULL,
    expira_em  timestamptz NOT NULL,
    tentativas integer NOT NULL DEFAULT 0,
    criado_em  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conta_id, tipo)
);
ALTER TABLE lexia_contas_codigos DROP CONSTRAINT IF EXISTS lexia_contas_codigos_tipo_check;
ALTER TABLE lexia_contas_codigos ADD CONSTRAINT lexia_contas_codigos_tipo_check
    CHECK (tipo IN ('confirmar', 'redefinir', 'segundo_fator', 'trocar_email'));
CREATE TABLE IF NOT EXISTS lexia_contas_sessoes (
    hash      char(64) PRIMARY KEY,
    conta_id  text NOT NULL REFERENCES lexia_contas(id) ON DELETE CASCADE,
    criado_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL
);
ALTER TABLE lexia_contas_sessoes ADD COLUMN IF NOT EXISTS usado_em timestamptz NOT NULL DEFAULT now();
CREATE TABLE IF NOT EXISTS lexia_conversas (
    id            text PRIMARY KEY,
    conta_id      text NOT NULL REFERENCES lexia_contas(id) ON DELETE CASCADE,
    dados         text NOT NULL,
    criada_em     timestamptz NOT NULL DEFAULT now(),
    atualizada_em timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS lexia_conversas_conta ON lexia_conversas (conta_id, atualizada_em DESC);
COMMENT ON TABLE lexia_conversas IS
    'Conversas guardadas por escolha da pessoa (desligado por padrão): perguntas e respostas com dados pessoais mascarados, cifradas (AES-256-GCM). Somem 30 dias depois da última mensagem. src/integracao/contas.py';
"""
COLUNAS = ('id', 'nome', 'email', 'senha_hash', 'versao_documentos', 'criado_em', 'confirmado_em', 'totp_segredo',
           'totp_pendente', 'totp_ultimo_passo', 'recuperacao', 'email_pendente', 'avisar_entrada', 'guardar_conversas')


class ContasPostgres(ContasMemoria):
    """Mesma interface, no Postgres do serviço. Uma conexão, com trava e reconexão (como `AprovacoesPostgres`)."""

    def __init__(self, database_url: str, driver=None):
        if driver is None:          # ou src.integracao.neon_http, onde só a porta 443 sai
            import psycopg as driver
        self._psycopg = driver
        self.url, self.conexao = database_url, None
        self.trava = threading.Lock()
        self._sql(CRIAR_TABELAS)

    def _sql(self, sql, parametros=(), modo='contar'):
        with self.trava:
            for tentativa in (1, 2):
                try:
                    if self.conexao is None or self.conexao.closed:
                        self.conexao = self._psycopg.connect(self.url, connect_timeout=10, autocommit=True)
                    with self.conexao.cursor() as cur:
                        cur.execute(sql, parametros)
                        if modo == 'uma':
                            return cur.fetchone()
                        if modo == 'todas':
                            return cur.fetchall()
                        return cur.rowcount
                except self._psycopg.OperationalError:
                    self.conexao = None
                    if tentativa == 2:
                        raise

    def _conta(self, linha):
        if not linha:
            return None
        conta = dict(zip(COLUNAS, linha))
        conta['recuperacao'] = list(conta['recuperacao'] or [])
        return conta

    def criar(self, nome, email, senha_hash, versao_documentos, agora):
        linha = self._sql(
            'INSERT INTO lexia_contas (id, nome, email, senha_hash, versao_documentos, criado_em) '
            f'VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (email) DO NOTHING RETURNING {", ".join(COLUNAS)}',
            ('us_' + secrets.token_urlsafe(12), nome, email, senha_hash, versao_documentos, agora), 'uma')
        return self._conta(linha)

    def por_email(self, email):
        return self._conta(self._sql(f'SELECT {", ".join(COLUNAS)} FROM lexia_contas WHERE email = %s', (email,), 'uma'))

    def por_id(self, id_conta):
        return self._conta(self._sql(f'SELECT {", ".join(COLUNAS)} FROM lexia_contas WHERE id = %s', (id_conta,), 'uma'))

    def atualizar(self, id_conta, **campos):
        if not campos or set(campos) - CAMPOS_ATUALIZAVEIS:
            raise ValueError(f'campos não permitidos: {set(campos) - CAMPOS_ATUALIZAVEIS}')
        sets = ', '.join(f'{c} = %s' for c in campos)     # nomes vêm da lista fixa acima; valores vão como parâmetro
        self._sql(f'UPDATE lexia_contas SET {sets} WHERE id = %s', (*campos.values(), id_conta))

    def trocar_email(self, id_conta, novo) -> bool:
        try:
            self._sql('UPDATE lexia_contas SET email = %s, email_pendente = NULL WHERE id = %s', (novo, id_conta))
        except self._psycopg.errors.UniqueViolation:
            return False
        return True

    def apagar(self, id_conta):
        self._sql('DELETE FROM lexia_contas WHERE id = %s', (id_conta,))

    def guardar_codigo(self, id_conta, tipo, hash_codigo, expira_em, agora):
        self._sql('INSERT INTO lexia_contas_codigos (conta_id, tipo, hash, expira_em, criado_em) VALUES (%s, %s, %s, %s, %s) '
                  'ON CONFLICT (conta_id, tipo) DO UPDATE SET hash = EXCLUDED.hash, expira_em = EXCLUDED.expira_em, '
                  'tentativas = 0, criado_em = EXCLUDED.criado_em', (id_conta, tipo, hash_codigo, expira_em, agora))

    def obter_codigo(self, id_conta, tipo):
        linha = self._sql('SELECT hash, expira_em, tentativas, criado_em FROM lexia_contas_codigos '
                          'WHERE conta_id = %s AND tipo = %s', (id_conta, tipo), 'uma')
        return dict(zip(('hash', 'expira_em', 'tentativas', 'criado_em'), linha)) if linha else None

    def codigo_por_hash(self, tipo, hash_codigo):
        linha = self._sql('SELECT conta_id, hash, expira_em, tentativas, criado_em FROM lexia_contas_codigos '
                          'WHERE tipo = %s AND hash = %s', (tipo, hash_codigo), 'uma')
        return (linha[0], dict(zip(('hash', 'expira_em', 'tentativas', 'criado_em'), linha[1:]))) if linha else None

    def tentativa_codigo(self, id_conta, tipo):
        self._sql('UPDATE lexia_contas_codigos SET tentativas = tentativas + 1 WHERE conta_id = %s AND tipo = %s',
                  (id_conta, tipo))

    def apagar_codigo(self, id_conta, tipo):
        self._sql('DELETE FROM lexia_contas_codigos WHERE conta_id = %s AND tipo = %s', (id_conta, tipo))

    def criar_sessao(self, hash_token, id_conta, expira_em, agora):
        self._sql('INSERT INTO lexia_contas_sessoes (hash, conta_id, expira_em, usado_em) VALUES (%s, %s, %s, %s)',
                  (hash_token, id_conta, expira_em, agora))

    def obter_sessao(self, hash_token):
        linha = self._sql('SELECT conta_id, expira_em, usado_em FROM lexia_contas_sessoes WHERE hash = %s',
                          (hash_token,), 'uma')
        return dict(zip(('conta_id', 'expira_em', 'usado_em'), linha)) if linha else None

    def tocar_sessao(self, hash_token, agora):
        self._sql('UPDATE lexia_contas_sessoes SET usado_em = %s WHERE hash = %s', (agora, hash_token))

    def apagar_sessao(self, hash_token):
        self._sql('DELETE FROM lexia_contas_sessoes WHERE hash = %s', (hash_token,))

    def apagar_sessoes_da_conta(self, id_conta, menos=None):
        self._sql('DELETE FROM lexia_contas_sessoes WHERE conta_id = %s AND hash IS DISTINCT FROM %s', (id_conta, menos))

    def sessoes_da_conta(self, id_conta, agora) -> int:
        linha = self._sql('SELECT count(*) FROM lexia_contas_sessoes WHERE conta_id = %s AND expira_em > %s '
                          'AND usado_em > %s', (id_conta, agora, agora - timedelta(days=SESSAO_PARADA_DIAS)), 'uma')
        return int(linha[0])

    def gravar_conversa(self, id_conta, id_conversa, dados, agora):
        self._sql('INSERT INTO lexia_conversas (id, conta_id, dados, criada_em, atualizada_em) VALUES (%s, %s, %s, %s, %s) '
                  'ON CONFLICT (id) DO UPDATE SET dados = EXCLUDED.dados, atualizada_em = EXCLUDED.atualizada_em '
                  'WHERE lexia_conversas.conta_id = EXCLUDED.conta_id', (id_conversa, id_conta, dados, agora, agora))

    def conversas_da_conta(self, id_conta, desde):
        linhas = self._sql('SELECT id, conta_id, dados, criada_em, atualizada_em FROM lexia_conversas '
                           'WHERE conta_id = %s AND atualizada_em > %s ORDER BY atualizada_em DESC', (id_conta, desde),
                           'todas')
        return [dict(zip(('id', 'conta_id', 'dados', 'criada_em', 'atualizada_em'), linha)) for linha in linhas]

    def obter_conversa(self, id_conta, id_conversa, desde):
        linha = self._sql('SELECT id, conta_id, dados, criada_em, atualizada_em FROM lexia_conversas '
                          'WHERE id = %s AND conta_id = %s AND atualizada_em > %s', (id_conversa, id_conta, desde), 'uma')
        return dict(zip(('id', 'conta_id', 'dados', 'criada_em', 'atualizada_em'), linha)) if linha else None

    def apagar_conversa(self, id_conta, id_conversa) -> bool:
        return self._sql('DELETE FROM lexia_conversas WHERE id = %s AND conta_id = %s', (id_conversa, id_conta)) > 0

    def apagar_conversas(self, id_conta) -> int:
        return self._sql('DELETE FROM lexia_conversas WHERE conta_id = %s', (id_conta,))

    def podar(self, agora) -> int:
        limite = agora - timedelta(days=PENDENTE_DIAS)
        return (self._sql('DELETE FROM lexia_conversas WHERE atualizada_em <= %s',
                          (agora - timedelta(days=CONVERSAS_DIAS),))
                + self._sql('DELETE FROM lexia_contas WHERE confirmado_em IS NULL AND criado_em < %s', (limite,))
                + self._sql('DELETE FROM lexia_contas_codigos WHERE expira_em <= %s', (agora,))
                + self._sql('DELETE FROM lexia_contas_sessoes WHERE expira_em <= %s OR usado_em <= %s',
                            (agora, agora - timedelta(days=SESSAO_PARADA_DIAS))))

    def fechar(self):
        if self.conexao is not None:
            self.conexao.close()


# ------------------------------------------------------------------------------------------------------ regras
class Contas:
    """Regras do cadastro, da confirmação, da entrada, da 2FA e da redefinição, sobre um armazenamento.

    `enviar(email, assunto, corpo)`: manda o e-mail (em segundo plano: quem chama não espera).
    `url_publica`: endereço do site para o link de redefinição. Vem da configuração, nunca do cabeçalho Host do
    pedido (senão alguém pediria a redefinição de outra pessoa com um Host falso e o link apontaria para o site dele).
    `cifra`: `src.documentos.cifra.Cifra` com a chave de LEXIA_CHAVE_CONTAS, para o segredo da 2FA e as conversas
    guardadas. Sem ela, as duas ficam indisponíveis (nada disso vai para o banco em claro).
    """

    def __init__(self, armazenamento, enviar, url_publica: str, versao_documentos=lambda: '', relogio=_agora,
                 hasher=None, cifra=None):
        self.db, self.enviar, self.relogio = armazenamento, enviar, relogio
        self.url_publica = url_publica.rstrip('/')
        self.versao_documentos = versao_documentos
        self.hasher = hasher or novo_hasher()
        self.cifra = cifra
        self._hash_falso = self.hasher.hash(secrets.token_urlsafe(16))

    @property
    def dois_fatores_disponivel(self) -> bool:
        return self.cifra is not None

    @property
    def conversas_disponivel(self) -> bool:
        return self.cifra is not None

    def _hash(self, senha):
        return self.hasher.hash(_normalizar_senha(senha))

    def _confere(self, senha, guardado):
        return conferir_senha(senha, guardado, self.hasher)

    # --- e-mails
    def _mandar_codigo(self, conta):
        agora = self.relogio()
        anterior = self.db.obter_codigo(conta['id'], 'confirmar')
        if anterior and (agora - anterior['criado_em']).total_seconds() < REENVIO_SEGUNDOS:
            return                                   # o anterior acabou de sair: não manda outro
        codigo = f'{secrets.randbelow(10 ** 6):06d}'
        self.db.guardar_codigo(conta['id'], 'confirmar', _sha(f"{conta['id']}:{codigo}"),
                               agora + timedelta(minutes=CODIGO_MINUTOS), agora)
        self.enviar(conta['email'], '[Lexo.AI] Seu código de confirmação',
                    f"Olá, {conta['nome']}.\n\nSeu código de confirmação da Lexo.AI é: {codigo}\n\n"
                    f"Ele vale por {CODIGO_MINUTOS} minutos. Se você não pediu este código, ignore este e-mail: "
                    'sem o código, a conta não é criada.\n')

    def _avisar_conta_existente(self, conta):
        self.enviar(conta['email'], '[Lexo.AI] Tentativa de cadastro com o seu e-mail',
                    f"Olá, {conta['nome']}.\n\nAlguém tentou criar uma conta na Lexo.AI com este e-mail, que já tem "
                    'conta. Se foi você, entre com a sua senha ou use "Esqueci a senha". Se não foi, ignore este '
                    'e-mail: nada mudou na sua conta.\n')

    # --- cadastro e confirmação
    def cadastrar(self, nome: str, email: str, senha: str) -> None:
        nome = ' '.join(unicodedata.normalize('NFKC', nome or '').split())
        email = normalizar_email(email)
        if not nome or len(nome) > NOME_MAX:
            raise ErroConta(f'Informe o seu nome (até {NOME_MAX} caracteres).')
        if len(email) > 254 or not EMAIL.match(email):
            raise ErroConta('Informe um e-mail válido.')
        motivos = problemas_senha(senha, email, nome)
        if motivos:
            raise ErroConta(' '.join(motivos))
        agora = self.relogio()
        senha_hash = self._hash(senha)                 # sempre: o tempo da resposta não diz se o e-mail tem conta
        existente = self.db.por_email(email)
        if existente is None:
            conta = self.db.criar(nome, email, senha_hash, self.versao_documentos(), agora)
            if conta is not None:
                self._mandar_codigo(conta)
                return
            existente = self.db.por_email(email)       # cadastro simultâneo com o mesmo e-mail
        if existente['confirmado_em'] is None:
            # ainda não confirmada: quem tem acesso ao e-mail é quem confirma; vale o último cadastro
            self.db.atualizar(existente['id'], nome=nome, senha_hash=senha_hash,
                              versao_documentos=self.versao_documentos())
            self._mandar_codigo(dict(existente, nome=nome))
        else:
            self._avisar_conta_existente(existente)

    def reenviar(self, email: str) -> None:
        conta = self.db.por_email(normalizar_email(email))
        if conta and conta['confirmado_em'] is None:
            self._mandar_codigo(conta)

    def confirmar(self, email: str, codigo: str) -> dict:
        erro = ErroConta('Código incorreto ou vencido. Confira o e-mail ou peça um código novo.')
        conta = self.db.por_email(normalizar_email(email))
        codigo = re.sub(r'\D', '', codigo or '')
        if conta is None or conta['confirmado_em'] is not None or len(codigo) != 6:
            raise erro
        guardado = self.db.obter_codigo(conta['id'], 'confirmar')
        if guardado is None or guardado['expira_em'] <= self.relogio() or guardado['tentativas'] >= CODIGO_TENTATIVAS:
            raise erro
        self.db.tentativa_codigo(conta['id'], 'confirmar')
        if not hmac.compare_digest(guardado['hash'], _sha(f"{conta['id']}:{codigo}")):
            raise erro
        self.db.apagar_codigo(conta['id'], 'confirmar')
        self.db.atualizar(conta['id'], confirmado_em=self.relogio())
        return self.db.por_id(conta['id'])

    # --- entrada
    def entrar(self, email: str, senha: str) -> dict:
        """Conta, se a senha confere e não há 2FA. Com 2FA: `PrecisaSegundoFator` com o token do passo seguinte."""
        conta = self.db.por_email(normalizar_email(email))
        certa = self._confere(senha, conta['senha_hash'] if conta else self._hash_falso)
        if conta is None or not certa:
            raise ErroConta('E-mail ou senha incorretos.')
        if precisa_refazer(conta['senha_hash'], self.hasher):          # scrypt antigo ou parâmetros mais fracos
            self.db.atualizar(conta['id'], senha_hash=self._hash(senha))
        if conta['confirmado_em'] is None:
            self._mandar_codigo(conta)
            raise PrecisaConfirmar('Falta confirmar o seu e-mail: enviamos um código para ele.')
        if conta['totp_segredo']:
            token, agora = secrets.token_urlsafe(32), self.relogio()
            self.db.guardar_codigo(conta['id'], 'segundo_fator', _sha(token),
                                   agora + timedelta(minutes=SEGUNDO_FATOR_MINUTOS), agora)
            raise PrecisaSegundoFator(token)
        return conta

    def entrar_segundo_fator(self, token: str, codigo: str) -> dict:
        erro = ErroConta('Código incorreto ou vencido. Se o tempo acabou, entre de novo com a senha.')
        if not token or len(token) > 100:
            raise erro
        achado = self.db.codigo_por_hash('segundo_fator', _sha(token))
        if achado is None:
            raise erro
        id_conta, guardado = achado
        if guardado['expira_em'] <= self.relogio() or guardado['tentativas'] >= CODIGO_TENTATIVAS:
            self.db.apagar_codigo(id_conta, 'segundo_fator')
            raise erro
        self.db.tentativa_codigo(id_conta, 'segundo_fator')
        conta = self.db.por_id(id_conta)
        if conta is None or not self._conferir_segundo_fator(conta, codigo):
            raise erro
        self.db.apagar_codigo(id_conta, 'segundo_fator')
        return self.db.por_id(id_conta)

    # --- 2FA
    def _cifrar(self, id_conta, segredo: bytes) -> str:
        return base64.b64encode(self.cifra.cifrar(segredo, id_conta)).decode()

    def _decifrar(self, id_conta, guardado: str) -> bytes:
        return self.cifra.decifrar(base64.b64decode(guardado), id_conta)

    def _conferir_segundo_fator(self, conta, codigo) -> bool:
        """Código do aplicativo (cada um vale uma vez) ou um código de recuperação (uso único)."""
        if not conta['totp_segredo'] or self.cifra is None:
            return False
        passo = conferir_totp(self._decifrar(conta['id'], conta['totp_segredo']), codigo, self.relogio(),
                              conta['totp_ultimo_passo'])
        if passo is not None:
            self.db.atualizar(conta['id'], totp_ultimo_passo=passo)
            return True
        normal = _normalizar_recuperacao(codigo)
        if len(normal) == 10:
            alvo = _sha(normal)
            for h in conta['recuperacao']:
                if hmac.compare_digest(h, alvo):
                    self.db.atualizar(conta['id'], recuperacao=[x for x in conta['recuperacao'] if x != h])
                    return True
        return False

    def iniciar_2fa(self, conta: dict, senha: str) -> dict:
        if self.cifra is None:
            raise ErroConta('A verificação em duas etapas não está disponível agora.')
        if conta['totp_segredo']:
            raise ErroConta('A verificação em duas etapas já está ligada.')
        if not self._confere(senha, conta['senha_hash']):
            raise ErroConta('Senha incorreta.')
        segredo = secrets.token_bytes(20)
        self.db.atualizar(conta['id'], totp_pendente=self._cifrar(conta['id'], segredo))
        b32 = base64.b32encode(segredo).decode().rstrip('=')
        uri = (f'otpauth://totp/{quote(EMISSOR)}:{quote(conta["email"])}?secret={b32}&issuer={quote(EMISSOR)}'
               '&algorithm=SHA1&digits=6&period=30')
        return dict(segredo=' '.join(b32[i:i + 4] for i in range(0, len(b32), 4)), uri=uri,
                    qr=base64.b64encode(qr_svg(uri).encode()).decode())

    def ativar_2fa(self, conta: dict, codigo: str, token_atual: str | None = None) -> list[str]:
        """Liga a 2FA, devolve os códigos de recuperação (só desta vez) e encerra as outras sessões."""
        if self.cifra is None or not conta['totp_pendente']:
            raise ErroConta('Comece a ativação de novo.')
        segredo = self._decifrar(conta['id'], conta['totp_pendente'])
        passo = conferir_totp(segredo, codigo, self.relogio(), None)
        if passo is None:
            raise ErroConta('Código incorreto. Confira o horário do celular e digite o código que aparece agora.')
        codigos = [_codigo_recuperacao() for _ in range(RECUPERACAO_QTD)]
        self.db.atualizar(conta['id'], totp_segredo=conta['totp_pendente'], totp_pendente=None, totp_ultimo_passo=passo,
                          recuperacao=[_sha(_normalizar_recuperacao(c)) for c in codigos])
        self.db.apagar_sessoes_da_conta(conta['id'], menos=_sha(token_atual) if token_atual else None)
        return codigos

    def desativar_2fa(self, conta: dict, senha: str, codigo: str) -> None:
        if not conta['totp_segredo']:
            raise ErroConta('A verificação em duas etapas já está desligada.')
        if not self._confere(senha, conta['senha_hash']) or not self._conferir_segundo_fator(conta, codigo):
            raise ErroConta('Senha ou código incorretos.')
        self.db.atualizar(conta['id'], totp_segredo=None, totp_pendente=None, totp_ultimo_passo=None, recuperacao=[])

    # --- sessão
    def nova_sessao(self, id_conta: str) -> str:
        token, agora = secrets.token_urlsafe(32), self.relogio()
        self.db.criar_sessao(_sha(token), id_conta, agora + timedelta(days=SESSAO_DIAS), agora)
        return token

    def conta_da_sessao(self, token: str | None) -> dict | None:
        if not token or len(token) > 100:
            return None
        hash_token, agora = _sha(token), self.relogio()
        sessao = self.db.obter_sessao(hash_token)
        if sessao is None or sessao['expira_em'] <= agora or \
                sessao['usado_em'] <= agora - timedelta(days=SESSAO_PARADA_DIAS):
            return None
        conta = self.db.por_id(sessao['conta_id'])
        if conta is None or conta['confirmado_em'] is None:
            return None
        if agora - sessao['usado_em'] > timedelta(hours=1):              # marca o uso no máximo uma vez por hora
            self.db.tocar_sessao(hash_token, agora)
        return conta

    def sessoes_abertas(self, conta: dict) -> int:
        return self.db.sessoes_da_conta(conta['id'], self.relogio())

    def sair_dos_outros(self, conta: dict, token_atual: str) -> None:
        self.db.apagar_sessoes_da_conta(conta['id'], menos=_sha(token_atual))

    def sair(self, token: str | None) -> None:
        if token:
            self.db.apagar_sessao(_sha(token))

    # --- redefinição de senha
    def esqueci(self, email: str) -> None:
        conta = self.db.por_email(normalizar_email(email))
        if conta is None:
            return
        agora = self.relogio()
        anterior = self.db.obter_codigo(conta['id'], 'redefinir')
        if anterior and (agora - anterior['criado_em']).total_seconds() < REENVIO_SEGUNDOS:
            return
        token = secrets.token_urlsafe(32)
        self.db.guardar_codigo(conta['id'], 'redefinir', _sha(token), agora + timedelta(minutes=LINK_MINUTOS), agora)
        self.enviar(conta['email'], '[Lexo.AI] Redefinição de senha',
                    f"Olá, {conta['nome']}.\n\nPara criar uma senha nova, abra o link abaixo. Ele vale por "
                    f'{LINK_MINUTOS} minutos e só pode ser usado uma vez:\n\n{self.url_publica}/redefinir#t={token}\n\n'
                    'Se você não pediu a redefinição, ignore este e-mail: a sua senha continua a mesma.\n')

    def redefinir(self, token: str, senha: str) -> dict:
        """Troca a senha. A 2FA, se ligada, continua: a próxima entrada pede o código do aplicativo."""
        erro = ErroConta('Este link de redefinição é inválido, já foi usado ou venceu. Peça um novo em "Esqueci a senha".')
        if not token or len(token) > 100:
            raise erro
        achado = self.db.codigo_por_hash('redefinir', _sha(token))
        if achado is None or achado[1]['expira_em'] <= self.relogio():
            raise erro
        conta = self.db.por_id(achado[0])
        if conta is None:
            raise erro
        motivos = problemas_senha(senha, conta['email'], conta['nome'])
        if motivos:
            raise ErroConta(' '.join(motivos))
        self.db.apagar_codigo(conta['id'], 'redefinir')       # uso único
        mudancas = dict(senha_hash=self._hash(senha))
        if conta['confirmado_em'] is None:
            mudancas['confirmado_em'] = self.relogio()        # o link chegou ao e-mail: ele é da pessoa
        self.db.atualizar(conta['id'], **mudancas)
        self.db.apagar_sessoes_da_conta(conta['id'])          # quem estava entrado com a senha velha sai
        return self.db.por_id(conta['id'])

    # --- dados cadastrais, preferências e portabilidade
    def atualizar_nome(self, conta: dict, nome: str) -> dict:
        nome = ' '.join(unicodedata.normalize('NFKC', nome or '').split())
        if not nome or len(nome) > NOME_MAX:
            raise ErroConta(f'Informe o seu nome (até {NOME_MAX} caracteres).')
        self.db.atualizar(conta['id'], nome=nome)
        return self.db.por_id(conta['id'])

    def trocar_senha(self, conta: dict, atual: str, nova: str, token_atual: str | None = None) -> None:
        """Pede a senha atual; os outros dispositivos saem e o e-mail da conta recebe um aviso."""
        if not self._confere(atual, conta['senha_hash']):
            raise ErroConta('Senha atual incorreta.')
        motivos = problemas_senha(nova, conta['email'], conta['nome'])
        if motivos:
            raise ErroConta(' '.join(motivos))
        if self._confere(nova, conta['senha_hash']):
            raise ErroConta('A senha nova precisa ser diferente da atual.')
        self.db.atualizar(conta['id'], senha_hash=self._hash(nova))
        self.db.apagar_sessoes_da_conta(conta['id'], menos=_sha(token_atual) if token_atual else None)
        self.enviar(conta['email'], '[Lexo.AI] Sua senha foi trocada',
                    f"Olá, {conta['nome']}.\n\nA senha da sua conta na Lexo.AI acabou de ser trocada, e os outros "
                    'dispositivos foram desconectados. Se não foi você, use "Esqueci a senha" agora para criar uma '
                    'senha nova.\n')

    def pedir_troca_email(self, conta: dict, senha: str, novo: str) -> None:
        """Manda um código para o e-mail novo; a troca só vale com ele. Resposta igual se o e-mail já tiver conta."""
        novo = normalizar_email(novo)
        if not self._confere(senha, conta['senha_hash']):
            raise ErroConta('Senha incorreta.')
        if len(novo) > 254 or not EMAIL.match(novo):
            raise ErroConta('Informe um e-mail válido.')
        if novo == conta['email']:
            raise ErroConta('Esse já é o e-mail da sua conta.')
        agora = self.relogio()
        anterior = self.db.obter_codigo(conta['id'], 'trocar_email')
        if anterior and (agora - anterior['criado_em']).total_seconds() < REENVIO_SEGUNDOS:
            return
        if self.db.por_email(novo) is not None:
            self.enviar(novo, '[Lexo.AI] Pedido para usar este e-mail',
                        'Olá.\n\nAlguém pediu para mudar o e-mail de uma conta da Lexo.AI para este endereço, que já '
                        'tem conta. Nada foi mudado. Se não foi você, ignore este e-mail.\n')
            return
        codigo = f'{secrets.randbelow(10 ** 6):06d}'
        self.db.atualizar(conta['id'], email_pendente=novo)
        self.db.guardar_codigo(conta['id'], 'trocar_email', _sha(f"{conta['id']}:{novo}:{codigo}"),
                               agora + timedelta(minutes=CODIGO_MINUTOS), agora)
        self.enviar(novo, '[Lexo.AI] Confirme o seu e-mail novo',
                    f"Olá, {conta['nome']}.\n\nPara usar este e-mail na sua conta da Lexo.AI, digite o código: "
                    f'{codigo}\n\nEle vale por {CODIGO_MINUTOS} minutos. Se você não pediu a troca, ignore este '
                    'e-mail: nada muda.\n')

    def confirmar_troca_email(self, conta: dict, codigo: str) -> dict:
        erro = ErroConta('Código incorreto ou vencido. Peça a troca de novo.')
        codigo, novo = re.sub(r'\D', '', codigo or ''), conta.get('email_pendente')
        guardado = self.db.obter_codigo(conta['id'], 'trocar_email')
        if not novo or len(codigo) != 6 or guardado is None or guardado['expira_em'] <= self.relogio() \
                or guardado['tentativas'] >= CODIGO_TENTATIVAS:
            raise erro
        self.db.tentativa_codigo(conta['id'], 'trocar_email')
        if not hmac.compare_digest(guardado['hash'], _sha(f"{conta['id']}:{novo}:{codigo}")):
            raise erro
        self.db.apagar_codigo(conta['id'], 'trocar_email')
        if not self.db.trocar_email(conta['id'], novo):
            self.db.atualizar(conta['id'], email_pendente=None)
            raise ErroConta('Não foi possível usar esse e-mail. Tente outro.')
        self.enviar(conta['email'], '[Lexo.AI] O e-mail da sua conta mudou',
                    f"Olá, {conta['nome']}.\n\nO e-mail da sua conta na Lexo.AI mudou para {novo}. A partir de agora, "
                    'os avisos e a redefinição de senha vão para ele. Se não foi você, escreva para o contato da '
                    'Política de Privacidade.\n')
        return self.db.por_id(conta['id'])

    def preferencias(self, conta: dict, avisar_entrada: bool | None = None, guardar_conversas: bool | None = None) -> dict:
        campos = {}
        if avisar_entrada is not None:
            campos['avisar_entrada'] = bool(avisar_entrada)
        if guardar_conversas is not None:
            if guardar_conversas and not self.conversas_disponivel:
                raise ErroConta('Guardar conversas não está disponível agora.')
            campos['guardar_conversas'] = bool(guardar_conversas)
            if not guardar_conversas:
                self.db.apagar_conversas(conta['id'])              # desligar apaga o que estava guardado
        if campos:
            self.db.atualizar(conta['id'], **campos)
        return self.db.por_id(conta['id'])

    # --- conversas guardadas (opcional)
    def _desde(self):
        return self.relogio() - timedelta(days=CONVERSAS_DIAS)

    def _abrir(self, linha) -> dict:
        dado = f"{linha['conta_id']}|{linha['id']}"
        return json.loads(self.cifra.decifrar(base64.b64decode(linha['dados']), dado).decode('utf-8'))

    def _fechar(self, id_conta, id_conversa, conteudo) -> str:
        bruto = json.dumps(conteudo, ensure_ascii=False).encode('utf-8')
        return base64.b64encode(self.cifra.cifrar(bruto, f'{id_conta}|{id_conversa}')).decode()

    def guarda_conversas(self, conta: dict | None) -> bool:
        return bool(conta and conta.get('guardar_conversas') and self.conversas_disponivel)

    def anotar_conversa(self, conta: dict, id_conversa: str | None, pergunta: str, resposta: str,
                        fontes: list[str]) -> str | None:
        """Junta a troca à conversa `id_conversa` (ou começa outra) e devolve o id. Os textos já chegam mascarados."""
        if not self.guarda_conversas(conta):
            return None
        agora = self.relogio()
        linha = self.db.obter_conversa(conta['id'], id_conversa, self._desde()) \
            if id_conversa and ID_CONVERSA.match(id_conversa) else None
        conteudo = self._abrir(linha) if linha else None
        if conteudo is None or len(conteudo['mensagens']) >= TROCAS_MAX:
            id_conversa = 'cv_' + secrets.token_urlsafe(12)
            conteudo = dict(titulo=' '.join(pergunta.split())[:80], mensagens=[])
            existentes = self.db.conversas_da_conta(conta['id'], self._desde())
            for velha in existentes[CONVERSAS_MAX - 1:]:                     # a mais antiga sai
                self.db.apagar_conversa(conta['id'], velha['id'])
        conteudo['mensagens'].append(dict(pergunta=pergunta, resposta=resposta, fontes=list(fontes)[:10],
                                          quando=agora.isoformat()))
        self.db.gravar_conversa(conta['id'], id_conversa, self._fechar(conta['id'], id_conversa, conteudo), agora)
        return id_conversa

    def listar_conversas(self, conta: dict) -> list[dict]:
        if not self.conversas_disponivel:
            return []
        saida = []
        for linha in self.db.conversas_da_conta(conta['id'], self._desde()):
            try:
                conteudo = self._abrir(linha)
            except Exception:
                continue
            saida.append(dict(id=linha['id'], titulo=conteudo['titulo'], trocas=len(conteudo['mensagens']),
                              atualizada_em=linha['atualizada_em'].isoformat(),
                              apaga_em=(linha['atualizada_em'] + timedelta(days=CONVERSAS_DIAS)).isoformat()))
        return saida

    def abrir_conversa(self, conta: dict, id_conversa: str) -> dict | None:
        if not self.conversas_disponivel or not ID_CONVERSA.match(id_conversa or ''):
            return None
        linha = self.db.obter_conversa(conta['id'], id_conversa, self._desde())
        if linha is None:
            return None
        conteudo = self._abrir(linha)
        return dict(id=linha['id'], titulo=conteudo['titulo'], mensagens=conteudo['mensagens'],
                    atualizada_em=linha['atualizada_em'].isoformat())

    def apagar_conversa(self, conta: dict, id_conversa: str) -> bool:
        return bool(ID_CONVERSA.match(id_conversa or '')) and self.db.apagar_conversa(conta['id'], id_conversa)

    def apagar_conversas(self, conta: dict) -> int:
        return self.db.apagar_conversas(conta['id'])

    def avisar_entrada(self, conta: dict) -> None:
        """E-mail opcional (ligado por padrão) a cada entrada nova, sem IP nem aparelho (não guardamos)."""
        if not conta.get('avisar_entrada', True):
            return
        quando = self.relogio().astimezone(timezone(timedelta(hours=-3))).strftime('%d/%m/%Y às %H:%M')
        self.enviar(conta['email'], '[Lexo.AI] Nova entrada na sua conta',
                    f"Olá, {conta['nome']}.\n\nHouve uma entrada na sua conta da Lexo.AI em {quando} (horário de "
                    'Brasília). Se foi você, não precisa fazer nada. Se não foi, troque a senha e use "Sair dos '
                    'outros dispositivos" em "Sua conta".\n\nPara não receber este aviso, desligue-o em "Sua conta", '
                    'em "Comunicação e consentimento".\n')

    def exportar(self, conta: dict) -> dict:
        """Cópia dos dados da conta (LGPD, art. 18, II e V), sem hashes nem segredos."""
        data = lambda d: d.isoformat() if d else None
        return {
            'nome': conta['nome'], 'email': conta['email'], 'criada_em': data(conta['criado_em']),
            'email_confirmado_em': data(conta['confirmado_em']),
            'versao_dos_termos_e_da_politica_aceitos': conta['versao_documentos'],
            'verificacao_em_duas_etapas': bool(conta['totp_segredo']),
            'codigos_de_recuperacao_restantes': len(conta['recuperacao']) if conta['totp_segredo'] else 0,
            'aviso_de_nova_entrada_por_email': bool(conta.get('avisar_entrada', True)),
            'guardar_conversas': bool(conta.get('guardar_conversas')),
            'conversas_guardadas': [self.abrir_conversa(conta, c['id']) for c in self.listar_conversas(conta)],
            'sessoes_abertas': self.sessoes_abertas(conta),
            'observacao': ('A senha, os códigos e as sessões são guardados só como código (hash), e o segredo da '
                           'verificação em duas etapas fica cifrado: por isso não aparecem aqui. As perguntas só '
                           f'ficam na conta se "Guardar minhas conversas" estiver ligado: com os dados pessoais '
                           f'mascarados, cifradas e por {CONVERSAS_DIAS} dias depois da última mensagem.'),
        }

    # --- exclusão e poda
    def excluir(self, conta: dict, senha: str, codigo: str = '') -> None:
        if not self._confere(senha, conta['senha_hash']):
            raise ErroConta('Senha incorreta.')
        if conta['totp_segredo'] and not self._conferir_segundo_fator(conta, codigo):
            raise ErroConta('Digite também o código do aplicativo autenticador (ou um código de recuperação).')
        self.db.apagar(conta['id'])

    def podar(self) -> int:
        return self.db.podar(self.relogio())
