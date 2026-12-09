"""
REFAZ o congelamento de um mês a partir da planilha tratada daquele mês (sem tocar na base ao vivo).

Quando usar: o mês foi congelado com buraco (ex.: Novembro/2026 sem o dia 17) e você tem agora a
planilha completa dele. O script recalcula Estado, Cluster e Supervisor dia a dia (com a mesma regra
do site) e regrava SÓ o mês em `fechamento_congelado`, tudo ou nada. O indicador de chegada não faz
parte das métricas persistidas nesse congelamento.
Não envia nada para a tabela da base ao vivo.

Uso (na pasta do projeto):
    python refazer_congelamento.py "caminho/da/base_do_mes.xlsx" 2026 11 --dry-run   # só compara
    python refazer_congelamento.py caminho/da/base_do_mes.xlsx 2026 11             # grava

A planilha precisa ter o mês inteiro (aba "Zeus Tratada", coluna Data dd/mm/aa). Linhas de outros
meses são ignoradas. Números cadastrados à mão (historico_mensal.py / historico_diario/*.json)
continuam tendo prioridade sobre este congelamento na tela.
"""
import argparse
import calendar
import sys

import pandas as pd

from services.congelamento_automatico import (
    MIN_DIAS, _calcular_linhas, _datas, _engine, _gravar, criar_tabela, ler_congelado,
)


def _ler(caminho: str) -> pd.DataFrame:
    xls = pd.ExcelFile(caminho)
    aba = "Zeus Tratada" if "Zeus Tratada" in xls.sheet_names else xls.sheet_names[0]
    return xls.parse(aba)


def _totais_estado(linhas: pd.DataFrame) -> pd.DataFrame:
    est = linhas[linhas["nivel"] == "Estado"]
    return est.groupby("grupo")[["concluida", "improdutiva", "tecnicos"]].sum()


def main() -> int:
    ap = argparse.ArgumentParser(description="Refaz o congelamento de um mês a partir da planilha completa.")
    ap.add_argument("caminho")
    ap.add_argument("ano", type=int)
    ap.add_argument("mes", type=int)
    ap.add_argument("--dry-run", action="store_true", help="não grava; mostra o novo x o que está congelado")
    ap.add_argument("--forcar", action="store_true", help=f"permite gravar mesmo com menos de {MIN_DIAS} dias")
    a = ap.parse_args()

    base = _ler(a.caminho)
    datas = _datas(base["Data"])
    mes_df = base[(datas.dt.year == a.ano) & (datas.dt.month == a.mes)].copy()
    if mes_df.empty:
        print(f"[ERRO] Nenhuma linha de {a.mes:02d}/{a.ano} em {a.caminho}.")
        return 1
    if "numero_atividade" in mes_df.columns:
        mes_df = mes_df.drop_duplicates(subset=["numero_atividade"], keep="last")

    dias = sorted(_datas(mes_df["Data"]).dt.day.unique())
    ultimo = calendar.monthrange(a.ano, a.mes)[1]
    faltando = [d for d in range(1, ultimo + 1) if d not in set(dias)]
    print(f"Planilha de {a.mes:02d}/{a.ano}: {len(mes_df)} linhas, {len(dias)}/{ultimo} dias"
          + (f" — SEM dado nos dias {faltando}" if faltando else " — todos os dias presentes"))
    if len(dias) < MIN_DIAS and not a.forcar:
        print(f"[ERRO] Só {len(dias)} dias (mínimo {MIN_DIAS}). Use --forcar se for isso mesmo.")
        return 1

    novas = _calcular_linhas(mes_df, a.ano, a.mes)
    if novas.empty:
        print("[ERRO] Não foi possível calcular o fechamento (faltam colunas na planilha?).")
        return 1
    n_novo = _totais_estado(novas)

    antigo = ler_congelado(a.ano, a.mes)
    print("\nEstado | Concluída (congelado hoje -> novo) | Improdutiva | Técnicos")
    for uf, r in n_novo.iterrows():
        if antigo and uf in (antigo.get("Estado") or {}):
            o = antigo["Estado"][uf][["Concluída", "Improdutiva", "Técnicos"]].sum()
            print(f"  {uf}: {int(o['Concluída']):,} -> {int(r['concluida']):,} | "
                  f"{int(o['Improdutiva']):,} -> {int(r['improdutiva']):,} | "
                  f"{int(o['Técnicos']):,} -> {int(r['tecnicos']):,}".replace(",", "."))
        else:
            print(f"  {uf}: (não estava congelado) -> Concluída {int(r['concluida']):,}".replace(",", "."))
    if a.dry_run:
        print("--dry-run: nada foi gravado.")
        return 0
    engine = _engine()
    criar_tabela(engine)
    _gravar(engine, a.ano, a.mes, novas)
    print(f"OK: {a.mes:02d}/{a.ano} refeito: {len(novas)} registros gravados em fechamento_congelado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
