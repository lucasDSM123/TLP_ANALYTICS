"""
Aba "Atribuição": quantos técnicos (HC) são necessários para atender a demanda
de hoje (D0) e dos próximos dois dias (D+1, D+2).

Reproduz a planilha "Planejamento_Presença_D0" (abas RS e SC):

    • Demanda  = nº de atividades por BUCKET e HORÁRIO (08H30, 09H30, 10H30, 14H,
                 15H, 16H e SLA = atividade sem janela definida), contando só os
                 recursos definidos em REGRAS[estado]["contar_demanda"] (TLP e
                 BUCKET TLP — mesma base tratada do Dashboard) e ignorando as
                 atividades Canceladas e Suspensas (STATUS_IGNORADOS).
    • HC       = técnicos TLP DISTINTOS com atividade no bucket naquele dia,
                 IGNORANDO as atividades Canceladas (técnico que só tem atividade
                 cancelada no bucket não entra no HC dele — igual ao Dashboard).
    • HC NEC   = ROUNDUP(demanda / 4)        (4 atividades por técnico/dia —
                 config.META_ATRIBUICAO_ALVO)
    • GAP      = ROUNDDOWN(demanda / 4 - HC)  (negativo = sobra de técnicos).
    • Atribuição = demanda / HC (atividades por técnico hoje).

Os dados vêm da tabela `atribuicao_atividades` (gravada pelo upload_atribuicao.py,
a partir dos arquivos que o atribuição.py baixa do OFSC).
"""
from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import streamlit as st

import config
from services.database import ler_dados_do_neon

TABELA = "atribuicao_atividades"
MAPEAMENTO_PADRAO = Path("data") / "Mapeamento_Atribuicao.xlsx"
FUSO = "America/Sao_Paulo"

# Colunas do quadro = Janela de Serviço da atividade (a mesma coluna "Janela" da base Zeus tratada).
# HORARIOS_PADRAO são as janelas que sempre aparecem. Qualquer OUTRA janela válida ("HH:MM - HH:MM",
# ex.: "09:00 - 11:00", "10:00 - 12:00", "15:30 - 17:30") ganha coluna própria sozinha assim que tiver
# atividade no período — não precisa mexer no código quando entrar janela nova. Janela vazia ou
# ilegível cai em SLA (sempre a última coluna).
SLA = "SLA"
HORARIOS_PADRAO = ["08:30 - 10:30", "09:30 - 11:30", "10:30 - 12:30", "12:30 - 18:00",
                   "14:00 - 16:00", "15:00 - 17:00", "16:00 - 18:00", SLA]
HORARIOS = HORARIOS_PADRAO  # nome antigo, mantido por compatibilidade
ATIVIDADES_POR_HC = config.META_ATRIBUICAO_ALVO  # 4 atividades por técnico/dia
# Capacidade por HORÁRIO (célula de cada janela do quadro): um técnico atende 1 atividade por
# janela. O GAP do horário = atividades - HC do horário (positivo = faltam técnicos naquele
# horário). A planilha só tem GAP por dia (4 atividades/técnico); este é novo.
ATIVIDADES_POR_HC_HORARIO = 1
CONTAR_HC = {"TLP"}  # só técnico TLP entra no HC (bucket/Vivo/RS Telecom não)

# Quem entra na DEMANDA em cada estado. Igual ao Dashboard, que lê a base Zeus já tratada
# (só o que é nosso: Contratada = TLP e BUCKET TLP), tanto no SC quanto no RS. A planilha
# antiga somava também VIVO e RS TELECOM no SC; pra voltar a esse comportamento, inclua
# "VIVO" e "RS TELECOM" no conjunto do SC.
# GAP: "baixo" = ROUNDDOWN (trunca em direção a zero) — é o que a planilha usa no RS
# inteiro e em Joinville/Chapecó/Lages. Só Blumenau e Florianópolis (SC) usam ROUNDUP
# na planilha, o que parece sobra de edição; aqui ficou tudo igual. Pra voltar ao
# comportamento da planilha, troque para "cima".
REGRAS = {
    "RS": {"contar_demanda": {"TLP", "BUCKET TLP"}, "gap": "baixo"},
    "SC": {"contar_demanda": {"TLP", "BUCKET TLP"}, "gap": "baixo"},
}

# Status que não contam (o Dashboard também desconta: CAIXA TOTAL = total - Suspensa - Cancelada).
STATUS_IGNORADOS = {"CANCELADA", "CANCELADO", "SUSPENSA", "SUSPENSO"}

# O OFSC às vezes traz o estado por extenso; normaliza para a sigla usada em REGRAS.
ESTADOS_SIGLA = {
    "SANTA CATARINA": "SC",
    "RIO GRANDE DO SUL": "RS",
    "PARANA": "PR",
}
COLUNAS_STATUS = ("Status", "Status da Atividade")

# Ordem/agrupamento das linhas (cluster -> buckets), igual às abas da planilha.
LAYOUT = {
    "RS": [
        ("CANOAS", ["ALVORADA", "CACHOEIRINHA", "CANOAS", "ESTEIO", "GRAVATAI"]),
        ("PORTO ALEGRE", ["PORTO ALEGRE", "VIAMAO"]),
    ],
    "SC": [
        ("BLUMENAU", ["BLUMENAU", "CAMBORIU", "ITAJAI", "NAVEGANTES", "BRUSQUE", "RIO DO SUL", "POMERODE"]),
        ("FLORIANOPOLIS", ["BGC / SOO / PAC", "IMA / GRP", "CUA / YCA", "TUBARAO"]),
        ("JOINVILLE", ["JOINVILLE", "MAFRA", "SAO BENTO DO SUL", "JARAGUA DO SUL"]),
        ("CHAPECÓ", ["CHAPECO", "CAPINZAL", "CONCORDIA", "FRAIBURGO"]),
        ("LAGES", ["LAGES"]),
    ],
}

SEM_CADASTRO = "SEM CADASTRO"

# Status que NÃO entram no HC (só Cancelada; Suspensa continua contando, como no Dashboard).
STATUS_FORA_DO_HC = {"CANCELADA", "CANCELADO"}


# ------------------------------------------------------------------
# Preparo (usado pelo upload_atribuicao.py)
# ------------------------------------------------------------------

def _norm(valor) -> str:
    return "" if valor is None or pd.isna(valor) else str(valor).strip().upper()


def _sem_acento(valor) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", _norm(valor)) if unicodedata.category(c) != "Mn")


def _sigla_estado(valor) -> str:
    """SANTA CATARINA / Santa Catarina -> SC; RIO GRANDE DO SUL -> RS; PARANÁ -> PR; o resto fica igual."""
    v = _sem_acento(valor)
    return ESTADOS_SIGLA.get(v, v)


def _ativas(df: pd.DataFrame) -> pd.DataFrame:
    """Tira as atividades Canceladas/Suspensas (se a coluna status existir — dados antigos não têm)."""
    if "status" not in df.columns:
        return df
    return df[~df["status"].map(_sem_acento).isin(STATUS_IGNORADOS)]


def _sem_canceladas(df: pd.DataFrame) -> pd.DataFrame:
    """Tira só as atividades Canceladas (usado no HC; a demanda continua usando _ativas)."""
    if "status" not in df.columns:
        return df
    return df[~df["status"].map(_sem_acento).isin(STATUS_FORA_DO_HC)]


def _rotulo_janela(valor) -> str:
    """Normaliza a Janela de Serviço ("15 - 17", "8:30-10:30", "09 - 11"...) para o rótulo da coluna
    do quadro ("15:00 - 17:00"). Janela vazia, ilegível ou com horário inválido vira "SLA"."""
    import re
    v = "" if pd.isna(valor) else str(valor).strip()
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*-\s*(\d{1,2})(?::(\d{2}))?", v)
    if not m:
        return SLA
    h1, m1, h2, m2 = m.groups()
    ini = int(h1) * 60 + int(m1 or 0)
    fim = int(h2) * 60 + int(m2 or 0)
    if int(h1) > 23 or int(h2) > 24 or int(m1 or 0) > 59 or int(m2 or 0) > 59 or fim <= ini:
        return SLA
    return f"{int(h1):02d}:{m1 or '00'} - {int(h2):02d}:{m2 or '00'}"


def _chave_horario(rotulo: str) -> tuple:
    """Ordem cronológica das colunas: pelo início, depois pelo fim; SLA por último."""
    if rotulo == SLA:
        return (1, 0, 0)
    ini, fim = (p.strip() for p in rotulo.split("-"))
    minutos = lambda t: int(t[:2]) * 60 + int(t[3:5])
    return (0, minutos(ini), minutos(fim))


def horarios_do_quadro(ativ: pd.DataFrame | None = None) -> list[str]:
    """Colunas do quadro: as janelas padrão + qualquer outra janela que tenha atividade em `ativ`
    (todas as linhas passadas, de todos os dias/estados que se queira comparar), em ordem cronológica
    e com SLA no fim. Passe o MESMO `ativ` para todos os dias pra os quadros ficarem com as mesmas colunas."""
    extras: set[str] = set()
    if ativ is not None and not ativ.empty and "horario" in ativ.columns:
        extras = set(ativ["horario"].dropna().astype(str)) - set(HORARIOS_PADRAO)
    return sorted(set(HORARIOS_PADRAO) | extras, key=_chave_horario)


def hc_dashboard(tecnicos: pd.DataFrame) -> int:
    """HC ATIVO exatamente como o Dashboard (services/indicadores.py::_hc_real_calc):
    BA = ROUNDDOWN(MSK/2 + BA), TT = ROUNDUP(MSK/2 + TT), HC = BA + TT, com MSK/BA/TT = técnicos
    distintos com aquele Perfil Técnico. Quem está sem perfil não entra (como no Dashboard).
    Se não houver nenhum perfil (base sem a coluna), cai para técnicos distintos."""
    if tecnicos.empty:
        return 0
    if "perfil" not in tecnicos.columns or not tecnicos["perfil"].map(_norm).ne("").any():
        return int(tecnicos["_k"].nunique())
    perfil = tecnicos["perfil"].map(_norm)
    msk, ba, tt = (tecnicos.loc[perfil == p, "_k"].nunique() for p in ("MSK", "BA", "TT"))
    return int(math.floor(msk / 2 + ba) + math.ceil(msk / 2 + tt))


def perfis_por_tecnico(zeus: pd.DataFrame) -> dict[str, str]:
    """Técnico -> Perfil Técnico mais recente na base Zeus tratada (Contratada = TLP). Serve para os
    dias futuros, que só existem no OFSC e não têm perfil."""
    cols = {"Técnico", "Perfil Técnico", "Contratada", "Data"}
    if zeus is None or zeus.empty or not cols <= set(zeus.columns):
        return {}
    t = zeus[(zeus["Contratada"].map(_norm) == "TLP") & zeus["Perfil Técnico"].notna()].copy()
    t["_d"] = pd.to_datetime(t["Data"], errors="coerce", dayfirst=True)
    t = t.sort_values("_d").drop_duplicates(subset=["Técnico"], keep="last")
    return {_norm(r["Técnico"]): _norm(r["Perfil Técnico"]) for _, r in t.iterrows()}


def atividades_da_zeus(zeus: pd.DataFrame, mapa: dict) -> pd.DataFrame:
    """Base Zeus tratada (a mesma do Dashboard) no formato do quadro: dia, estado, status, recurso,
    cidade, janela, horario, contar, cluster, bucket, perfil. Janela já vem pronta na coluna Janela."""
    cols = {"Técnico", "Cidade", "Estado", "Data", "Janela", "Status", "Contratada"}
    if zeus is None or zeus.empty or not cols <= set(zeus.columns):
        return pd.DataFrame()
    out = pd.DataFrame(index=zeus.index)
    out["dia"] = pd.to_datetime(zeus["Data"], errors="coerce", dayfirst=True).dt.date
    out["estado"] = zeus["Estado"].map(_sigla_estado)
    out["status"] = zeus["Status"].fillna("").astype(str).str.strip()
    out["recurso"] = zeus["Técnico"].fillna("").astype(str).str.strip()
    out["cidade"] = zeus["Cidade"].map(_norm)
    out["janela"] = zeus["Janela"].fillna("").astype(str).str.strip()
    out["horario"] = out["janela"].map(_rotulo_janela)
    out["contar"] = zeus["Contratada"].map(_norm)
    cb = out["cidade"].map(mapa["cidades"])
    out["cluster"] = cb.map(lambda t: t[0] if isinstance(t, tuple) else "")
    out["bucket"] = cb.map(lambda t: t[1] if isinstance(t, tuple) else "")
    out["perfil"] = zeus["Perfil Técnico"] if "Perfil Técnico" in zeus.columns else None
    out["fonte"] = "Zeus"
    return out[out["dia"].notna()].reset_index(drop=True)


def combinar_fontes(ofsc: pd.DataFrame, zeus_ativ: pd.DataFrame, perfis: dict, hoje) -> pd.DataFrame:
    """Dia de hoje (e anteriores) vem da base Zeus tratada, igual ao Dashboard; dias futuros (ou hoje, se a
    Zeus ainda não tem linhas dele) vêm do OFSC, com o perfil do técnico buscado na Zeus."""
    partes = []
    dias_zeus = set()
    if zeus_ativ is not None and not zeus_ativ.empty:
        z = zeus_ativ[zeus_ativ["dia"] <= hoje]
        dias_zeus = set(z["dia"].unique())
        partes.append(z)
    if ofsc is not None and not ofsc.empty:
        o = ofsc[~ofsc["dia"].isin(dias_zeus)].copy()
        o["perfil"] = o["recurso"].map(lambda r: perfis.get(_norm(r)))
        o["fonte"] = "OFSC"
        partes.append(o)
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()


def carregar_mapeamento(caminho: str | Path = MAPEAMENTO_PADRAO) -> dict:
    """Lê as tabelas de apoio (as mesmas da aba PROCV da planilha):
    Cidades (cidade -> cluster/bucket), Janelas (janela -> horário) e
    Recursos (técnico/bucket -> TLP, VIVO, RS TELECOM, BUCKET TLP...)."""
    cid = pd.read_excel(caminho, sheet_name="Cidades")
    jan = pd.read_excel(caminho, sheet_name="Janelas")
    rec = pd.read_excel(caminho, sheet_name="Recursos")

    cidades: dict[str, tuple[str, str]] = {}
    for r in cid.itertuples(index=False):
        cidades.setdefault(_norm(r.CIDADE), (str(r.CLUSTER).strip(), str(r.BUCKET).strip()))
    janelas = {str(r.JANELA).strip(): str(r.TIME).strip() for r in jan.itertuples(index=False)}
    recursos: dict[str, str] = {}
    for r in rec.itertuples(index=False):  # 1ª ocorrência vence (igual ao PROCV/VLOOKUP)
        recursos.setdefault(_norm(r.RECURSO), _norm(r.CONTAR))
    return {"cidades": cidades, "janelas": janelas, "recursos": recursos}


def preparar_atividades(raw: pd.DataFrame, mapa: dict) -> pd.DataFrame:
    """Do relatório bruto do OFSC (uma linha por atividade) para o formato enxuto
    usado na aba: dia, estado, recurso, cidade, cluster, bucket, janela, horario, contar."""
    obrigatorias = ["Recurso", "Janela de Serviço", "Cidade", "Estado", "Data Agendada para Execução"]
    faltando = [c for c in obrigatorias if c not in raw.columns]
    if faltando:
        raise ValueError(f"Colunas ausentes no relatório do OFSC: {faltando}")

    out = pd.DataFrame(index=raw.index)
    out["dia"] = pd.to_datetime(raw["Data Agendada para Execução"], errors="coerce", dayfirst=True).dt.date
    out["estado"] = raw["Estado"].map(_sigla_estado)
    col_status = next((c for c in COLUNAS_STATUS if c in raw.columns), None)
    out["status"] = raw[col_status].fillna("").astype(str).str.strip() if col_status else ""
    out["recurso"] = raw["Recurso"].fillna("").astype(str).str.strip()
    out["cidade"] = raw["Cidade"].map(_norm)
    out["janela"] = raw["Janela de Serviço"].fillna("").astype(str).str.strip()
    # Janela fora do padrão (ou vazia) = SLA.
    out["horario"] = out["janela"].map(_rotulo_janela)
    out["contar"] = out["recurso"].map(lambda r: mapa["recursos"].get(_norm(r), SEM_CADASTRO))
    cb = out["cidade"].map(mapa["cidades"])
    out["cluster"] = cb.map(lambda t: t[0] if isinstance(t, tuple) else "")
    out["bucket"] = cb.map(lambda t: t[1] if isinstance(t, tuple) else "")
    return out[out["dia"].notna()].reset_index(drop=True)


# ------------------------------------------------------------------
# Leitura (site)
# ------------------------------------------------------------------

@st.cache_data(show_spinner=False, ttl=300)
def carregar_atividades() -> pd.DataFrame:
    """Atividades dos próximos dias gravadas no Neon (vazio se ainda não houve upload)."""
    return carregar_atividades_sem_cache()


def carregar_atividades_sem_cache() -> pd.DataFrame:
    """Mesma leitura de `carregar_atividades`, sem o cache do Streamlit (scripts como o congelar_atribuicao.py)."""
    try:
        df = ler_dados_do_neon(TABELA)
    except Exception:
        return pd.DataFrame()
    if df.empty:
        return df
    df["dia"] = pd.to_datetime(df["dia"], errors="coerce").dt.date
    df["estado"] = df["estado"].map(_sigla_estado)  # linhas gravadas antes da normalização
    df["horario"] = df["janela"].map(_rotulo_janela)  # linhas gravadas com o rótulo antigo (08H30...)
    return df.dropna(subset=["dia"])


def agora_local() -> pd.Timestamp:
    """Data/hora atual no fuso de Brasília (sem timezone)."""
    return pd.Timestamp.now(tz=FUSO).tz_localize(None)


def hoje_local():
    return agora_local().date()


def montar_atividades(zeus: pd.DataFrame, ofsc: pd.DataFrame, mapa: dict, hoje) -> pd.DataFrame:
    """Atividades que alimentam o quadro: hoje (e antes) vem da base Zeus tratada (igual ao Dashboard);
    dias futuros vêm do OFSC. Usado pela aba Atribuição e pelo congelamento das 18:00 — os dois
    enxergam exatamente os mesmos números."""
    return combinar_fontes(ofsc, atividades_da_zeus(zeus, mapa), perfis_por_tecnico(zeus), hoje)


def rotulo_dia(dia) -> str:
    """D0 / D+1 / D+2 em relação a hoje (fuso de Brasília)."""
    delta = (dia - hoje_local()).days
    return "D0" if delta == 0 else (f"D+{delta}" if delta > 0 else f"D{delta}")


# ------------------------------------------------------------------
# Cálculo
# ------------------------------------------------------------------

def _arredonda_gap(valor: float, modo: str) -> int:
    # Mesmo comportamento do Excel: ROUNDDOWN trunca em direção a zero;
    # ROUNDUP afasta de zero.
    if modo == "baixo":
        return math.trunc(valor)
    return int(math.copysign(math.ceil(abs(valor)), valor)) if valor else 0


def _gap_horario(atividades: int, hc: int) -> int:
    return int(math.ceil(atividades / ATIVIDADES_POR_HC_HORARIO)) - int(hc)


def _linha(tipo: str, cluster: str, bucket: str, vals: list[int], hc: int, gap_modo: str,
           hc_horario: list[int], horarios: list[str]) -> dict:
    total = int(sum(vals))
    esperado = total / ATIVIDADES_POR_HC
    linha = {"tipo": tipo, "cluster": cluster, "bucket": bucket}
    linha.update(dict(zip(horarios, (int(v) for v in vals))))
    for h, v, hc_h in zip(horarios, vals, hc_horario):
        linha[f"HC_{h}"] = int(hc_h)
        linha[f"GAP_{h}"] = _gap_horario(int(v), int(hc_h))
    linha.update({
        "TOTAL": total,
        "HC": int(hc),
        "GAP": _arredonda_gap(esperado - hc, gap_modo),
        "HC_NEC": int(math.ceil(esperado)),
        "ATRIB": (total / hc) if hc else 0.0,
    })
    return linha


def _somar(tipo: str, cluster: str, filhos: list[dict], horarios: list[str],
           hc_distinto: int | None = None) -> dict:
    linha = {"tipo": tipo, "cluster": cluster, "bucket": ""}
    colunas_horario = [f"{p}_{h}" for h in horarios for p in ("HC", "GAP")]
    for col in horarios + colunas_horario + ["TOTAL", "HC", "GAP", "HC_NEC"]:
        linha[col] = int(sum(f[col] for f in filhos))
    if hc_distinto is not None:
        duplicados = linha["HC"] - int(hc_distinto)
        linha["HC"] = int(hc_distinto)
        linha["GAP"] += duplicados
    linha["ATRIB"] = (linha["TOTAL"] / linha["HC"]) if linha["HC"] else 0.0
    return linha


def calcular_quadro(ativ_dia: pd.DataFrame, estado: str, horarios: list[str] | None = None) -> pd.DataFrame:
    """Quadro de um estado num dia: uma linha por bucket, subtotal por cluster e
    TOTAL GERAL. Colunas: tipo (bucket|cluster|geral), cluster, bucket, uma por janela
    (`horarios`), TOTAL, HC, GAP, HC_NEC, ATRIB. Sem `horarios`, usa as janelas padrão
    + as que aparecem nas atividades do dia (ver `horarios_do_quadro`)."""
    regra = REGRAS[estado]
    if horarios is None:
        horarios = horarios_do_quadro(ativ_dia)
    a = ativ_dia[ativ_dia["estado"] == estado]
    ativas = _ativas(a)
    demanda = ativas[ativas["contar"].isin(regra["contar_demanda"])]
    # HC total: igual ao Dashboard — ignora atividades Canceladas (técnico só com cancelada não conta).
    tecnicos = _sem_canceladas(a)
    tecnicos = tecnicos[tecnicos["contar"].isin(CONTAR_HC)].assign(_k=lambda d: d["recurso"].map(_norm))
    # HC por janela: só quem tem atividade ativa naquela janela.
    tecnicos_ativos = ativas[ativas["contar"].isin(CONTAR_HC)].assign(_k=lambda d: d["recurso"].map(_norm))

    cont = (demanda.groupby(["bucket", "horario"]).size().unstack(fill_value=0)
            .reindex(columns=horarios, fill_value=0))
    hcs = {b: hc_dashboard(g) for b, g in tecnicos.groupby("bucket")}
    # HC por janela: mesma fórmula, só com quem tem atividade ativa naquela janela, no bucket.
    hcs_horario = {(b, h): hc_dashboard(g) for (b, h), g in tecnicos_ativos.groupby(["bucket", "horario"])}

    linhas: list[dict] = []
    buckets_linhas: list[dict] = []
    for cluster, buckets in LAYOUT[estado]:
        filhos = []
        for b in buckets:
            vals = [cont.loc[b, h] if b in cont.index else 0 for h in horarios]
            hc_h = [hcs_horario.get((b, h), 0) for h in horarios]
            filhos.append(_linha("bucket", cluster, b, vals, int(hcs.get(b, 0)), regra["gap"], hc_h, horarios))
        hc_cluster = hc_dashboard(tecnicos[tecnicos["bucket"].isin(buckets)])
        linhas += filhos + [_somar("cluster", cluster, filhos, horarios, hc_cluster)]
        buckets_linhas += filhos
    todos_buckets = [b for _, bs in LAYOUT[estado] for b in bs]
    hc_geral = hc_dashboard(tecnicos[tecnicos["bucket"].isin(todos_buckets)])
    linhas.append(_somar("geral", "TOTAL GERAL", buckets_linhas, horarios, hc_geral))
    quadro = pd.DataFrame(linhas)
    quadro.attrs["horarios"] = list(horarios)  # a tabela lê as colunas daqui
    return quadro


def fora_do_quadro(ativ_dia: pd.DataFrame, estado: str) -> pd.DataFrame:
    """Atividades que contam na demanda mas caem num bucket que NÃO aparece no quadro
    (a planilha também as ignora em silêncio) — ex.: cidade sem bucket cadastrado."""
    regra = REGRAS[estado]
    a = _ativas(ativ_dia)
    a = a[(a["estado"] == estado) & a["contar"].isin(regra["contar_demanda"])]
    no_quadro = {b for _, bs in LAYOUT[estado] for b in bs}
    f = a[~a["bucket"].isin(no_quadro)]
    if f.empty:
        return pd.DataFrame(columns=["bucket", "cidade", "atividades"])
    return (f.assign(bucket=f["bucket"].replace("", "(cidade sem bucket)"))
            .groupby(["bucket", "cidade"]).size().reset_index(name="atividades")
            .sort_values("atividades", ascending=False))


def recursos_sem_cadastro(ativ_dia: pd.DataFrame) -> pd.DataFrame:
    """Técnicos que não estão na tabela de Recursos — a planilha dá #N/A e a atividade
    some da contagem sem aviso."""
    f = _ativas(ativ_dia)
    f = f[f["contar"] == SEM_CADASTRO]
    if f.empty:
        return pd.DataFrame(columns=["recurso", "estado", "atividades"])
    return (f.groupby(["recurso", "estado"]).size().reset_index(name="atividades")
            .sort_values("atividades", ascending=False))

def tecnicos_sem_perfil(ativ_dia: pd.DataFrame) -> pd.DataFrame:
    """Técnicos TLP sem Perfil Técnico: o Dashboard não os conta no HC ATIVO, então a Atribuição também não."""
    if ativ_dia.empty or "perfil" not in ativ_dia.columns:
        return pd.DataFrame(columns=["recurso", "estado", "atividades"])
    f = ativ_dia[(ativ_dia["contar"] == "TLP") & ativ_dia["perfil"].map(_norm).eq("")]
    if f.empty:
        return pd.DataFrame(columns=["recurso", "estado", "atividades"])
    return (f.groupby(["recurso", "estado"]).size().reset_index(name="atividades")
            .sort_values("atividades", ascending=False))