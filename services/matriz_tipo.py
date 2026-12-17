"""
Matriz "Cluster x Tipo de serviço" da Produção Online: uma linha por Cluster e uma coluna
por Tipo (INST, DEF, ME, SERV), para o indicador escolhido (Caixa, OK, Eficácia, PU...).

Cada célula é calculada com as MESMAS funções dos cards (services.grupos.matriz_geral_cluster
→ Indicadores) sobre o recorte (Cluster, Tipo); a coluna Total é o cluster com todos os tipos,
e a linha Total é a base inteira (bate com os cards da página).
"""
from __future__ import annotations

import pandas as pd

from services.grupos import matriz_geral_cluster

TIPOS_ORDEM = ["INST", "DEF", "ME", "SERV"]
TIPOS_OCULTOS = {"DS"}  # tipo obsoleto: não exibido

# rótulo mostrado -> (coluna de matriz_geral_cluster, formato)
METRICAS = {
    "Caixa Total": ("Caixa Tot", "int"),
    "Concluído OK": ("OK", "int"),
    "Não Concluída": ("NOK", "int"),
    "Eficácia": ("Eficácia", "pct"),
    "PU": ("PU", "dec"),
    "HC Ativo": ("HC Ativo", "int"),
    "Média Atrib.": ("Média Atrib.", "dec"),
    "Esteira": ("Esteira", "int"),
    "Projeção": ("Proj.", "int"),
}


def _tipos_visiveis(tipos_na_base) -> list[str]:
    ordem = [t for t in TIPOS_ORDEM if t in tipos_na_base]
    extras = sorted(t for t in tipos_na_base if t not in TIPOS_ORDEM and t not in TIPOS_OCULTOS)
    return ordem + extras


def matriz_tipo_por_cluster(df: pd.DataFrame, coluna_metrica: str):
    """Retorna (valores, caixas): DataFrames com índice = Cluster (+ 'Total') e colunas =
    tipos + 'Total'. `caixas` (Caixa Tot da mesma célula) serve para marcar células sem
    atividade. Clusters sem nenhuma atividade (ex.: Lages, encerrado) ficam de fora."""
    if df is None or df.empty or "Tipo" not in df.columns or "Cluster" not in df.columns:
        return pd.DataFrame(), pd.DataFrame()

    tipo = df["Tipo"].astype("string").str.strip()
    tipos = _tipos_visiveis(set(tipo.dropna().unique()))

    def _por_cluster(sub: pd.DataFrame) -> pd.DataFrame:
        m = matriz_geral_cluster(sub, "Cluster")
        return m.set_index("Cluster") if not m.empty else pd.DataFrame()

    blocos = {t: _por_cluster(df[tipo == t]) for t in tipos}
    blocos["Total"] = _por_cluster(df)
    if blocos["Total"].empty:
        return pd.DataFrame(), pd.DataFrame()

    clusters = list(blocos["Total"].index)  # já vem ordenado, com "Total" por último

    def _montar(coluna: str) -> pd.DataFrame:
        saida = {}
        for nome, bloco in blocos.items():
            saida[nome] = bloco[coluna].reindex(clusters) if not bloco.empty else pd.Series(index=clusters, dtype=float)
        return pd.DataFrame(saida, index=clusters)

    valores, caixas = _montar(coluna_metrica), _montar("Caixa Tot").fillna(0)
    ativos = [c for c in clusters if c == "Total" or caixas.loc[c, "Total"] > 0]
    return valores.loc[ativos], caixas.loc[ativos]
