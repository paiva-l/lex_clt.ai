"""MLflow no lex_clt.ai: registro das versões do motor e histórico comparável das avaliações (docs/mlflow.md).

Duas partes, tudo local e gratuito (banco `mlflow.db` e artefatos em `mlruns/`, os dois fora do Git):

  Registro de modelos  cada versão congelada (src/integracao/versao_congelada*.json) vira uma versão do modelo
                       `lexo-ai-motor`, com o arquivo congelado como artefato. Os apelidos seguem o ciclo da equipe
                       (femathrl0/Lexai, decisão 0018): `candidato` → `aprovado` → `em-uso`, e `anterior` guarda a
                       versão que saiu de uso, para voltar atrás.
  Avaliações           cada medição vira uma execução no experimento `lexo-ai-avaliacao`, com o commit, o hash do
                       arquivo de origem, a versão do motor e só as contagens numéricas.

O que NUNCA entra (LGPD e as 111 perguntas protegidas): texto de pergunta, resposta, documento, nome, CPF, e-mail.
`conferir` recusa chaves com esses nomes e textos longos, antes de qualquer gravação.

O serviço não depende do MLflow: a versão que ele carrega continua sendo a de `versao_congelada.json`. Com
LEXIA_MLFLOW_URI definida, ele só avisa na partida se o apelido `em-uso` aponta para outra versão.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
URI_PADRAO = f"sqlite:///{(ROOT / 'mlflow.db').as_posix()}"
ARTEFATOS_PADRAO = (ROOT / 'mlruns').as_uri()
MODELO = 'lexo-ai-motor'
EXPERIMENTO_VERSOES = 'lexo-ai-versoes'
EXPERIMENTO_AVALIACAO = 'lexo-ai-avaliacao'
APELIDOS = ('candidato', 'aprovado', 'em-uso', 'anterior')
VERSOES = (ROOT / 'src/integracao/versao_congelada_v3_5.json', ROOT / 'src/integracao/versao_congelada.json')

CAMPOS_PROIBIDOS = re.compile(r'(pergunta|resposta|texto|documento|mensagem|nome|cpf|e-?mail|contato|telefone|'
                              r'endereco|prompt_texto|conteudo)', re.I)
PERMITIDOS = re.compile(r'(_id|_sha256|_ids|perguntas|respostas_total)$', re.I)   # ids, hashes e contagens
MAX_TEXTO = 250


class DadoProibido(ValueError):
    """Tentativa de gravar no MLflow algo que pode ser texto pessoal ou de pergunta protegida."""


def uri() -> str:
    return os.environ.get('LEXIA_MLFLOW_URI') or URI_PADRAO


def conferir(campos: dict, onde: str) -> dict:
    """Recusa texto com nome de texto livre e texto longo. Números (métricas) passam: não carregam texto."""
    for chave, valor in campos.items():
        if isinstance(valor, (int, float)) and not isinstance(valor, bool):
            continue
        if CAMPOS_PROIBIDOS.search(chave) and not PERMITIDOS.search(chave):
            raise DadoProibido(f'{onde}: o campo "{chave}" pode ter texto pessoal ou de pergunta; não vai ao MLflow')
        if isinstance(valor, str) and len(valor) > MAX_TEXTO:
            raise DadoProibido(f'{onde}: o valor de "{chave}" tem {len(valor)} caracteres; só vão números, ids e '
                               f'hashes (até {MAX_TEXTO})')
    return campos


def numeros(d: dict, prefixo: str = '', pular=('itens', 'normas')) -> dict:
    """Folhas numéricas de um dicionário aninhado, com a chave em pontos. Listas e textos ficam de fora."""
    saida = {}
    for k, v in d.items():
        if k in pular:
            continue
        chave = re.sub(r'[^0-9A-Za-z_.\-/ ]', '_', f'{prefixo}{k}')
        if isinstance(v, bool):
            saida[chave] = float(v)
        elif isinstance(v, (int, float)):
            saida[chave] = float(v)
        elif isinstance(v, dict):
            saida.update(numeros(v, f'{chave}.', pular))
    return saida


def sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def commit() -> str:
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True,
                              timeout=10).stdout.strip() or 'desconhecido'
    except Exception:
        return 'desconhecido'


class LexiaMLflow:
    def __init__(self, uri_rastreio: str | None = None, artefatos: str | None = None):
        import mlflow
        from mlflow import MlflowClient
        self.mlflow = mlflow
        self.uri = uri_rastreio or uri()
        mlflow.set_tracking_uri(self.uri)
        mlflow.set_registry_uri(self.uri)
        self.artefatos = artefatos or os.environ.get('LEXIA_MLFLOW_ARTEFATOS') or ARTEFATOS_PADRAO
        self.cliente = MlflowClient(tracking_uri=self.uri, registry_uri=self.uri)

    def _experimento(self, nome: str) -> str:
        exp = self.cliente.get_experiment_by_name(nome)
        if exp is not None:
            return exp.experiment_id
        return self.cliente.create_experiment(nome, artifact_location=f'{self.artefatos}/{nome}')

    # ---------- registro de modelos ----------
    def versao_registrada(self, versao: str):
        for mv in self.cliente.search_model_versions(f"name='{MODELO}'"):
            if mv.tags.get('versao_lexia') == versao:
                return mv
        return None

    def registrar_versao(self, arquivo: Path, apelido: str | None = None):
        """Uma versão congelada → uma versão de `lexo-ai-motor`. Repetir não duplica (procura pela tag)."""
        dados = json.loads(arquivo.read_text(encoding='utf-8'))
        versao = dados['versao']
        existente = self.versao_registrada(versao)
        if existente is None:
            params = conferir({'versao': versao, 'data': dados.get('data', ''), 'modelo': dados.get('modelo', ''),
                               'anterior': str(dados.get('anterior') or ''), 'arquivo': arquivo.name,
                               'arquivo_sha256': sha256(arquivo), 'commit': commit(),
                               'pecas': ','.join(sorted(dados.get('pecas') or {}))[:MAX_TEXTO]}, arquivo.name)
            metricas = conferir(numeros(dados.get('medicao') or {}), arquivo.name)
            with self.mlflow.start_run(experiment_id=self._experimento(EXPERIMENTO_VERSOES),
                                       run_name=f'motor-{versao}') as run:
                self.mlflow.log_params(params)
                if metricas:
                    self.mlflow.log_metrics(metricas)
                self.mlflow.log_artifact(str(arquivo), artifact_path='versao_congelada')
            try:
                self.cliente.create_registered_model(MODELO, description='Motor da Lexo.AI: configuração congelada '
                                                                         '(prompts, busca, validador, modelo).')
            except Exception:
                pass                                   # já existe
            existente = self.cliente.create_model_version(
                MODELO, source=f'runs:/{run.info.run_id}/versao_congelada', run_id=run.info.run_id,
                tags={'versao_lexia': versao, 'data': dados.get('data', ''), 'arquivo_sha256': params['arquivo_sha256']},
                description=(dados.get('descricao') or '')[:MAX_TEXTO])
        if apelido:
            self.apelidar(versao, apelido)
        return existente

    def apelidos(self) -> dict:
        """apelido → versão do LexIA (v3.6…) e número da versão no registro."""
        saida = {}
        for apelido in APELIDOS:
            try:
                mv = self.cliente.get_model_version_by_alias(MODELO, apelido)
            except Exception:
                continue
            saida[apelido] = (mv.tags.get('versao_lexia'), mv.version)
        return saida

    def apelidar(self, versao: str, apelido: str):
        if apelido not in APELIDOS:
            raise ValueError(f'apelido "{apelido}" não existe; use um de {", ".join(APELIDOS)}')
        mv = self.versao_registrada(versao)
        if mv is None:
            raise ValueError(f'a versão {versao} não está registrada; registre antes')
        self.cliente.set_registered_model_alias(MODELO, apelido, mv.version)
        return mv

    def promover(self, versao: str):
        """Põe a versão em uso: a que estava em uso vira `anterior`. Só promove versão `aprovado` ou já em uso."""
        atuais = self.apelidos()
        if atuais.get('aprovado', (None,))[0] != versao and atuais.get('em-uso', (None,))[0] != versao:
            raise ValueError(f'a versão {versao} não está "aprovado"; aprove antes (apelido aprovado)')
        em_uso = atuais.get('em-uso', (None,))[0]
        if em_uso and em_uso != versao:
            self.apelidar(em_uso, 'anterior')
        self.apelidar(versao, 'em-uso')
        if atuais.get('aprovado', (None,))[0] == versao:
            self.cliente.delete_registered_model_alias(MODELO, 'aprovado')
        return self.apelidos()

    def reverter(self, versao: str):
        """Desfaz uma promoção que falhou no teste de fumaça: `anterior` volta a `em-uso`.

        Só age se `versao` for a que está em uso (quem promoveu é quem reverte); senão não mexe em nada."""
        atuais = self.apelidos()
        if atuais.get('em-uso', (None,))[0] != versao:
            return atuais
        anterior = atuais.get('anterior', (None,))[0]
        if not anterior:
            raise ValueError('não há versão "anterior" para voltar')
        self.apelidar(anterior, 'em-uso')
        self.cliente.delete_registered_model_alias(MODELO, 'anterior')
        self.apelidar(versao, 'candidato')
        return self.apelidos()

    def idade_em_uso(self, agora_ms: int | None = None) -> float | None:
        """Dias desde que a versão em uso foi registrada (None sem `em-uso`)."""
        import time
        try:
            mv = self.cliente.get_model_version_by_alias(MODELO, 'em-uso')
        except Exception:
            return None
        agora_ms = agora_ms if agora_ms is not None else int(time.time() * 1000)
        return round((agora_ms - int(mv.creation_timestamp)) / 86_400_000, 1)

    # ---------- avaliações ----------
    def registrar_avaliacao(self, nome: str, arquivo: Path, versao_motor: str, conjunto: str,
                            metricas: dict | None = None, artefato: bool = True):
        """Uma medição → uma execução em `lexo-ai-avaliacao`. Repetir o mesmo arquivo não duplica (hash na tag)."""
        hash_arquivo = sha256(arquivo)
        exp = self._experimento(EXPERIMENTO_AVALIACAO)
        ja = self.cliente.search_runs([exp], f"tags.arquivo_sha256 = '{hash_arquivo}' and tags.nome = '{nome}'")
        if ja:
            return ja[0]
        if metricas is None:
            metricas = numeros(json.loads(arquivo.read_text(encoding='utf-8')))
        metricas = conferir(metricas, nome)
        params = conferir({'versao_motor': versao_motor, 'conjunto': conjunto, 'arquivo': arquivo.as_posix()[-MAX_TEXTO:],
                           'commit': commit()}, nome)
        with self.mlflow.start_run(experiment_id=exp, run_name=nome,
                                   tags={'nome': nome, 'arquivo_sha256': hash_arquivo}) as run:
            self.mlflow.log_params(params)
            self.mlflow.log_metrics(metricas)
            if artefato:
                self.mlflow.log_artifact(str(arquivo), artifact_path='origem')
        return self.cliente.get_run(run.info.run_id)


# Medições já feitas que só têm contagens, ids e hashes (conferido em 2026-12-12). Um relatório novo entra aqui
# só depois de conferir que não tem texto de pergunta: os CSV de comparação e do juiz TÊM, e por isso não entram.
AVALIACOES = (
    dict(nome='reforco-busca', arquivo='reports/integracao/reforco/medicao.json', versao_motor='agentes-v1',
         conjunto='curadoria_111+externo_01'),
    dict(nome='perguntas-novas-v3.6', arquivo='reports/integracao/perguntas_novas/metricas_v3_6.json',
         versao_motor='v3.6', conjunto='perguntas_novas_99'),
    dict(nome='geracao-kernel-v3', arquivo='reports/integracao/geracao/resumo_kernel.json', versao_motor='v3',
         conjunto='curadoria_111'),
)


def importar_historico(lm: LexiaMLflow) -> dict:
    """Versões congeladas (v3.5 anterior, v3.6 em uso) e as medições de AVALIACOES."""
    v35, v36 = VERSOES
    lm.registrar_versao(v35)
    lm.registrar_versao(v36)
    atuais = lm.apelidos()
    if 'em-uso' not in atuais:
        lm.apelidar('v3.6', 'em-uso')
        lm.apelidar('v3.5', 'anterior')
    for a in AVALIACOES:
        caminho = ROOT / a['arquivo']
        if caminho.exists():
            lm.registrar_avaliacao(a['nome'], caminho, a['versao_motor'], a['conjunto'])
    return lm.apelidos()


def mesma_versao(registrada: str | None, carregada: str | None) -> bool | None:
    """`agentes-v1@1a2b3c4d` (candidato do Airflow, com o hash dos prompts) conta como `agentes-v1`."""
    if not registrada or not carregada:
        return None
    return registrada.split('@')[0] == carregada.split('@')[0]


def conferir_em_uso(versao_carregada: str) -> str | None:
    """Aviso para a partida do serviço, se LEXIA_MLFLOW_URI estiver definida e `em-uso` divergir. Nunca falha."""
    if not os.environ.get('LEXIA_MLFLOW_URI'):
        return None
    try:
        em_uso = LexiaMLflow().apelidos().get('em-uso', (None,))[0]
    except Exception as erro:
        return f'MLflow: não deu para ler o apelido em-uso ({type(erro).__name__})'
    if em_uso and mesma_versao(em_uso, versao_carregada) is False:
        return f'MLflow: o apelido em-uso aponta para {em_uso}, mas o serviço carregou {versao_carregada}'
    return f'MLflow: em-uso = {em_uso or "(nenhum)"}'
