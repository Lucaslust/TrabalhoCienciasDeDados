# Análise dos Microdados do IDD 2023

Previsão da nota geral de concluintes do ensino superior (`NT_GER`, Enade) a partir do perfil de ingresso (notas do ENEM) e do contexto do curso, com algoritmos individuais de regressão e comitês de modelos (*ensemble learning*).

Projeto da disciplina **Ciência de Dados (T326)** da Universidade de Fortaleza (UNIFOR), semestre 2026.2, sob orientação da Profa. Dra. Cynthia Moreira Maia.

- 📄 [Artigo final](docs/artigo_final.pdf)
- 📊 [Slides da apresentação](docs/slides_apresentacao.pdf)

## Principais resultados

Conjunto de teste com 37.323 estudantes:

| Modelo | Abordagem | RMSE | R² | Treino (s) |
|---|---|---:|---:|---:|
| Stacking (individuais + HGB) | Heterogêneo | **9,84** | 0,585 | 180,0 |
| Votação ponderada (individuais + HGB) | Heterogêneo | 9,84 | 0,584 | 34,1 |
| Gradient Boosting (HGB) | Homogêneo | 9,85 | 0,583 | 11,1 |
| Bagging (MLP) | Homogêneo | 9,86 | 0,583 | 66,2 |
| MLP | Individual | 9,88 | 0,581 | 19,9 |
| Random Forest | Homogêneo | 10,00 | 0,570 | 24,6 |
| Regressão Linear | Individual | 10,04 | 0,567 | 0,8 |
| kNN | Individual | 10,05 | 0,566 | 0,3 |
| Árvore de Decisão | Individual | 10,37 | 0,538 | 2,0 |
| Baseline (média) | — | 15,26 | 0,000 | — |

- **O limite está nos dados, não no algoritmo.** Curso e notas do ENEM explicam cerca de 58% da variação da nota do concluinte. Os outros 42% dependem do que acontece durante a graduação e de fatores que não estão na base.
- **Comitês ajudam quando há algo a corrigir.** Os comitês de árvores reduziram o erro da árvore individual em até 5%. Com Regressão Linear e MLP, o ganho foi praticamente nulo.
- **A votação simples piorou o melhor modelo**, porque dá peso igual a modelos fracos. Já os pesos aprendidos (votação ponderada e stacking) superaram a MLP.
- **O stacking empatou com a votação ponderada** e custou cerca de 5 vezes mais tempo de treino.
- **O Gradient Boosting teve o melhor equilíbrio entre erro e custo:** ficou a 0,01 ponto do melhor resultado e treina em 11 s.

## Base de dados

[Microdados do IDD – Edição 2023](https://www.gov.br/inep/pt-br/acesso-a-informacao/dados-abertos/microdados), publicados pelo INEP. A base tem 248.889 estudantes e 19 atributos, e os dados são anonimizados conforme a LGPD.

O arquivo de dados (`MICRODADOS_IDD_2023_LGPD.txt`, ~21 MB) não é versionado neste repositório. Para obtê-lo, baixe o `microdados_IDD_2023.zip` no portal do INEP e extraia o arquivo em:

```
Microdados_idd_2023/2.DADOS/MICRODADOS_IDD_2023_LGPD.txt
```

O dicionário de variáveis e o manual do INEP estão em `Microdados_idd_2023/1.LEIA-ME/`.

## Metodologia

1. **Análise exploratória (Sprint 1):** distribuições, outliers, correlações e cardinalidade dos atributos.
2. **Pré-processamento (Sprints 2 e 3):**
   - Notas zero do ENEM são tratadas como inválidas, o que remove 74 registros.
   - São excluídos 5 atributos constantes.
   - São criados os atributos `ENEM_MEDIA` e `TEMPO_CURSO`.
   - Os atributos categóricos de baixa cardinalidade recebem One-Hot, e os de alta cardinalidade (curso, IES e município) recebem Target Encoding.
   - Os dados são padronizados e divididos em 70/15/15, com estratificação por modalidade (`random_state = 42`).
   - Todo o pré-processamento fica dentro de um `Pipeline`, o que evita vazamento de dados.
3. **Algoritmos individuais (Sprint 3):** Regressão Linear, Ridge, Lasso, Árvore de Decisão, kNN e MLP.
4. **Comitês (Sprint 4):**
   - homogêneos: Bagging de Árvore, Random Forest, Gradient Boosting (HGB), Bagging de MLP e Bagging de Regressão Linear, este último como controle;
   - heterogêneos: votação simples, votação ponderada (NNLS) e stacking, sobre os 4 modelos individuais e sobre esses 4 mais o HGB.
5. **Protocolo de avaliação:**
   - os hiperparâmetros são escolhidos no conjunto de validação;
   - cada modelo passa por validação cruzada de 5 partições no treino, com as mesmas partições para todos os modelos;
   - o teste é usado uma única vez;
   - as métricas são RMSE, MAE, R² e os tempos de treino e de predição.

## Estrutura

```
├── Microdados_idd_2023/1.LEIA-ME/   # dicionário de variáveis e manual do INEP
├── docs/                            # artigo final, slides e relatório da Sprint 1
├── notebooks/                       # análise exploratória (Jupyter)
├── outputs/                         # figuras da análise exploratória
│   └── sprint4/                     # resultados dos modelos: CSVs, figuras, tabelas LaTeX
├── src/
│   ├── analise_exploratoria.py      # Sprint 1
│   ├── preprocessamento.py          # pipeline de limpeza, codificação e divisão
│   └── sprint4_comites.py           # modelos individuais, comitês e comparação geral
├── tests/
│   └── gerar_dados_sinteticos.py    # gera dados FALSOS só para testar o código
└── requirements.txt
```

## Como reproduzir

```bash
pip install -r requirements.txt

# Análise exploratória
python src/analise_exploratoria.py

# Confere o pré-processamento: 248.815 válidos | treino 174.170 | validação 37.322 | teste 37.323
python src/preprocessamento.py

# Modelos individuais e comitês (~25 min em 2 núcleos de CPU)
python src/sprint4_comites.py

# Teste rápido numa amostra
python src/sprint4_comites.py --rapido 20000
```

As saídas vão para `outputs/sprint4/`. As previsões de cada modelo ficam em cache em `outputs/sprint4/cache/`, então uma execução interrompida retoma de onde parou. Os resultados acima foram obtidos com Python 3.13, scikit-learn 1.9.1, pandas 3.0.5, NumPy 2.5.3 e SciPy 1.18.1.

## Equipe

- Lucas Lustosa
- Yan Lemos
- Francisco Ricardo Teles Cavalcante Filho
- Luis Eduardo

## Objetivos de Desenvolvimento Sustentável

Projeto de extensão alinhado aos ODS 4 (Educação de qualidade), 9 (Indústria, inovação e infraestrutura), 10 (Redução das desigualdades) e 11 (Cidades e comunidades sustentáveis).
