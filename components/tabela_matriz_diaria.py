"""Visão diária do mês (dias nas colunas) da aba "Acumulado Mês": 4 cards de KPI +
matriz CHEGADA / HC ATIVO / ATRIBUIÇÃO / MÉDIA ATRIB. / ATRIBUIÇÃO BAIXA.
Dados vêm de services.matriz_diaria. Mesmo visual das demais tabelas do site."""
import pandas as pd
import streamlit as st

import config
from components.cards import card
from components.estilo_tabela import CABECALHO_BG, _hex_para_rgba, wrapper_tabela


def _num(valor, casas: int = 0) -> str:
    """Número no padrão pt-BR (1.234,5)."""
    texto = f"{valor:,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(valor) -> str:
    return f"{_num(valor, 1)}%"


def cards_matriz_diaria(kpis: dict):
    """Média de Chegada, HC Ativo Médio, Total de Atribuições e Dias com Atribuição Baixa."""
    c1, c2, c3, c4 = st.columns(4)
    limite = _num(config.LIMITE_ATRIBUICAO_BAIXA, 2)
    meta = config.META_CHEGADA_ALVO

    with c1:
        chegada = kpis["chegada_media"]
        if chegada is None:
            card("MÉDIA DE CHEGADA", "—", "#2E63C7", "Sem OS avaliável", icon="⏱️")
        else:
            cor = "#15803D" if chegada >= meta else config.TLP_RED
            card("MÉDIA DE CHEGADA", _pct(chegada), cor, f"Meta: {_num(meta, 0)}%", icon="⏱️")
    with c2:
        hc = kpis["hc_medio"]
        card("HC ATIVO MÉDIO", "—" if hc is None else _num(hc, 1), config.TLP_ORANGE,
             f"Média Seg a Sex, sem feriados · {kpis['dias_uteis']} dias úteis", icon="🧑\u200d💼")
    with c3:
        card("TOTAL ATRIBUIÇÕES", _num(kpis["total_atribuicoes"]), "#7B8CDE", "Soma do mês (todos os dias)", icon="📋")
    with c4:
        n = kpis["dias_baixa"]
        card(f"DIAS COM ATRIBUIÇÃO BAIXA (< {limite})", f"{n} dia{'s' if n != 1 else ''}",
             config.TLP_RED if n else "#15803D", f"Média Atrib. abaixo de {limite}", icon="⚠️")


def tabela_matriz_diaria(matriz: pd.DataFrame, titulo: str):
    """Matriz com um dia por coluna. Fim de semana/feriado em laranja claro; Chegada verde
    (>= meta) ou vermelha; última linha marca os dias de atribuição baixa."""
    if matriz.empty or not matriz["tem_dado"].any():
        st.info("Sem dados para os filtros selecionados.")
        return

    limite = _num(config.LIMITE_ATRIBUICAO_BAIXA, 2)
    tint = _hex_para_rgba(config.TLP_ORANGE, 0.10)
    verde_bg, verde_tx = "rgba(34,197,94,0.16)", "#15803D"
    verm_bg, verm_tx = _hex_para_rgba(config.TLP_RED, 0.12), config.TLP_RED
    mutado = config.TEXT_MUTED
    borda = f"1px solid {config.CARD_BORDER}"

    sticky = f"position:sticky; left:0; z-index:2; text-align:left; white-space:nowrap; border-right:{borda};"

    def td(conteudo, folga, extra=""):
        fundo = f"background:{tint};" if folga else ""
        return f"<td style='padding:9px 8px; min-width:62px; {fundo}{extra}'>{conteudo}</td>"

    def th_dia(r):
        marca = "border-bottom:3px solid rgba(255,255,255,0.75);" if (r.fim_semana or r.feriado) else ""
        dica = f" title='{r.feriado}'" if r.feriado else ""
        mes_abrev = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"][r.Data.month - 1]
        return (
            f"<th{dica} style='padding:8px 8px; min-width:62px; text-align:center; {marca}'>"
            f"{r.dia_semana}<br><span style='font-size:10px; font-weight:600; opacity:0.85;'>"
            f"{r.Data.day:02d}/{mes_abrev}</span></th>"
        )

    dias = list(matriz.itertuples(index=False))

    cab = (
        f"<th style='{sticky} padding:8px 12px; {CABECALHO_BG()}'>"
        f"<span style='font-size:10px; opacity:0.85;'>MÉTRICA / INDICADOR</span><br>{titulo}</th>"
        + "".join(th_dia(r) for r in dias)
    )

    def linha(rotulo, celulas, i):
        bg = config.CARD if i % 2 == 0 else config.SURFACE
        return (
            f"<tr style='background:{bg};'>"
            f"<td style='{sticky} padding:9px 12px; font-weight:800; color:{config.TEXT}; background:{bg};'>{rotulo}</td>"
            + "".join(celulas) + "</tr>"
        )

    def cel_chegada(r):
        if r.chegada is None or pd.isna(r.chegada):
            return td(f"<span style='color:{mutado};'>—</span>", r.fim_semana or r.feriado)
        ok = r.chegada >= config.META_CHEGADA_ALVO
        pill = (
            f"<span style='display:inline-block; padding:3px 7px; border-radius:6px; font-weight:800; "
            f"background:{verde_bg if ok else verm_bg}; color:{verde_tx if ok else verm_tx};'>{_pct(r.chegada)}</span>"
        )
        return td(pill, r.fim_semana or r.feriado)

    def cel_simples(valor, r, casas=0, negrito=False):
        folga = r.fim_semana or r.feriado
        if valor is None or pd.isna(valor):
            return td(f"<span style='color:{mutado};'>—</span>", folga)
        peso = 800 if negrito else 600
        return td(f"<span style='font-weight:{peso}; color:{config.TEXT};'>{_num(valor, casas)}</span>", folga)

    def cel_baixa(r):
        folga = r.fim_semana or r.feriado
        if not r.baixa:
            return td("", folga)
        return td(
            f"<span style='display:inline-block; line-height:1.15; font-weight:800; color:{config.TLP_RED};'>"
            f"↓<br><span style='font-size:10px;'>Baixa</span></span>", folga,
        )

    linhas = [
        linha("CHEGADA", [cel_chegada(r) for r in dias], 0),
        linha("HC ATIVO", [cel_simples(r.hc, r) for r in dias], 1),
        linha("ATRIBUIÇÃO", [cel_simples(r.atribuicao, r) for r in dias], 2),
        linha("MÉDIA ATRIB.", [cel_simples(r.media, r, casas=2, negrito=True) for r in dias], 3),
        linha(f"ATRIBUIÇÃO BAIXA<br><span style='font-size:10px; font-weight:600; color:{mutado};'>(&lt; {limite})</span>",
              [cel_baixa(r) for r in dias], 4),
    ]

    tabela = (
        f"<table style='width:100%; border-collapse:collapse; font-size:13px; color:{config.TEXT}; text-align:center;'>"
        f"<thead><tr style='{CABECALHO_BG()}'>{cab}</tr></thead><tbody>{''.join(linhas)}</tbody></table>"
    )
    st.markdown(wrapper_tabela(tabela), unsafe_allow_html=True)
    st.markdown(
        f"<div style='margin-top:8px; font-size:12px; color:{mutado};'>"
        f"Colunas em laranja claro = fim de semana ou feriado. Chegada em verde = igual ou acima da meta de "
        f"{_num(config.META_CHEGADA_ALVO, 0)}%. Atribuição baixa = média (Atribuição ÷ HC Ativo) abaixo de {limite}."
        f"</div>",
        unsafe_allow_html=True,
    )
