"""
Pré-processamento dos Microdados do IDD 2023 (Sprints 3 e 4).

Reproduz o pipeline descrito na Seção 3.2 do relatório:
  - leitura do TXT (; / Latin-1);
  - notas ENEM = 0 -> ausente e remoção das linhas inválidas;
  - remoção dos 5 atributos constantes;
  - engenharia: ENEM_MEDIA e TEMPO_CURSO; remoção de ANO_ENEM e ANO_INICIO_GRAD;
  - One-Hot (baixa cardinalidade) e Target Encoding com CV interna de 5 partições
    (alta cardinalidade), ajustados só no treino;
  - StandardScaler ajustado no treino;
  - divisão 70/15/15 estratificada por CO_MODALIDADE, random_state = 42.
"""

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.model_selection import KFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler, TargetEncoder

SEED = 42

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_PATH = BASE_DIR / "Microdados_idd_2023" / "2.DADOS" / "MICRODADOS_IDD_2023_LGPD.txt"

ALVO = "NT_GER"
NOTAS_ENEM = ["ENEM_NT_CN", "ENEM_NT_CH", "ENEM_NT_LC", "ENEM_NT_MT"]
CONSTANTES = ["NU_ANO", "TP_INSCRICAO", "IN_REGULAR", "TP_INSCRICAO_ADM", "TP_PRES"]

NUMERICOS = NOTAS_ENEM + ["ENEM_MEDIA", "TEMPO_CURSO"]                 # 6
CAT_BAIXA = ["CO_MODALIDADE", "CO_ORGACAD", "CO_CATEGAD", "CO_GRUPO"]   # One-Hot
CAT_ALTA = ["CO_IES", "CO_CURSO", "CO_MUNIC_CURSO"]                    # Target Encoding
ATRIBUTOS = NUMERICOS + CAT_BAIXA + CAT_ALTA                           # 13


def carregar_dados(caminho=DATA_PATH):
    """Lê o arquivo bruto do INEP (248.889 x 19)."""
    caminho = Path(caminho)
    if caminho.suffix.lower() == ".zip":
        return pd.read_csv(caminho, sep=";", encoding="latin-1",
                           compression={"method": "zip"})
    return pd.read_csv(caminho, sep=";", encoding="latin-1")


def limpar_dados(df):
    """Trata ENEM zero, remove constantes e cria os atributos derivados."""
    df = df.copy()
    n_inicial = len(df)

    # 3.2.2 - nota zero no ENEM = ausência/eliminação, não desempenho
    for col in NOTAS_ENEM:
        df.loc[df[col] == 0, col] = np.nan
    df = df.dropna(subset=NOTAS_ENEM + [ALVO]).reset_index(drop=True)
    removidos = n_inicial - len(df)

    # 3.2.3 - atributos sem variabilidade
    df = df.drop(columns=[c for c in CONSTANTES if c in df.columns])

    # 3.2.5 - engenharia de atributos
    df["ENEM_MEDIA"] = df[NOTAS_ENEM].mean(axis=1)
    df["TEMPO_CURSO"] = 2023 - df["ANO_INICIO_GRAD"]
    df = df.drop(columns=["ANO_ENEM", "ANO_INICIO_GRAD"])

    for col in CAT_BAIXA + CAT_ALTA:
        df[col] = df[col].astype(str)

    return df, removidos


def criar_preprocessador():
    """ColumnTransformer que gera as 47 colunas de entrada dos modelos."""
    return ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), NUMERICOS),
            ("ohe", OneHotEncoder(drop="first", handle_unknown="ignore",
                                  sparse_output=False), CAT_BAIXA),
            ("te", Pipeline([
                ("enc", TargetEncoder(target_type="continuous", smooth="auto",
                                      cv=KFold(5, shuffle=True, random_state=SEED))),
                ("esc", StandardScaler()),
            ]), CAT_ALTA),
        ],
        verbose_feature_names_out=False,
    )


def dividir_dados(df):
    """70% treino, 15% validação, 15% teste, estratificado por modalidade."""
    X, y = df[ATRIBUTOS], df[ALVO].to_numpy()
    estrato = df["CO_MODALIDADE"]
    X_tr, X_tmp, y_tr, y_tmp, _, e_tmp = train_test_split(
        X, y, estrato, test_size=0.30, stratify=estrato, random_state=SEED)
    X_va, X_te, y_va, y_te = train_test_split(
        X_tmp, y_tmp, test_size=0.50, stratify=e_tmp, random_state=SEED)
    return (X_tr.reset_index(drop=True), y_tr,
            X_va.reset_index(drop=True), y_va,
            X_te.reset_index(drop=True), y_te)


if __name__ == "__main__":
    df_bruto = carregar_dados()
    df, removidos = limpar_dados(df_bruto)
    X_tr, y_tr, X_va, y_va, X_te, y_te = dividir_dados(df)
    n_cols = criar_preprocessador().fit(X_tr, y_tr).transform(X_tr.head(5)).shape[1]
    print(f"Bruto: {df_bruto.shape} | removidos (ENEM=0): {removidos} | válidos: {len(df)}")
    print(f"Treino {len(X_tr)} | Validação {len(X_va)} | Teste {len(X_te)} | colunas: {n_cols}")
