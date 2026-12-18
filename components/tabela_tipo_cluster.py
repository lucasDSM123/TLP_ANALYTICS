"""Tabela Cluster x Tipo (tipos nas colunas) da Produção Online. Dados: services.matriz_tipo."""
import pandas as pd
import streamlit as st

import config
from components.estilo_tabela import CABECALHO_BG, TOTAL_BG, _hex_para_rgba, pill_total, wrapper_tabela
from components.tabelas import _cor_eficacia


def _fmt(valor, formato: str) -> str:
    if formato == "pct":
        return f"{valor:.0%}"
    if formato == "dec":
        return f"{valor:.2f}"
    return f"{int(round(valor)):,}".replace(",", ".")


def tabela_tipo_por_cluster(valores: pd.DataFrame, caixas: pd.DataFrame, formato: str):
    """Linhas = clusters (+ Total); colunas = tipos + Total. Célula sem atividade vira '—'."""
    if valores.empty:
        st.info("Sem dados para os filtros selecionados.")
        return

    colunas = list(valores.columns)  # tipos + "Total"
    tint = _hex_para_rgba(config.TLP_ORANGE, 0.08)

    def td(conteudo: str, coluna: str, extra: str = "") -> str:
        fundo = f"background:{tint};" if coluna == "Total" else ""
        return f"<td style='{fundo}{extra}'>{conteudo}</td>"

    cab = "<th style='text-align:left;'>CLUSTER</th>" + "".join(f"<th style='text-align:center;'>{c.upper()}</th>" for c in colunas)

    linhas = []
    for i, cluster in enumerate(valores.index):
        eh_total = cluster == "Total"
        bg = TOTAL_BG() if eh_total else f"background:{config.CARD if i % 2 == 0 else config.SURFACE};"
        cor = "#FFFFFF" if eh_total else config.TEXT
        celulas = [f"<td style='text-align:left; font-weight:{800 if eh_total else 600}; color:{cor};'>{cluster}</td>"]
        for c in colunas:
            v = valores.loc[cluster, c]
            if pd.isna(v) or caixas.loc[cluster, c] == 0:
                celulas.append(f"<td>{pill_total('—')}</td>" if eh_total
                               else td(f"<span style='color:{config.TEXT_MUTED};'>—</span>", c))
                continue
            txt = _fmt(v, formato)
            if eh_total:
                celulas.append(f"<td>{pill_total(txt)}</td>")
            elif formato == "pct":
                celulas.append(td(f"<span style='color:{_cor_eficacia(v)}; font-weight:700;'>{txt}</span>", c))
            else:
                peso = 800 if c == "Total" else 600
                celulas.append(td(txt, c, f"font-weight:{peso}; color:{cor};"))
        linhas.append(f"<tr style='{bg}'>{''.join(celulas)}</tr>")

    tabela = (
        f"<table style='width:100%; border-collapse:collapse; font-size:13.5px; color:{config.TEXT};'>"
        f"<thead><tr style='{CABECALHO_BG()}'>{cab}</tr></thead>"
        f"<tbody style='text-align:center;'>{''.join(linhas)}</tbody></table>"
    )
    st.markdown(wrapper_tabela(tabela), unsafe_allow_html=True)