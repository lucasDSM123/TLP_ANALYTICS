"""
Matriz diária do mês (dias nas COLUNAS) da aba "Acumulado Mês".

Visão: para um grupo (Estado/Cluster/Supervisor) e um mês, uma coluna por dia do
calendário com as linhas

    CHEGADA          = % Dentro da Janela do dia (services.chegada)
    HC ATIVO         = Técnicos do dia (mesma regra do Dashboard: BA/TT/MSK)
    ATRIBUIÇÃO       = Caixa Total do dia (Total - Suspensa - Cancelada)
    MÉDIA ATRIB.     = Atribuição / HC Ativo
    ATRIBUIÇÃO BAIXA = média do dia < config.LIMITE_ATRIBUICAO_BAIXA (4,01)

e quatro KPIs no topo (Média de Chegada, HC Ativo Médio, Total de Atribuições e
Dias com Atribuição Baixa).

NÃO recalcula nada da base: recebe a série diária que a aba já calcula
(services.grupos.serie_diaria_por_grupo + services.chegada.serie_diaria_percentual_dentro),
então os números batem com as demais tabelas da aba.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

import pandas as pd

import config

DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

# Feriados nacionais de data fixa: (mês, dia) -> nome.
_FERIADOS_FIXOS = {
    (1, 1): "Confraternização Universal",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalho",
    (9, 7): "Independência",
    (10, 12): "Nossa Sra. Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamação da República",
    (11, 20): "Consciência Negra",
    (12, 25): "Natal",
}


def _pascoa(ano: int) -> date:
    """Domingo de Páscoa (algoritmo gregoriano anônimo)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def feriados(ano: int) -> dict[date, str]:
    """Feriados considerados na média de HC: nacionais fixos + Sexta-feira Santa +
    os extras de config.FERIADOS_EXTRAS ({date: nome} — feriados estaduais/municipais,
    Carnaval, Corpus Christi etc., conforme a operação)."""
    mapa = {date(ano, m, d): nome for (m, d), nome in _FERIADOS_FIXOS.items()}
    mapa[_pascoa(ano) - timedelta(days=2)] = "Sexta-feira Santa"
    for dia, nome in getattr(config, "FERIADOS_EXTRAS", {}).items():
        if dia.year == ano:
            mapa[dia] = nome
    return mapa


def montar_matriz_diaria(serie_dia: pd.DataFrame, ano: int, mes: int) -> pd.DataFrame:
    """Uma linha por dia do calendário de (ano, mes).

    `serie_dia`: série do grupo com colunas Data (date), Técnicos, Caixa Total,
    Atribuição e, opcionalmente, '% Chegada' (0–100). Dias sem dado ficam com
    `tem_dado=False` e valores nulos (a tabela mostra "—").
    """
    fer = feriados(ano)
    ultimo_dia = calendar.monthrange(ano, mes)[1]

    por_dia = {}
    if serie_dia is not None and not serie_dia.empty:
        for _, r in serie_dia.iterrows():
            d = r["Data"]
            d = d.date() if hasattr(d, "date") and not isinstance(d, date) else d
            por_dia[d] = r

    tem_chegada_col = serie_dia is not None and "% Chegada" in serie_dia.columns
    linhas = []
    for n in range(1, ultimo_dia + 1):
        d = date(ano, mes, n)
        r = por_dia.get(d)
        hc = int(r["Técnicos"]) if r is not None and pd.notna(r["Técnicos"]) else None
        caixa = int(r["Caixa Total"]) if r is not None and pd.notna(r["Caixa Total"]) else None
        tem_dado = bool(hc) or bool(caixa)
        media = None
        if tem_dado and hc:
            media = round(float(caixa or 0) / hc, 2)
        chegada = None
        if tem_chegada_col and r is not None and pd.notna(r["% Chegada"]):
            chegada = float(r["% Chegada"])
        fim_semana = d.weekday() >= 5
        linhas.append({
            "Data": d,
            "dia_semana": DIAS_SEMANA[d.weekday()],
            "fim_semana": fim_semana,
            "feriado": fer.get(d, ""),
            "util": (not fim_semana) and d not in fer,
            "tem_dado": tem_dado,
            "chegada": chegada,
            "hc": hc if tem_dado else None,
            "atribuicao": caixa if tem_dado else None,
            "media": media,
            "baixa": media is not None and media < config.LIMITE_ATRIBUICAO_BAIXA,
        })
    return pd.DataFrame(linhas)


def kpis_matriz(matriz: pd.DataFrame, pct_chegada_geral: float | None = None) -> dict:
    """KPIs do topo.

    - chegada_media: % Dentro da Janela de TODO o período (dentro ÷ avaliadas — a mesma
      conta da coluna '% Chegada' do Total do mês). Sem ele, cai para a média simples dos dias.
    - hc_medio: média do HC Ativo só de segunda a sexta, sem feriados, nos dias com dado.
    - dias_uteis: quantos dias entraram nessa média.
    - total_atribuicoes: soma da Atribuição (Caixa Total) de todos os dias do mês.
    - dias_baixa: dias com média de atribuição < LIMITE_ATRIBUICAO_BAIXA.
    """
    com_dado = matriz[matriz["tem_dado"]]
    uteis = com_dado[com_dado["util"] & com_dado["hc"].notna() & (com_dado["hc"] > 0)]

    chegada = pct_chegada_geral
    if chegada is None:
        diarias = matriz["chegada"].dropna()
        chegada = float(diarias.mean()) if not diarias.empty else None

    return {
        "chegada_media": chegada,
        "hc_medio": float(uteis["hc"].mean()) if not uteis.empty else None,
        "dias_uteis": int(len(uteis)),
        "total_atribuicoes": int(com_dado["atribuicao"].fillna(0).sum()),
        "dias_baixa": int(matriz["baixa"].sum()),
    }
