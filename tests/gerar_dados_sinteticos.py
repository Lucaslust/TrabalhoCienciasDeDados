"""
Gera um arquivo SINTÉTICO com o mesmo esquema do MICRODADOS_IDD_2023_LGPD.txt.
Serve apenas para testar se o código roda de ponta a ponta. NÃO usar no relatório.
"""
import sys
import numpy as np
import pandas as pd

n = int(sys.argv[1]) if len(sys.argv) > 1 else 30000
saida = sys.argv[2] if len(sys.argv) > 2 else "dados_sinteticos.txt"
rng = np.random.default_rng(0)

n_ies, n_curso, n_mun = 300, 2000, 200
grupos = rng.choice(np.arange(5, 6500), 28, replace=False)
curso_ies = rng.integers(0, n_ies, n_curso)
curso_grupo = rng.integers(0, 28, n_curso)
curso_mun = rng.integers(0, n_mun, n_curso)
curso_efeito = rng.normal(0, 6, n_curso)
ies_cat = rng.choice([1, 2, 3, 4, 5, 7, 8], n_ies)
ies_org = rng.choice([10019, 10020, 10022, 10026, 10028], n_ies)
curso_mod = (rng.random(n_curso) > 0.04).astype(int)

c = rng.integers(0, n_curso, n)
hab = rng.normal(0, 1, n)
enem = {k: np.clip(m + s * (0.75 * hab + 0.65 * rng.normal(0, 1, n)), 300, 990).round(1)
        for k, m, s in (("CN", 548, 88), ("CH", 587, 80), ("LC", 556, 63), ("MT", 594, 126))}
for k in enem:   # alguns zeros, como na base real
    enem[k][rng.random(n) < 0.0002] = 0
ano_grad = np.clip(2019 - rng.poisson(0.6, n), 2009, 2023)
nt = np.clip(50 + 7 * hab + 2 * np.tanh(hab * 2) + curso_efeito[c] + rng.normal(0, 9.5, n), 0, 99).round(1)

df = pd.DataFrame({
    "NU_ANO": 2023, "CO_IES": curso_ies[c] + 1, "CO_CATEGAD": ies_cat[curso_ies[c]],
    "CO_ORGACAD": ies_org[curso_ies[c]], "CO_GRUPO": grupos[curso_grupo[c]],
    "CO_CURSO": c + 1000, "CO_MODALIDADE": curso_mod[c],
    "CO_MUNIC_CURSO": 2300000 + curso_mun[c], "TP_INSCRICAO": 1, "IN_REGULAR": 1,
    "TP_INSCRICAO_ADM": 0, "ANO_INICIO_GRAD": ano_grad, "TP_PRES": 555, "NT_GER": nt,
    "ANO_ENEM": ano_grad - 1, "ENEM_NT_CN": enem["CN"], "ENEM_NT_CH": enem["CH"],
    "ENEM_NT_LC": enem["LC"], "ENEM_NT_MT": enem["MT"]})
df.to_csv(saida, sep=";", index=False, encoding="latin-1")
print(f"{saida}: {df.shape}")
