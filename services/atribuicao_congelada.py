"""
Matrizes de Atribuição "congeladas" nas atualizações das 07:00 e das 18:00.

Duas fotos por dia, gravadas pelo `congelar_atribuicao.py` logo depois de cada atualização:
    • 18:00 → a matriz de HOJE no fim do dia. No dia seguinte a aba mostra como "D-1 · dd/mm (18h)".
    • 07:00 → a matriz de HOJE logo cedo. A aba mostra como "D0 · dd/mm (7h)", ao lado do D0 ao vivo,
      para comparar como o dia começou x como está agora.

Não acumula histórico: de cada horário ficam só os 2 dias mais recentes (o exibido + o recém-gravado);
o resto é apagado a cada congelamento.

Tabela no Neon (criada sozinha na primeira vez): atribuicao_congelamentos
    dia date | hora int (7 ou 18) | estado text | congelado_em text | horarios text (json) | quadro text (json)
    PRIMARY KEY (dia, hora, estado)
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
from sqlalchemy import text

TABELA = "atribuicao_congelamentos"
HORAS_CONGELAMENTO = (7, 18)  # horas (Brasília) das atualizações que são congeladas
HORA_CONGELAMENTO = 18  # nome antigo: o fechamento do dia (D-1)
DIAS_GUARDADOS_POR_HORA = 2  # exibido + recém-gravado

_DDL = f"""
CREATE TABLE IF NOT EXISTS {TABELA} (
    dia date NOT NULL,
    hora integer NOT NULL,
    estado text NOT NULL,
    congelado_em text NOT NULL,
    horarios text NOT NULL,
    quadro text NOT NULL,
    PRIMARY KEY (dia, hora, estado)
)
"""


def _engine(engine=None):
    if engine is not None:
        return engine
    from services.database import obter_engine  # import tardio: testes usam engine próprio
    return obter_engine()


def _serializar(quadro: pd.DataFrame) -> str:
    return quadro.to_json(orient="split", force_ascii=False)


def _desserializar(texto: str, horarios: list[str]) -> pd.DataFrame:
    obj = json.loads(texto)
    quadro = pd.DataFrame(obj["data"], columns=obj["columns"])  # sem inferir datas nos nomes de coluna
    quadro.attrs["horarios"] = list(horarios)
    return quadro


def ja_congelado(dia: date, hora: int, engine=None) -> bool:
    """Já existe o congelamento de `hora` em `dia` (para qualquer estado)?"""
    eng = _engine(engine)
    with eng.begin() as conn:
        conn.execute(text(_DDL))
        n = conn.execute(text(f"SELECT COUNT(*) FROM {TABELA} WHERE dia = :d AND hora = :h"),
                         {"d": dia, "h": hora}).scalar()
    return bool(n)


def congelar(dia: date, hora: int, quadros: dict[str, pd.DataFrame], congelado_em: str,
             sobrescrever: bool = False, engine=None) -> int:
    """Grava a matriz de cada estado em `quadros` ({"RS": df, "SC": df}) como o congelamento de `hora`
    em `dia`. Sem `sobrescrever`, não troca um que já exista. Depois apaga os dias antigos desse horário
    (mantém só os DIAS_GUARDADOS_POR_HORA mais recentes). Devolve quantos estados foram gravados."""
    eng = _engine(engine)
    acao = (
        "DO UPDATE SET congelado_em = EXCLUDED.congelado_em, horarios = EXCLUDED.horarios, quadro = EXCLUDED.quadro"
        if sobrescrever else "DO NOTHING"
    )
    gravados = 0
    with eng.begin() as conn:
        conn.execute(text(_DDL))
        for estado, quadro in quadros.items():
            r = conn.execute(
                text(
                    f"INSERT INTO {TABELA} (dia, hora, estado, congelado_em, horarios, quadro) "
                    f"VALUES (:dia, :hora, :estado, :em, :hor, :quadro) ON CONFLICT (dia, hora, estado) {acao}"
                ),
                {
                    "dia": dia, "hora": hora, "estado": estado, "em": congelado_em,
                    "hor": json.dumps(quadro.attrs.get("horarios", []), ensure_ascii=False),
                    "quadro": _serializar(quadro),
                },
            )
            gravados += max(r.rowcount, 0)
        conn.execute(text(
            f"DELETE FROM {TABELA} WHERE hora = :h AND dia NOT IN "
            f"(SELECT dia FROM (SELECT DISTINCT dia FROM {TABELA} WHERE hora = :h "
            f"ORDER BY dia DESC LIMIT {DIAS_GUARDADOS_POR_HORA}) t)"
        ), {"h": hora})
    return gravados


def _ler(estado: str, hora: int, filtro_dia: str, ordem: str, hoje: date, engine=None) -> dict | None:
    try:
        eng = _engine(engine)
        with eng.connect() as conn:
            linha = conn.execute(
                text(f"SELECT dia, congelado_em, horarios, quadro FROM {TABELA} "
                     f"WHERE estado = :e AND hora = :hr AND dia {filtro_dia} :h ORDER BY dia {ordem} LIMIT 1"),
                {"e": estado, "hr": hora, "h": hoje},
            ).fetchone()
    except Exception:  # tabela ainda não existe / banco indisponível: a aba segue sem o congelado
        return None
    if not linha:
        return None
    dia, congelado_em, horarios, quadro = linha
    horarios = json.loads(horarios)
    return {
        "dia": pd.to_datetime(dia).date(),
        "hora": hora,
        "congelado_em": congelado_em,
        "horarios": horarios,
        "quadro": _desserializar(quadro, horarios),
    }


def ler_anterior(estado: str, hoje: date, hora: int = HORA_CONGELAMENTO, engine=None) -> dict | None:
    """Congelamento de `hora` mais recente ANTES de `hoje` — com hora=18, o D-1 (ontem às 18:00).
    Devolve {"dia", "hora", "congelado_em", "horarios", "quadro"} ou None se não houver (ou se der erro)."""
    return _ler(estado, hora, "<", "DESC", hoje, engine)


def ler_do_dia(estado: str, hoje: date, hora: int = 7, engine=None) -> dict | None:
    """Congelamento de `hora` feito no próprio dia `hoje` (ex.: a matriz das 7:00 de hoje) ou None."""
    return _ler(estado, hora, "=", "DESC", hoje, engine)
