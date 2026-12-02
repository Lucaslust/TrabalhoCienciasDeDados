"""
Sprint 4 - Comitês homogêneos e heterogêneos (Microdados IDD 2023).

Protocolo (o mesmo da Sprint 3, Seção 3.3 do relatório):
  1. Seleção de hiperparâmetros: cada configuração é treinada no treino e
     avaliada na validação; escolhe-se a de menor RMSE.
  2. Validação cruzada de 5 partições no treino com a configuração escolhida.
     As MESMAS 5 partições são usadas para todos os modelos, o que permite
     avaliar votação e stacking sobre as previsões fora da partição (OOF).
  3. Avaliação final: retreino em treino+validação e avaliação única no teste.

Uso:
    python src/sprint4_comites.py                      # dados reais
    python src/sprint4_comites.py --dados arquivo.txt  # outro caminho (.txt ou .zip)
    python src/sprint4_comites.py --rapido 20000       # teste rápido com amostra

As previsões de cada modelo ficam em outputs/sprint4/cache/, de modo que uma
execução interrompida pode ser retomada sem refazer o que já terminou.
"""

import argparse
import json
import time
import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import nnls
from sklearn.base import clone
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import (BaggingRegressor, HistGradientBoostingRegressor,
                              RandomForestRegressor)
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import KFold
from sklearn.neighbors import KNeighborsRegressor
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import Pipeline
from sklearn.tree import DecisionTreeRegressor

import preprocessamento as pp

warnings.filterwarnings("ignore", category=UserWarning)
SEED = pp.SEED
OUT = pp.BASE_DIR / "outputs" / "sprint4"
CACHE = OUT / "cache"


# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------
def metricas(y, p):
    return {"RMSE": float(np.sqrt(mean_squared_error(y, p))),
            "MAE": float(mean_absolute_error(y, p)),
            "R2": float(r2_score(y, p))}


def rmse(y, p):
    return float(np.sqrt(mean_squared_error(y, p)))


def pipe(modelo):
    return Pipeline([("prep", pp.criar_preprocessador()), ("modelo", modelo)])


def ajustar(modelo, X, y):
    t0 = time.perf_counter()
    m = pipe(clone(modelo)).fit(X, y)
    return m, time.perf_counter() - t0


def prever(m, X):
    t0 = time.perf_counter()
    p = m.predict(X)
    return p, time.perf_counter() - t0


def oof(modelo, X, y, folds):
    """Previsões fora da partição (cada registro previsto por um modelo que não o viu)."""
    p = np.zeros(len(y))
    t_fit = 0.0
    for tr, te in folds:
        m, t = ajustar(modelo, X.iloc[tr], y[tr])
        p[te] = m.predict(X.iloc[te])
        t_fit += t
    return p, t_fit


def cv_resumo(y, p_oof, folds):
    r = [rmse(y[te], p_oof[te]) for _, te in folds]
    r2 = [r2_score(y[te], p_oof[te]) for _, te in folds]
    return {"RMSE_cv": float(np.mean(r)), "RMSE_cv_dp": float(np.std(r, ddof=1)),
            "R2_cv": float(np.mean(r2)), "R2_cv_dp": float(np.std(r2, ddof=1))}


# ----------------------------------------------------------------------------
# Definição dos modelos
# ----------------------------------------------------------------------------
def mlp_base(seed=SEED):
    return MLPRegressor(hidden_layer_sizes=(128, 64), alpha=1e-4, activation="relu",
                        solver="adam", learning_rate_init=1e-3, batch_size=256,
                        max_iter=200, early_stopping=True, validation_fraction=0.1,
                        n_iter_no_change=10, random_state=seed)


def individuais():
    """Configurações escolhidas na Sprint 3 (Tabela 4)."""
    return {
        "Baseline (média)": DummyRegressor(strategy="mean"),
        "Regressão Linear": LinearRegression(),
        "Árvore de Decisão": DecisionTreeRegressor(max_depth=15, min_samples_leaf=100,
                                                   random_state=SEED),
        "kNN": KNeighborsRegressor(n_neighbors=50, weights="distance", n_jobs=-1),
        "MLP": mlp_base(),
    }


def homogeneos(n_bag, n_rf, n_bag_mlp):
    """Comitê -> (modelo-base de comparação, grade de configurações)."""
    grades = {}

    grades["Bagging (Regressão Linear)"] = ("Regressão Linear", [
        ({"n_estimators": n_bag},
         BaggingRegressor(LinearRegression(), n_estimators=n_bag,
                          random_state=SEED, n_jobs=-1)),
    ])

    grades["Bagging (Árvore)"] = ("Árvore de Decisão", [
        ({"n_estimators": n_bag, "min_samples_leaf": leaf},
         BaggingRegressor(DecisionTreeRegressor(min_samples_leaf=leaf, random_state=SEED),
                          n_estimators=n_bag, random_state=SEED, n_jobs=-1))
        for leaf in (5, 20, 100)
    ])

    grades["Random Forest"] = ("Árvore de Decisão", [
        ({"n_estimators": n_rf, "max_features": mf, "min_samples_leaf": leaf},
         RandomForestRegressor(n_estimators=n_rf, max_features=mf, min_samples_leaf=leaf,
                               random_state=SEED, n_jobs=-1))
        for mf in (0.33, 0.5) for leaf in (5, 20)
    ])

    grades["Gradient Boosting (HGB)"] = ("Árvore de Decisão", [
        ({"learning_rate": lr, "max_leaf_nodes": nl, "max_iter": 1000},
         HistGradientBoostingRegressor(learning_rate=lr, max_leaf_nodes=nl, max_iter=1000,
                                       early_stopping=True, validation_fraction=0.1,
                                       n_iter_no_change=20, random_state=SEED))
        for lr in (0.05, 0.1) for nl in (31, 63)
    ])

    grades["Bagging (MLP)"] = ("MLP", [
        ({"n_estimators": n_bag_mlp},
         BaggingRegressor(mlp_base(), n_estimators=n_bag_mlp, random_state=SEED, n_jobs=-1)),
    ])
    return grades


# ----------------------------------------------------------------------------
# Execução de um modelo com cache
# ----------------------------------------------------------------------------
class Executor:
    def __init__(self, dados, folds_tr, folds_tv, usar_cache=True):
        (self.X_tr, self.y_tr, self.X_va, self.y_va, self.X_te, self.y_te) = dados
        self.X_tv = pd.concat([self.X_tr, self.X_va], ignore_index=True)
        self.y_tv = np.concatenate([self.y_tr, self.y_va])
        self.folds_tr, self.folds_tv = folds_tr, folds_tv
        self.usar_cache = usar_cache
        self.modelos_treino = {}   # modelos ajustados no treino (para curvas)

    def _cache(self, nome):
        return CACHE / (nome.replace(" ", "_").replace("(", "").replace(")", "") + ".npz")

    def rodar(self, nome, modelo, oof_tv=False, guardar_modelo=False):
        arq = self._cache(nome)
        if self.usar_cache and arq.exists():
            d = dict(np.load(arq, allow_pickle=True))
            if not oof_tv or "oof_tv" in d:
                print(f"  [cache] {nome}")
                if guardar_modelo:   # só reajusta no treino para as curvas de tamanho
                    self.modelos_treino[nome] = ajustar(modelo, self.X_tr, self.y_tr)[0]
                return {k: (v.item() if v.ndim == 0 else v) for k, v in d.items()}

        print(f"  {nome}: validação...", flush=True)
        m_tr, t_tr = ajustar(modelo, self.X_tr, self.y_tr)
        p_va, _ = prever(m_tr, self.X_va)
        if guardar_modelo:
            self.modelos_treino[nome] = m_tr

        print(f"  {nome}: validação cruzada (5 partições)...", flush=True)
        p_oof, _ = oof(modelo, self.X_tr, self.y_tr, self.folds_tr)

        print(f"  {nome}: treino final + teste...", flush=True)
        m_tv, t_fit = ajustar(modelo, self.X_tv, self.y_tv)
        p_te, t_pred = prever(m_tv, self.X_te)

        r = {"pred_va": p_va, "oof_tr": p_oof, "pred_te": p_te,
             "t_fit": t_fit, "t_pred": t_pred, "t_fit_treino": t_tr}
        modelo_final = m_tv.named_steps["modelo"]
        if hasattr(modelo_final, "n_iter_"):
            r["n_iter"] = int(modelo_final.n_iter_)
        if oof_tv:
            print(f"  {nome}: previsões OOF em treino+validação (para stacking)...", flush=True)
            r["oof_tv"], r["t_oof_tv"] = oof(modelo, self.X_tv, self.y_tv, self.folds_tv)
        np.savez(arq, **r)
        return r

    def selecionar(self, nome, grade):
        """Passo 1 do protocolo: escolhe a configuração de menor RMSE na validação."""
        linhas = []
        for params, modelo in grade:
            if len(grade) == 1:
                linhas.append({"comite": nome, **params, "RMSE_val": np.nan})
                return modelo, params, linhas
            m, t = ajustar(modelo, self.X_tr, self.y_tr)
            r = rmse(self.y_va, m.predict(self.X_va))
            print(f"    {params} -> RMSE val = {r:.3f} ({t:.0f} s)", flush=True)
            linhas.append({"comite": nome, **params, "RMSE_val": r, "tempo_s": t})
        melhor = int(np.nanargmin([l["RMSE_val"] for l in linhas]))
        return grade[melhor][1], grade[melhor][0], linhas


# ----------------------------------------------------------------------------
# Comitês heterogêneos (combinação das previsões já calculadas)
# ----------------------------------------------------------------------------
def pesos_nnls(P, y):
    """Pesos >= 0 que minimizam o erro quadrático, normalizados para somar 1."""
    w, _ = nnls(P, y)
    return w / w.sum() if w.sum() > 0 else np.full(P.shape[1], 1 / P.shape[1])


def heterogeneo(tipo, bases, R, ex):
    P_va = np.column_stack([R[b]["pred_va"] for b in bases])
    P_oof = np.column_stack([R[b]["oof_tr"] for b in bases])
    P_te = np.column_stack([R[b]["pred_te"] for b in bases])
    t_fit = sum(R[b]["t_fit"] for b in bases)
    t_pred = sum(R[b]["t_pred"] for b in bases)
    info = {}

    if tipo == "simples":
        w = np.full(len(bases), 1 / len(bases))
        p_va, p_oof, p_te = P_va @ w, P_oof @ w, P_te @ w
        info["pesos"] = dict(zip(bases, w.round(4).tolist()))

    elif tipo == "ponderada":
        w = pesos_nnls(P_va, ex.y_va)           # pesos aprendidos só na validação
        p_va, p_oof, p_te = P_va @ w, P_oof @ w, P_te @ w
        info["pesos"] = dict(zip(bases, w.round(4).tolist()))

    elif tipo == "stacking":
        # meta-modelo treinado nas previsões OOF (nível 1) do conjunto de ajuste
        meta = LinearRegression().fit(P_oof, ex.y_tr)
        p_va = meta.predict(P_va)
        p_oof = np.zeros(len(ex.y_tr))
        for tr, te in ex.folds_tr:
            p_oof[te] = LinearRegression().fit(P_oof[tr], ex.y_tr[tr]).predict(P_oof[te])
        P_oof_tv = np.column_stack([R[b]["oof_tv"] for b in bases])
        t0 = time.perf_counter()
        meta_tv = LinearRegression().fit(P_oof_tv, ex.y_tv)
        t_fit += sum(R[b]["t_oof_tv"] for b in bases) + time.perf_counter() - t0
        p_te = meta_tv.predict(P_te)
        info["pesos"] = dict(zip(bases, meta_tv.coef_.round(4).tolist()))
        info["intercepto"] = round(float(meta_tv.intercept_), 4)

    return {"pred_va": p_va, "oof_tr": p_oof, "pred_te": p_te,
            "t_fit": t_fit, "t_pred": t_pred}, info


def decomposicao_ambiguidade(P, y):
    """Krogh & Vedelsby (1995): EQM(média) = EQM médio individual - ambiguidade."""
    f_bar = P.mean(axis=1)
    erro_ind = float(np.mean([(P[:, j] - y) ** 2 for j in range(P.shape[1])]))
    ambig = float(np.mean((P - f_bar[:, None]) ** 2))
    return {"EQM_medio_individual": erro_ind, "ambiguidade": ambig,
            "EQM_comite": float(np.mean((f_bar - y) ** 2))}


# ----------------------------------------------------------------------------
# Figuras e tabelas
# ----------------------------------------------------------------------------
CORES = {"Individual": "#8c8c8c", "Homogêneo": "#2a6fdb", "Heterogêneo": "#e07a1f"}


def fig_rmse(tab):
    t = tab[tab["Modelo"] != "Baseline (média)"].sort_values("RMSE", ascending=False)
    fig, ax = plt.subplots(figsize=(8, 0.38 * len(t) + 1.2))
    ax.barh(t["Modelo"], t["RMSE"], color=[CORES[g] for g in t["Grupo"]])
    for y_, v in enumerate(t["RMSE"]):
        ax.text(v + 0.01, y_, f"{v:.2f}", va="center", fontsize=8)
    lo = t["RMSE"].min() - 0.3
    ax.set_xlim(lo, t["RMSE"].max() + 0.15)
    ax.set_xlabel("RMSE no teste (pontos)")
    for g, c in CORES.items():
        ax.bar(0, 0, color=c, label=g)
    ax.legend(loc="upper right", frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_rmse_todos.png", dpi=200)
    plt.close(fig)


def fig_custo(tab):
    t = tab[tab["Modelo"] != "Baseline (média)"]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for g, c in CORES.items():
        s = t[t["Grupo"] == g]
        ax.scatter(s["Treino (s)"], s["RMSE"], color=c, label=g, s=36, zorder=3)
    curto = {"Regressão Linear": "RL", "Árvore de Decisão": "Árvore", "kNN": "kNN",
             "MLP": "MLP", "Bagging (Regressão Linear)": "Bag-RL",
             "Bagging (Árvore)": "Bag-Árvore", "Random Forest": "RF",
             "Gradient Boosting (HGB)": "HGB", "Bagging (MLP)": "Bag-MLP",
             "Votação simples (individuais)": "VS", "Votação ponderada (individuais)": "VP",
             "Stacking (individuais)": "ST", "Votação simples (individuais + HGB)": "VS+HGB",
             "Votação ponderada (individuais + HGB)": "VP+HGB",
             "Stacking (individuais + HGB)": "ST+HGB"}
    for k, (_, r) in enumerate(t.sort_values("RMSE").iterrows()):
        ax.annotate(curto.get(r["Modelo"], r["Modelo"]), (r["Treino (s)"], r["RMSE"]),
                    fontsize=7, xytext=(5, 6 if k % 2 == 0 else -9), textcoords="offset points")
    ax.set_xscale("log")
    ax.set_xlabel("Tempo de treino do modelo final (s, escala log)")
    ax.set_ylabel("RMSE no teste (pontos)")
    ax.legend(frameon=False, fontsize=8)
    ax.grid(alpha=0.3, zorder=0)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_custo_desempenho.png", dpi=200)
    plt.close(fig)


def curvas_tamanho(ex, R):
    """RMSE na validação em função do número de modelos do comitê."""
    curvas = {}
    for nome in ("Bagging (Árvore)", "Random Forest"):
        m = ex.modelos_treino.get(nome)
        if m is None:
            continue
        Xv = m.named_steps["prep"].transform(ex.X_va)
        ens = m.named_steps["modelo"]
        feats = getattr(ens, "estimators_features_", [None] * len(ens.estimators_))
        acum, c = np.zeros(len(ex.y_va)), []
        for k, (est, f) in enumerate(zip(ens.estimators_, feats), start=1):
            acum += est.predict(Xv if f is None else Xv[:, f])
            c.append(rmse(ex.y_va, acum / k))
        curvas[nome] = c
    m = ex.modelos_treino.get("Gradient Boosting (HGB)")
    if m is not None:
        Xv = m.named_steps["prep"].transform(ex.X_va)
        curvas["Gradient Boosting (HGB)"] = [rmse(ex.y_va, p) for p in
                                             m.named_steps["modelo"].staged_predict(Xv)]
    if not curvas:
        return curvas
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    for nome, cor in (("Bagging (Árvore)", "#2a6fdb"), ("Random Forest", "#18a058")):
        if nome in curvas:
            ax[0].plot(range(1, len(curvas[nome]) + 1), curvas[nome], color=cor, label=nome)
    ax[0].axhline(rmse(ex.y_va, R["Árvore de Decisão"]["pred_va"]), color="#8c8c8c",
                  ls="--", label="Árvore única (Sprint 3)")
    ax[0].set_xlabel("Número de árvores no comitê")
    ax[0].set_ylabel("RMSE na validação")
    ax[0].set_title("Bagging e Random Forest", fontsize=10)
    ax[0].legend(frameon=False, fontsize=8)
    if "Gradient Boosting (HGB)" in curvas:
        c = curvas["Gradient Boosting (HGB)"]
        ax[1].plot(range(1, len(c) + 1), c, color="#b03aa8")
        ax[1].axhline(rmse(ex.y_va, R["Árvore de Decisão"]["pred_va"]), color="#8c8c8c",
                      ls="--", label="Árvore única (Sprint 3)")
        ax[1].set_xlabel("Iterações de boosting (árvores)")
        ax[1].set_title("Gradient Boosting (HGB)", fontsize=10)
        ax[1].set_ylim(min(c) - 0.2, rmse(ex.y_va, R["Árvore de Decisão"]["pred_va"]) + 0.6)
        ax[1].legend(frameon=False, fontsize=8)
    for a in ax:
        a.grid(alpha=0.3)
        a.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_curva_tamanho_comite.png", dpi=200)
    plt.close(fig)
    return {k: {"inicio": v[0], "fim": v[-1], "n": len(v)} for k, v in curvas.items()}


def fig_corr(C):
    fig, ax = plt.subplots(figsize=(6.2, 5.2))
    im = ax.imshow(C.values, cmap="Blues", vmin=min(0.5, C.values.min()), vmax=1)
    ax.set_xticks(range(len(C)), C.columns, rotation=40, ha="right", fontsize=8)
    ax.set_yticks(range(len(C)), C.index, fontsize=8)
    for i in range(len(C)):
        for j in range(len(C)):
            v = C.values[i, j]
            ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7,
                    color="white" if v > 0.9 else "black")
    fig.colorbar(im, ax=ax, shrink=0.8, label="Correlação dos resíduos")
    fig.tight_layout()
    fig.savefig(OUT / "fig_correlacao_residuos.png", dpi=200)
    plt.close(fig)


def num(v, d=2):
    return f"{v:.{d}f}".replace(".", "{,}")


def tabela_tex(df, cols, arquivo, legenda, rotulo, negrito_min="RMSE", dec=None):
    dec = dec or {}
    melhor = df[negrito_min].min()
    linhas = []
    for _, r in df.iterrows():
        cel = []
        for c in cols:
            v = r[c]
            if isinstance(v, (float, np.floating)):
                s = num(v, dec.get(c, 2))
                if c == negrito_min and np.isclose(v, melhor):
                    s = r"\textbf{" + s + "}"
            else:
                s = str(v)
            cel.append(s)
        linhas.append(" & ".join(cel) + r" \\")
    tex = (r"\begin{table}[H]" "\n" r"\centering" "\n"
           rf"\caption{{{legenda}}}" "\n" rf"\label{{{rotulo}}}" "\n" r"\small" "\n"
           rf"\begin{{tabular}}{{l{'r' * (len(cols) - 1)}}}" "\n" r"\hline" "\n"
           + " & ".join(cols) + r" \\" "\n" r"\hline" "\n"
           + "\n".join(linhas) + "\n" r"\hline" "\n" r"\end{tabular}" "\n" r"\end{table}" "\n")
    (OUT / arquivo).write_text(tex, encoding="utf-8")


# ----------------------------------------------------------------------------
# Principal
# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dados", default=str(pp.DATA_PATH))
    ap.add_argument("--rapido", type=int, default=0, help="amostra para teste rápido")
    ap.add_argument("--sem-cache", action="store_true")
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    t_ini = time.perf_counter()

    df_bruto = pp.carregar_dados(a.dados)
    df, removidos = pp.limpar_dados(df_bruto)
    if a.rapido:
        df = df.sample(a.rapido, random_state=SEED).reset_index(drop=True)
    dados = pp.dividir_dados(df)
    n_bag, n_rf, n_bag_mlp = (10, 20, 3) if a.rapido else (50, 100, 5)
    print(f"Registros válidos: {len(df)} (removidos: {removidos}) | "
          f"treino {len(dados[0])}, validação {len(dados[2])}, teste {len(dados[4])}")

    kf = KFold(n_splits=5, shuffle=True, random_state=SEED)
    folds_tr = list(kf.split(dados[0]))
    folds_tv = list(kf.split(np.zeros(len(dados[0]) + len(dados[2]))))
    ex = Executor(dados, folds_tr, folds_tv, usar_cache=not a.sem_cache)

    R, grupo, base_de, config = {}, {}, {}, {}
    bases_stacking = {"Regressão Linear", "Árvore de Decisão", "kNN", "MLP",
                      "Gradient Boosting (HGB)"}

    print("\n== Algoritmos individuais (configurações da Sprint 3)")
    for nome, modelo in individuais().items():
        R[nome] = ex.rodar(nome, modelo, oof_tv=nome in bases_stacking)
        grupo[nome] = "Individual"

    print("\n== Comitês homogêneos")
    busca = []
    for nome, (base, grade) in homogeneos(n_bag, n_rf, n_bag_mlp).items():
        modelo, params, linhas = ex.selecionar(nome, grade)
        busca += linhas
        precisa_modelo = nome in ("Bagging (Árvore)", "Random Forest", "Gradient Boosting (HGB)")
        R[nome] = ex.rodar(nome, modelo, oof_tv=nome in bases_stacking,
                           guardar_modelo=precisa_modelo)
        grupo[nome], base_de[nome], config[nome] = "Homogêneo", base, params
        if "n_iter" in R[nome]:
            config[nome]["iteracoes_finais"] = int(R[nome]["n_iter"])
    pd.DataFrame(busca).to_csv(OUT / "busca_hiperparametros_comites.csv", index=False)

    print("\n== Comitês heterogêneos")
    conj = {"individuais": ["Regressão Linear", "Árvore de Decisão", "kNN", "MLP"],
            "individuais + HGB": ["Regressão Linear", "Árvore de Decisão", "kNN", "MLP",
                                  "Gradient Boosting (HGB)"]}
    rot = {"simples": "Votação simples", "ponderada": "Votação ponderada",
           "stacking": "Stacking"}
    info_het = {}
    for nome_conj, bases in conj.items():
        for tipo in ("simples", "ponderada", "stacking"):
            nome = f"{rot[tipo]} ({nome_conj})"
            R[nome], info_het[nome] = heterogeneo(tipo, bases, R, ex)
            info_het[nome]["bases"] = bases
            grupo[nome] = "Heterogêneo"
            print(f"  {nome}: {info_het[nome]}")

    # -------------------------------------------------------------- tabelas
    linhas, linhas_cv = [], []
    for nome, r in R.items():
        m = metricas(dados[5], r["pred_te"])
        linhas.append({"Modelo": nome, "Grupo": grupo[nome], **m,
                       "RMSE_val": rmse(dados[3], r["pred_va"]),
                       "Treino (s)": float(r["t_fit"]), "Predição (s)": float(r["t_pred"])})
        linhas_cv.append({"Modelo": nome, "Grupo": grupo[nome],
                          **cv_resumo(dados[1], r["oof_tr"], folds_tr)})
    tab = pd.DataFrame(linhas)
    tab_cv = pd.DataFrame(linhas_cv)
    tab.to_csv(OUT / "resultados_teste.csv", index=False)
    tab_cv.to_csv(OUT / "validacao_cruzada.csv", index=False)

    # Ganho de cada comitê homogêneo sobre o seu algoritmo-base
    t_idx = tab.set_index("Modelo")
    ganhos = [{"Comitê": c, "Algoritmo-base": b,
               "RMSE base": t_idx.loc[b, "RMSE"], "RMSE comitê": t_idx.loc[c, "RMSE"],
               "Ganho (pontos)": t_idx.loc[b, "RMSE"] - t_idx.loc[c, "RMSE"],
               "Ganho (%)": 100 * (t_idx.loc[b, "RMSE"] - t_idx.loc[c, "RMSE"]) / t_idx.loc[b, "RMSE"]}
              for c, b in base_de.items()]
    pd.DataFrame(ganhos).to_csv(OUT / "ganho_homogeneos.csv", index=False)

    # Diversidade: correlação entre resíduos na validação
    nomes_div = ["Regressão Linear", "Árvore de Decisão", "kNN", "MLP",
                 "Bagging (Árvore)", "Random Forest", "Gradient Boosting (HGB)", "Bagging (MLP)"]
    res = pd.DataFrame({n: dados[3] - R[n]["pred_va"] for n in nomes_div})
    C = res.corr()
    C.to_csv(OUT / "correlacao_residuos.csv")
    ambig = {k: decomposicao_ambiguidade(np.column_stack([R[b]["pred_va"] for b in v]), dados[3])
             for k, v in conj.items()}

    # -------------------------------------------------------------- figuras
    fig_rmse(tab)
    fig_custo(tab)
    fig_corr(C)
    curvas = curvas_tamanho(ex, R)

    # -------------------------------------------------------------- LaTeX
    col = ["Modelo", "RMSE", "MAE", "R2", "Treino (s)", "Predição (s)"]
    dec = {"R2": 3, "Treino (s)": 1, "Predição (s)": 1}
    ren = lambda d: d.rename(columns={"R2": "$R^2$"})
    for g, arq, leg, lab in (
            ("Homogêneo", "tab_homogeneos.tex",
             "Desempenho dos comitês homogêneos no conjunto de teste.", "tab:homogeneos"),
            ("Heterogêneo", "tab_heterogeneos.tex",
             "Desempenho dos comitês heterogêneos no conjunto de teste.", "tab:heterogeneos")):
        d = tab[tab["Grupo"] == g]
        tabela_tex(ren(d), [c if c != "R2" else "$R^2$" for c in col], arq, leg, lab, dec={**dec, "$R^2$": 3})
    geral = tab.sort_values("RMSE")
    geral = geral[["Modelo", "Grupo", "RMSE", "MAE", "R2", "Treino (s)", "Predição (s)"]]
    tabela_tex(ren(geral), ["Modelo", "Grupo", "RMSE", "MAE", "$R^2$", "Treino (s)", "Predição (s)"],
               "tab_geral.tex", "Comparação geral no conjunto de teste, ordenada pelo RMSE.",
               "tab:geral", dec={**dec, "$R^2$": 3})
    cvt = tab_cv.copy()
    cvt["RMSE"] = [f"{num(m)} $\\pm$ {num(s)}" for m, s in zip(cvt.RMSE_cv, cvt.RMSE_cv_dp)]
    cvt["$R^2$"] = [f"{num(m, 3)} $\\pm$ {num(s, 3)}" for m, s in zip(cvt.R2_cv, cvt.R2_cv_dp)]
    cvt["_ord"] = cvt.RMSE_cv
    tabela_tex(cvt[cvt.Grupo != "Individual"].assign(RMSE_cv=cvt.RMSE_cv),
               ["Modelo", "RMSE", "$R^2$"], "tab_cv_comites.tex",
               "Validação cruzada (5 partições) no treinamento: média $\\pm$ desvio padrão.",
               "tab:cv_comites", negrito_min="RMSE_cv")

    resumo = {"registros_validos": len(df), "removidos": int(removidos),
              "n_treino": len(dados[0]), "n_val": len(dados[2]), "n_teste": len(dados[4]),
              "config_homogeneos": config, "heterogeneos": info_het,
              "ambiguidade_validacao": ambig, "curvas_tamanho": curvas,
              "tempo_total_min": (time.perf_counter() - t_ini) / 60}
    (OUT / "resumo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False,
                                                default=float), encoding="utf-8")
    pd.set_option("display.width", 200)
    print("\n", tab.sort_values("RMSE").round(3).to_string(index=False))
    print(f"\nConcluído em {resumo['tempo_total_min']:.1f} min. Saídas em {OUT}")


if __name__ == "__main__":
    main()
