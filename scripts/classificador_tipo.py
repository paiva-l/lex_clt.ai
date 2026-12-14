"""Classificador do tipo da pergunta (processual × material): compara modelos e exporta o escolhido.

    python scripts/classificador_tipo.py [--vetores caminho.npy] [--gerar-vetores] [--exportar] [--sem-mlflow]

Dados: data/evaluation/classificador/perguntas_tipo_v1.jsonl (perguntas sintéticas escritas pela equipe, sem as
perguntas protegidas). `--vetores`: embeddings BGE-M3 das mesmas perguntas, na mesma ordem; com `--gerar-vetores`
o script os calcula (e grava nesse caminho) como a busca calcula: pergunta com os sinônimos jurídicos acrescentados
(`sinonimos.expandir`), vetor normalizado. Sem vetores, os candidatos com embeddings ficam de fora.

Validação cruzada estratificada 5 × 3. A medida principal é a da rota: com o limiar escolhido, a **precisão** das
perguntas mandadas para a rota de processo (errar a rota é pior que não rotear) e a **cobertura** (quantas das
processuais vão para ela). O limiar é o menor que dá precisão ≥ 0,95 nas previsões fora da dobra. Cada candidato
vira uma execução no MLflow (experimento `lexo-ai-tipo-pergunta`). Vence quem cobre mais com precisão ≥ 0,95; empate
de até 2 pontos fica com o mais simples. `--exportar` grava o embedding + regressão logística (`bge_lr`, o vencedor
de 2026-12-13) em data/modelos/tipo_pergunta_v1.json (src/integracao/tipo_pergunta.py).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy import sparse
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import RepeatedStratifiedKFold
from sklearn.svm import LinearSVC

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.integracao import tipo_pergunta as tp  # noqa: E402

DADOS = ROOT / 'data/evaluation/classificador/perguntas_tipo_v1.jsonl'
PALAVRAS, LETRAS = (1, 2), (3, 5)
PRECISAO_MINIMA = 0.95


def analisador(texto):
    return [t for t, n in tp._ngramas(tp.preparar(texto), PALAVRAS, LETRAS).items() for _ in range(n)]


def tfidf():
    return TfidfVectorizer(analyzer=analisador, sublinear_tf=True, norm='l2', min_df=1)


class Candidato:
    def __init__(self, nome, simplicidade, treinar_prever):
        self.nome, self.simplicidade, self.treinar_prever = nome, simplicidade, treinar_prever


def _lr():
    return LogisticRegression(C=4.0, max_iter=2000, class_weight='balanced')


# Linha de base sem aprendizado de máquina: palavras de processo na pergunta. Mostra o que uma regra fixa faria.
_PALAVRAS_DE_PROCESSO = re.compile(
    r'\b(prazo|recurs|recorr|audienci|juiz|sentenc|despach|petic|processo|acao|advogad|custas|execuc|penhor|perit|'
    r'pericia|testemunh|embargo|intima|citac|vara|tribunal|reclamac|julgament|acordao|preposto|revelia)')


def regra_palavras(textos, vetores, y, treino, teste):
    return np.array([1.0 if _PALAVRAS_DE_PROCESSO.search(tp.sem_acento(textos[i])) else 0.0 for i in teste])


def tfidf_lr(textos, vetores, y, treino, teste):
    v = tfidf()
    x = v.fit_transform([textos[i] for i in treino])
    m = _lr().fit(x, y[treino])
    return m.predict_proba(v.transform([textos[i] for i in teste]))[:, 1]


def tfidf_svm(textos, vetores, y, treino, teste):
    v = tfidf()
    x = v.fit_transform([textos[i] for i in treino])
    m = CalibratedClassifierCV(LinearSVC(C=0.5, class_weight='balanced'), method='sigmoid', cv=3).fit(x, y[treino])
    return m.predict_proba(v.transform([textos[i] for i in teste]))[:, 1]


def tfidf_lr_e_svm(textos, vetores, y, treino, teste):
    """Só roteia quando os dois concordam: a probabilidade é a menor das duas."""
    return np.minimum(tfidf_lr(textos, vetores, y, treino, teste), tfidf_svm(textos, vetores, y, treino, teste))


def bge_lr(textos, vetores, y, treino, teste):
    m = _lr().fit(vetores[treino], y[treino])
    return m.predict_proba(vetores[teste])[:, 1]


def _hibrido(textos, vetores, treino, teste):
    v = tfidf()
    xt = v.fit_transform([textos[i] for i in treino])
    xs = v.transform([textos[i] for i in teste])
    return (sparse.hstack([xt, sparse.csr_matrix(vetores[treino])]).tocsr(),
            sparse.hstack([xs, sparse.csr_matrix(vetores[teste])]).tocsr())


def hibrido_lr(textos, vetores, y, treino, teste):
    xt, xs = _hibrido(textos, vetores, treino, teste)
    return _lr().fit(xt, y[treino]).predict_proba(xs)[:, 1]


def hibrido_xgboost(textos, vetores, y, treino, teste):
    from xgboost import XGBClassifier
    xt, xs = _hibrido(textos, vetores, treino, teste)
    m = XGBClassifier(n_estimators=300, max_depth=4, learning_rate=0.08, subsample=0.9, colsample_bytree=0.5,
                      eval_metric='logloss', n_jobs=4, random_state=0)
    return m.fit(xt, y[treino]).predict_proba(xs)[:, 1]


def rota(prob, y):
    """Limiar (menor com precisão ≥ PRECISAO_MINIMA), precisão e cobertura nele."""
    for limiar in np.round(np.arange(0.50, 0.991, 0.01), 2):
        rotas = prob >= limiar
        if rotas.sum() == 0:
            break
        precisao = float(y[rotas].mean())
        if precisao >= PRECISAO_MINIMA:
            return float(limiar), precisao, float(rotas[y == 1].mean())
    return None, None, 0.0


def avaliar(candidato, textos, vetores, y, repeticoes=3):
    prob = np.zeros((repeticoes, len(y)))
    rkf = RepeatedStratifiedKFold(n_splits=5, n_repeats=repeticoes, random_state=13)
    for i, (treino, teste) in enumerate(rkf.split(textos, y)):
        prob[i // 5, teste] = candidato.treinar_prever(textos, vetores, y, treino, teste)
    media = prob.mean(axis=0)
    limiar, precisao, cobertura = rota(media, y)
    acuracia = float(((prob >= 0.5) == y).mean())
    # Métricas da decisão que o serviço toma: rotear (processual) quando a probabilidade passa do limiar. Sem limiar
    # que dê a precisão mínima, o candidato não roteia nada (recall 0).
    decisao = media >= limiar if limiar is not None else np.zeros(len(y), dtype=bool)
    return dict(acuracia=round(acuracia, 3), auc=round(float(roc_auc_score(y, media)), 3),
                limiar=limiar, precisao_rota=None if precisao is None else round(precisao, 3),
                cobertura_rota=round(cobertura, 3),
                acuracia_rota=round(float((decisao == y).mean()), 3),
                precisao_processual=round(float(precision_score(y, decisao, zero_division=0)), 3),
                recall_processual=round(float(recall_score(y, decisao, zero_division=0)), 3),
                f1_processual=round(float(f1_score(y, decisao, zero_division=0)), 3),
                f1_macro=round(float(f1_score(y, decisao, average='macro', zero_division=0)), 3),
                rotas_erradas=int((decisao & (y == 0)).sum()),
                precisao_05=round(float(precision_score(y, media >= 0.5, zero_division=0)), 3),
                recall_05=round(float(recall_score(y, media >= 0.5, zero_division=0)), 3),
                f1_05=round(float(f1_score(y, media >= 0.5, zero_division=0)), 3)), media


def inferencia_ms(candidato, textos, vetores, y, rodadas=3):
    """Tempo de inferência por pergunta, em lote, sem o treino: (treinar e prever todas − treinar e prever uma) / (n − 1).
    Não conta o embedding: no serviço, o vetor já vem da busca."""
    todos, n = np.arange(len(y)), len(y)
    tempos = []
    for _ in range(rodadas):
        t = time.perf_counter(); candidato.treinar_prever(textos, vetores, y, todos, todos); t_todas = time.perf_counter() - t
        t = time.perf_counter(); candidato.treinar_prever(textos, vetores, y, todos, todos[:1]); t_uma = time.perf_counter() - t
        tempos.append(max(t_todas - t_uma, 0.0) / (n - 1) * 1000)
    return round(float(np.median(tempos)), 3)


def exportar(vetores, y, limiar, destino):
    from src.integracao.recuperacao import MODELO, REVISAO
    m = _lr().fit(vetores, y)
    dados = dict(versao='tipo-pergunta-v1', modelo='bge_lr', encoder=f'{MODELO}@{REVISAO}', limiar=limiar,
                 treinado_com=DADOS.relative_to(ROOT).as_posix(), perguntas=len(y), processuais=int(y.sum()),
                 pesos=[round(float(c), 7) for c in m.coef_[0]], intercepto=round(float(m.intercept_[0]), 7))
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(dados, ensure_ascii=False) + '\n', encoding='utf-8')
    # O classificador do serviço (sem scikit-learn) tem de dar a mesma probabilidade
    servico = tp.Classificador(dados)
    referencia = m.predict_proba(vetores)[:, 1]
    diferenca = max(abs(servico.probabilidade(v) - r) for v, r in zip(vetores, referencia))
    assert diferenca < 1e-4, f'classificador do serviço difere do treinado: {diferenca}'
    return dados


def gerar_vetores(textos, destino):
    from sentence_transformers import SentenceTransformer
    from src.integracao.recuperacao import MODELO, REVISAO
    from src.integracao.sinonimos import expandir
    encoder = SentenceTransformer(MODELO, revision=REVISAO, device='cpu', local_files_only=True)
    vetores = encoder.encode([expandir(t) for t in textos], normalize_embeddings=True, convert_to_numpy=True,
                             show_progress_bar=False, batch_size=16).astype(np.float32)
    np.save(destino, vetores)
    return vetores


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vetores')
    ap.add_argument('--gerar-vetores', action='store_true')
    ap.add_argument('--exportar', action='store_true')
    ap.add_argument('--sem-mlflow', action='store_true')
    ap.add_argument('--saida', help='grava as métricas de todos os candidatos neste JSON')
    args = ap.parse_args()
    linhas = [json.loads(l) for l in DADOS.read_text(encoding='utf-8').splitlines() if l.strip()]
    textos = [l['pergunta'] for l in linhas]
    y = np.array([l['tipo'] == 'processual' for l in linhas], dtype=int)
    if args.gerar_vetores:
        vetores = gerar_vetores(textos, args.vetores)
    else:
        vetores = np.load(args.vetores) if args.vetores else None
    candidatos = [Candidato('regra_palavras', 0, regra_palavras), Candidato('tfidf_lr', 1, tfidf_lr), Candidato('tfidf_svm', 2, tfidf_svm),
                  Candidato('tfidf_lr_e_svm', 3, tfidf_lr_e_svm)]
    if vetores is not None:
        assert len(vetores) == len(y)
        candidatos += [Candidato('bge_lr', 2, bge_lr), Candidato('hibrido_lr', 4, hibrido_lr),
                       Candidato('hibrido_xgboost', 5, hibrido_xgboost)]
    if not args.sem_mlflow:
        from src.integracao.mlflow_lexia import URI_PADRAO
        import mlflow
        mlflow.set_tracking_uri(URI_PADRAO)
        mlflow.set_experiment('lexo-ai-tipo-pergunta')
    resultados = {}
    for c in candidatos:
        inicio = time.monotonic()
        r, _ = avaliar(c, textos, vetores, y)
        r['segundos_cv'] = round(time.monotonic() - inicio, 1)
        r['inferencia_ms'] = inferencia_ms(c, textos, vetores, y)
        resultados[c.nome] = r
        print(f'{c.nome:18} {r}', flush=True)
        if not args.sem_mlflow:
            with mlflow.start_run(run_name=c.nome):
                mlflow.log_params(dict(candidato=c.nome, dados=DADOS.name, perguntas=len(y),
                                       processuais=int(y.sum()), precisao_minima=PRECISAO_MINIMA))
                mlflow.log_metrics({k: v for k, v in r.items() if isinstance(v, (int, float)) and v is not None})
    simplicidade = {c.nome: c.simplicidade for c in candidatos}
    if args.saida:
        Path(args.saida).parent.mkdir(parents=True, exist_ok=True)
        Path(args.saida).write_text(json.dumps(dict(dados=DADOS.relative_to(ROOT).as_posix(), perguntas=len(y),
                                                    processuais=int(y.sum()), precisao_minima=PRECISAO_MINIMA,
                                                    candidatos=resultados), ensure_ascii=False, indent=1) + '\n',
                                    encoding='utf-8')
    aprendidos = {n: r for n, r in resultados.items() if n != 'regra_palavras'}     # a regra é só a linha de base
    melhor = max(r['cobertura_rota'] for r in aprendidos.values())
    vencedor = min((n for n, r in aprendidos.items() if r['cobertura_rota'] >= melhor - 0.02), key=simplicidade.get)
    print(f'vencedor: {vencedor} (melhor cobertura {melhor}; empate de até 2 pontos fica com o mais simples)')
    if args.exportar:
        if vencedor != 'bge_lr':
            raise SystemExit(f'o vencedor é {vencedor}; a exportação cobre só o bge_lr (o serviço lê esse formato)')
        dados = exportar(vetores, y, resultados['bge_lr']['limiar'], tp.MODELO)
        print(f"exportado: {tp.MODELO.relative_to(ROOT)} (limiar {dados['limiar']}, {len(dados['pesos'])} pesos)")


if __name__ == '__main__':
    main()
