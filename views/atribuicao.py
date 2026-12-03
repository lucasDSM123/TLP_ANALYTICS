import pandas as pd
import streamlit as st

import config
from components.cards import card
from components.header import secao_titulo
from components.print_button import area_com_print
from components.tabela_atribuicao import tabela_quadro, tabela_resumo_dias
from services.atribuicao import (
    ATIVIDADES_POR_HC, REGRAS, calcular_quadro, carregar_atividades,
    carregar_mapeamento, fora_do_quadro, hoje_local, horarios_do_quadro, montar_atividades,
    recursos_sem_cadastro, rotulo_dia, tecnicos_sem_perfil,
)
from services.atribuicao_congelada import HORAS_CONGELAMENTO, ler_anterior


@st.cache_data(show_spinner=False, ttl=300)
def _mapeamento():
    return carregar_mapeamento()


@st.cache_data(show_spinner=False, ttl=300)
def _congelada_anterior(estado: str, hoje, hora: int):
    """Matriz congelada às `hora` (7 ou 18) do dia anterior (D-1) — vazia se ainda não houve congelamento."""
    return ler_anterior(estado, hoje, hora=hora)


def _dd_mm(dia) -> str:
    return dia.strftime("%d/%m")


def _leg(titulo: str, data: str, hora: str) -> dict:
    """Legenda do "Copiar imagem". Aqui a data é a do(s) dia(s) planejado(s) — a aba não usa o
    filtro de Data do topo e olha só para o futuro, então não há "FECHAMENTO"."""
    return {
        "legenda_template": "{titulo} | {data} {hora}",
        "legenda_vars": {"titulo": titulo, "data": data, "hora_auto": hora},
    }


def render(df, indicadores):
    secao_titulo(
        "Atribuição",
        f"HC necessário para atender a demanda de hoje e dos próximos 2 dias "
        f"(1 técnico = {ATIVIDADES_POR_HC:g} atividades/dia)",
    )

    # Hoje vem da base Zeus tratada (a mesma do Dashboard); os dias futuros vêm do OFSC.
    # `df` aqui é a base inteira, sem os filtros do topo.
    hoje = hoje_local()
    ofsc = carregar_atividades()
    ativ = montar_atividades(df, ofsc, _mapeamento(), hoje)
    if ativ.empty:
        st.warning(
            "Ainda não há dados de Atribuição no banco. Rode o `atribuição.py` (baixa os arquivos do OFSC) "
            "e depois o `upload_atribuicao.py`."
        )
        return

    dias = sorted(d for d in ativ["dia"].unique() if d >= hoje)[:3]
    if not dias:
        st.warning(
            f"Os dados de Atribuição estão desatualizados (último dia carregado: "
            f"{max(ativ['dia']).strftime('%d/%m/%Y')}). Rode o `atribuição.py` e o `upload_atribuicao.py` de novo."
        )
        return

    ativ = ativ[ativ["dia"].isin(dias)]
    gerado = str(ofsc["gerado_em"].max()) if not ofsc.empty and "gerado_em" in ofsc.columns else ""
    fontes = ativ.groupby("dia")["fonte"].first().to_dict() if "fonte" in ativ.columns else {}
    dias_zeus = [rotulo_dia(d) for d in dias if fontes.get(d) == "Zeus"]
    hora = gerado[-5:] if len(gerado) >= 5 else ""
    periodo = f"{_dd_mm(dias[0])} a {dias[-1].strftime('%d/%m/%Y')}" if len(dias) > 1 else dias[0].strftime("%d/%m/%Y")

    estado = st.radio("Estado", list(REGRAS), horizontal=True, key="atribuicao_estado")
    regra = REGRAS[estado]
    st.caption(
        f"Base OFSC gerada em {gerado or '—'}" + (f" · {', '.join(dias_zeus)} pela base Zeus tratada (igual ao Dashboard)" if dias_zeus else "") + f" · Demanda = atividades de {', '.join(sorted(regra['contar_demanda']))} "
        f"por bucket · HC = HC ATIVO do Dashboard (técnicos TLP com Perfil Técnico: BA = ⌊MSK/2 + BA⌋, TT = ⌈MSK/2 + TT⌉) · HC NEC = demanda ÷ {ATIVIDADES_POR_HC:g} "
        f"(arredondado pra cima) · GAP = HC NEC − HC (positivo = faltam técnicos; negativo = sobra) · "
        f"ATRIB. = atividades por técnico. Nos dias futuros o HC ainda é baixo porque os técnicos "
        f"não foram todos alocados. Atividades canceladas e suspensas são ignoradas. As colunas são a Janela de Serviço da atividade (janela inteira, não só o início; "
        f"janelas novas ganham coluna própria; janela vazia ou ilegível entra em SLA). Nas linhas de bucket aparece só o nº de "
        f"atividades; nos totais, atividades / HC da janela = atividades por técnico e o GAP da janela "
        f"(atividades − HC, com 1 atividade por técnico por janela; positivo = faltam técnicos naquela janela)."
    )

    # Mesmas colunas de janela nos 3 dias (padrão + qualquer janela nova com atividade no estado).
    horarios = horarios_do_quadro(ativ[ativ["estado"] == estado])
    quadros = [(f"{rotulo_dia(d)} · {_dd_mm(d)}", calcular_quadro(ativ[ativ["dia"] == d], estado, horarios)) for d in dias]

    # Congeladas D-1 (não acumula: só o dia anterior fica guardado):
    #   • D-1 · 7h  = como a atribuição de ontem COMEÇOU (matriz de ontem às 07:00)
    #   • D-1 · 18h = como ela TERMINOU (matriz de ontem às 18:00)
    # Entram antes do D0 ao vivo — que continua volátil — nos cards, no resumo e nas abas de detalhe.
    dias_quadros = list(dias)  # dia de cada quadro, na mesma ordem de `quadros`
    sufixos_leg = [""] * len(dias)  # texto extra da legenda do "Copiar imagem" de cada quadro
    avisos = []
    inseridos = 0
    for hora_f in sorted(HORAS_CONGELAMENTO):
        c = _congelada_anterior(estado, hoje, hora_f)
        if not c:
            avisos.append(f"{hora_f}h: ainda não congelada")
            continue
        q_c = c["quadro"]
        q_c.attrs["horarios"] = c["horarios"]
        dia_c = c["dia"]
        nome = "D-1" if (hoje - dia_c).days == 1 else "Último fechamento"
        quadros.insert(inseridos, (f"{nome} · {_dd_mm(dia_c)} ({hora_f}h)", q_c))
        dias_quadros.insert(inseridos, dia_c)
        sufixos_leg.insert(inseridos, f" (CONGELADA {hora_f}H)")
        avisos.append(f"{nome} {hora_f}h: congelada em {c['congelado_em']}")
        inseridos += 1
    st.caption("🧊 D-1 congelado (início x fim da atribuição de ontem) — " + " · ".join(avisos)
               + ". Não muda mais; gravado pelo `congelar_atribuicao.py` após as atualizações das 7h e das 18h. "
               "D0, D+1 e D+2 seguem ao vivo.")

    # --------------------------------------------------------------
    # Resumo: HC necessário por dia (cards) + por cluster (tabela)
    # --------------------------------------------------------------
    with area_com_print(
        f"atribuicao_resumo_{estado}", nome_arquivo=f"atribuicao_resumo_{estado}",
        **_leg(f"ATRIBUIÇÃO {estado} - HC NECESSÁRIO {rotulo_dia(dias[0])} A {rotulo_dia(dias[-1])}", periodo, hora),
    ):
        colunas = st.columns(len(quadros))
        for col, (rotulo, q) in zip(colunas, quadros):
            total = q.iloc[-1]
            gap = int(total["GAP"])
            with col:
                card(
                    f"HC necessário · {rotulo}", int(total["HC_NEC"]),
                    color=config.TLP_RED if gap > 0 else "#15803D",
                    subtitle=f"{int(total['TOTAL'])} atividades · HC atual {int(total['HC'])} · GAP {gap:+d}",
                    icon="🧑\u200d💼",
                )
        st.markdown("<br>", unsafe_allow_html=True)
        tabela_resumo_dias(quadros)

    # --------------------------------------------------------------
    # Detalhe por dia: bucket × horário
    # --------------------------------------------------------------
    secao_titulo("Detalhe por bucket", "Atividades por janela de serviço, HC atual, GAP e HC necessário")
    abas = st.tabs([rotulo for rotulo, _ in quadros])
    for aba, d, sufixo, (rotulo, q) in zip(abas, dias_quadros, sufixos_leg, quadros):
        with aba:
            with area_com_print(
                f"atribuicao_quadro_{estado}_{rotulo}", nome_arquivo=f"atribuicao_{estado}_{d.isoformat()}{sufixo.strip().replace(' ', '_').strip('()')}",
                **_leg(f"ATRIBUIÇÃO {rotulo_dia(d)} - {estado}" + sufixo, d.strftime("%d/%m/%Y"), hora),
            ):
                tabela_quadro(q)

    # --------------------------------------------------------------
    # Conferência: o que a conta deixa de fora (a planilha também deixava, em silêncio)
    # --------------------------------------------------------------
    with st.expander("Conferência dos dados (o que não entrou na conta)"):
        sem = recursos_sem_cadastro(ativ)
        if sem.empty:
            st.success("Todos os técnicos estão na tabela de Recursos.")
        else:
            st.warning(
                f"{len(sem)} técnico(s) sem cadastro em Recursos — as atividades deles NÃO entram na demanda. "
                "Inclua no `data/Mapeamento_Atribuicao.xlsx` (aba Recursos) e rode o upload de novo."
            )
            st.dataframe(sem.rename(columns={"recurso": "Recurso", "estado": "Estado", "atividades": "Atividades"}),
                         hide_index=True, use_container_width=True)

        sem_perfil = tecnicos_sem_perfil(ativ[ativ["estado"] == estado])
        if not sem_perfil.empty:
            st.info(
                f"{len(sem_perfil)} técnico(s) TLP sem Perfil Técnico na base Zeus — o Dashboard não os conta no HC ATIVO, "
                "então a Atribuição também não (inclui recursos de bucket marcados como TLP):"
            )
            st.dataframe(sem_perfil.rename(columns={"recurso": "Recurso", "estado": "Estado", "atividades": "Atividades"}),
                         hide_index=True, use_container_width=True)

        for d in dias:
            fora = fora_do_quadro(ativ[ativ["dia"] == d], estado)
            if fora.empty:
                continue
            st.markdown(
                f"**{rotulo_dia(d)} · {_dd_mm(d)}** — {int(fora['atividades'].sum())} atividades que contam na demanda de "
                f"{estado}, mas caem num bucket que não aparece no quadro (cidade sem bucket cadastrado, ou bucket de outra regional):"
            )
            st.dataframe(fora.rename(columns={"bucket": "Bucket", "cidade": "Cidade", "atividades": "Atividades"}),
                         hide_index=True, use_container_width=True)