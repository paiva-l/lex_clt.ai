"""Cache semântico da busca do LexIA (candidato à v3.7, 2026-12-10).

Quando uma pergunta é muito parecida com uma já respondida, o serviço reaproveita as fontes que a busca entregou
naquela vez e pula o RAG (BGE-M3 + BM25 nas 3 bases + reranker, cerca de 20 s na CPU). A escolha das fontes, a
redação, o validador, a segunda passada e o fallback continuam rodando como sempre: o cache guarda FONTES, nunca
respostas.

Acerto de cache, tudo ao mesmo tempo:
  1. similaridade de cosseno >= `limiar` entre o vetor BGE-M3 da pergunta (o mesmo modelo da busca) e o de uma
     pergunta guardada;
  2. mesma `assinatura`: os termos que mudam a norma aplicável precisam coincidir (doméstica × CLT, gestante,
     intermitente, aprendiz, com ou sem justa causa, pedido de demissão, números como "6 horas" ou "2 anos"…).
     Perguntas quase iguais com regimes diferentes, como "doméstica tem hora extra?" e "tenho hora extra?", não
     compartilham fontes;
  3. mesma `impressao` da busca: a configuração (cotas, fontes, modelos) e a versão da legislação. Mudou a base ou a
     configuração, as entradas antigas deixam de valer;
  4. entrada com menos de `validade_dias`.
Privacidade: o texto da pergunta não é guardado (como no registro técnico do serviço); só o hash, o vetor, a
assinatura e as fontes (textos de lei e de decisões públicas). Desligado por padrão: o serviço liga com
LEXIA_CACHE_SEMANTICO=1 (scripts/servir_lexia.py).
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sqlite3
import threading
import time
import unicodedata

import numpy as np

LIMIAR = 0.95
VALIDADE_DIAS = 30
MAX_ENTRADAS = 5000
VERSAO_CACHE = 1          # mudar quando o formato guardado mudar

# Termos que mudam o regime jurídico ou o resultado; a assinatura é o conjunto dos que aparecem na pergunta.
TERMOS = {
    'domestico': r'\bdomestic|\bdiarista|\bbaba\b|\bcuidador',
    'gestante': r'\bgestant|\bgravid|\bgestacao|\bmaternidade|\bparto\b|\baborto',
    'paternidade': r'\bpaternidade|\bpai\b',
    'intermitente': r'\bintermitent',
    'aprendiz': r'\baprendiz',
    'estagio': r'\bestagi',
    'rural': r'\brural|\blavoura|\bcolheita|\bfazenda',
    'temporario': r'\btemporari',
    'terceirizado': r'\bterceiriz',
    'teletrabalho': r'\bteletrabalho|\bhome office|\bremot',
    'motorista': r'\bmotorista|\bcaminhoneir',
    'professor': r'\bprofessor',
    'bancario': r'\bbancari',          # "banco" sozinho pegaria "banco de horas"
    'adolescente': r'\bmenor de idade|\badolescent|\b1[4-7] anos',
    'deficiencia': r'\bdeficien|\bpcd\b',
    'servidor_publico': r'\bservidor publico|\bconcursad|\bestatutari|\bprefeitura',
    'pj': r'\bpj\b|\bpejotiza|\bpessoa juridica|\bmei\b',
    'avulso': r'\bavulso|\bportuari',
    'aposentado': r'\baposentad',
    'experiencia': r'\bexperiencia\b',
    'sem_justa_causa': r'\bsem justa causa',
    'justa_causa': r'(?<!sem )\bjusta causa',
    'pedido_demissao': r'\bpedi (as contas|demissao)|\bpedido de demissao|\bpedir (as contas|demissao)|\bme demiti\b',  # 'me demitir' (ser demitido) não é pedido de demissão
    'acordo': r'\bacordo\b|\bcomum acordo',
    'rescisao_indireta': r'\brescisao indireta',
    'acidente': r'\bacident',
    'doenca': r'\bdoen[cç]a|\batestado|\bafastad|\bauxilio',
    'noturno': r'\bnoturn|\bmadrugada|\bde noite',
    'insalubridade': r'\binsalubr',
    'periculosidade': r'\bpericulos',
    'processo': r'\bprocesso|\bacao\b|\baudiencia|\brecurso|\bsentenca|\bjuiz|\bexecucao|\bpenhora',
    'negacao': r'\bnao (tem|tenho|posso|pode|recebi|recebe|pagou|paga|assinou|assinada)\b',
}
_TERMOS = {k: re.compile(v) for k, v in TERMOS.items()}
# Só número com unidade ("6 horas", "2 anos", "40%"): "13º salário" e "décimo terceiro" ficam com a mesma assinatura.
NUMERO = re.compile(r'\b\d+(?:[.,]\d+)?\s*(?:%|(?:por cento|minutos?|horas?|dias?|semanas?|meses|mes|anos?)\b)')


def _sem_acento(texto):
    t = unicodedata.normalize('NFKD', texto.lower())
    return ''.join(c for c in t if not unicodedata.combining(c))


def assinatura(pergunta):
    """Termos que mudam a norma aplicável e números da pergunta, em texto canônico ('domestico|horas_extras|8 horas')."""
    t = re.sub(r'\s+', ' ', _sem_acento(pergunta))
    termos = {k for k, rx in _TERMOS.items() if rx.search(t)}
    numeros = {re.sub(r'\s+', ' ', m.group().strip()).replace(',', '.') for m in NUMERO.finditer(t)}
    return '|'.join(sorted(termos) + sorted(numeros))


def impressao(config, extras=()):
    """Hash da configuração da busca e das versões da base: entradas de outra impressão não são usadas."""
    from . import recuperacao as rc
    partes = dict(config=dataclasses.asdict(config), legislacao=rc.VERSAO_LEGISLACAO, embeddings=(rc.MODELO, rc.REVISAO),
                  reranker=rc.RERANKER, versao_cache=VERSAO_CACHE, extras=list(extras))
    return hashlib.sha256(json.dumps(partes, sort_keys=True, default=str).encode('utf-8')).hexdigest()


def _unidade_guardada(u):
    """Só o que a montagem do pedido usa (fonte_para_prompt) e a nota do reranker; sem os chunks."""
    return dict(fonte=u['fonte'], unidade=u['unidade'], texto=u.get('texto'), metadata=u.get('metadata'),
                escore=u.get('escore'), posicao_chunk=u.get('posicao_chunk'))


class CacheSemantico:
    """Guarda (vetor, assinatura, impressão) → unidades entregues pela busca, num SQLite. Seguro entre threads."""

    def __init__(self, caminho, limiar=LIMIAR, validade_dias=VALIDADE_DIAS, max_entradas=MAX_ENTRADAS, agora=time.time):
        self.limiar, self.validade, self.max_entradas, self.agora = limiar, validade_dias * 86400, max_entradas, agora
        self._trava = threading.Lock()
        self.db = sqlite3.connect(str(caminho), check_same_thread=False)
        self.db.execute('''CREATE TABLE IF NOT EXISTS entradas (
            id INTEGER PRIMARY KEY, pergunta_sha256 TEXT, impressao TEXT, assinatura TEXT, vetor BLOB,
            unidades TEXT, criada REAL, acertos INTEGER DEFAULT 0)''')
        self.db.execute('CREATE INDEX IF NOT EXISTS por_chave ON entradas (impressao, assinatura)')
        self.db.commit()

    def procurar(self, vetor, assinatura_, impressao_):
        """(unidades, info) da entrada mais parecida que passa nos 4 critérios, ou (None, info)."""
        with self._trava:
            linhas = self.db.execute('SELECT id, vetor, unidades FROM entradas WHERE impressao=? AND assinatura=? AND criada>=?',
                                     (impressao_, assinatura_, self.agora() - self.validade)).fetchall()
            if not linhas:
                return None, dict(acerto=False, similaridade=None, candidatas=0)
            matriz = np.stack([np.frombuffer(v, dtype=np.float32) for _, v, _ in linhas])
            sims = matriz @ np.asarray(vetor, dtype=np.float32)
            i = int(np.argmax(sims))
            info = dict(acerto=bool(sims[i] >= self.limiar), similaridade=round(float(sims[i]), 4), candidatas=len(linhas))
            if not info['acerto']:
                return None, info
            self.db.execute('UPDATE entradas SET acertos = acertos + 1 WHERE id=?', (linhas[i][0],))
            self.db.commit()
            return json.loads(linhas[i][2]), dict(info, entrada=linhas[i][0])

    def guardar(self, pergunta, vetor, assinatura_, impressao_, unidades):
        with self._trava:
            self.db.execute('INSERT INTO entradas (pergunta_sha256, impressao, assinatura, vetor, unidades, criada) '
                            'VALUES (?, ?, ?, ?, ?, ?)',
                            (hashlib.sha256(pergunta.encode('utf-8')).hexdigest(), impressao_, assinatura_,
                             np.asarray(vetor, dtype=np.float32).tobytes(),
                             json.dumps([_unidade_guardada(u) for u in unidades], ensure_ascii=False, default=str),
                             self.agora()))
            self.db.execute('DELETE FROM entradas WHERE criada < ?', (self.agora() - self.validade,))
            self.db.execute('DELETE FROM entradas WHERE id NOT IN (SELECT id FROM entradas ORDER BY criada DESC LIMIT ?)',
                            (self.max_entradas,))
            self.db.commit()

    def tamanho(self):
        with self._trava:
            return self.db.execute('SELECT count(*) FROM entradas').fetchone()[0]

    def limpar(self):
        with self._trava:
            self.db.execute('DELETE FROM entradas')
            self.db.commit()

    def fechar(self):
        self.db.close()


class RecuperadorComCache:
    """Fica no lugar do `Recuperador` na montagem do pedido: `buscar` consulta o cache antes do RAG. O resto (vetor,
    conexão, fechar…) passa direto ao recuperador. `ultimo`: info do cache da última busca (acerto, similaridade)."""

    def __init__(self, recuperador, cache):
        self._rec, self.cache = recuperador, cache
        self.ultimo = None

    def __getattr__(self, nome):
        return getattr(self._rec, nome)

    def buscar(self, pergunta, config=None):
        from .recuperacao import Configuracao
        config = config or Configuracao()
        inicio = time.monotonic()
        vetor = self._rec.vetor(pergunta)          # pergunta sem a expansão de sinônimos: compara o que a pessoa escreveu
        chave = (assinatura(pergunta), impressao(config))
        unidades, info = self.cache.procurar(vetor, *chave)
        if unidades is not None:
            self.ultimo = info
            return unidades, dict(segundos=time.monotonic() - inicio, cache=info, pergunta_busca=pergunta)
        entregues, diag = self._rec.buscar(pergunta, config)
        self.cache.guardar(pergunta, vetor, *chave, entregues)
        self.ultimo = info
        return entregues, dict(diag, cache=info)
