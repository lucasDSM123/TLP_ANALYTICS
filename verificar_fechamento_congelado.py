"""
Auditoria dos meses congelados AUTOMATICAMENTE (tabela `fechamento_congelado` do Neon).

Para cada mês congelado mostra: quando foi congelado, quantos dias tem, quais dias do mês ficaram
SEM dado, os totais por Estado (Concluída, Improdutiva, Técnicos, Eficácia) e se Estado, Cluster e
Supervisor "fecham" entre si (a soma de Concluída tem que ser igual nos três níveis; Supervisor
pode diferir um pouco se houver linhas sem supervisor). Também avisa se o mês tem número cadastrado
à mão (historico_mensal.py / historico_diario/*.json), que vence o automático na tela.

Uso (na pasta do projeto):
    python verificar_fechamento_congelado.py
"""
import calendar

import pandas as pd
from sqlalchemy import text

TABELA = "fechamento_congelado"
MIN_DIAS = 20  # mesmo mínimo do congelamento automático


def auditar(engine, manual=lambda ano, mes: False) -> list[str]:
    """Devolve as linhas do relatório (e `problemas` embutidos com ⚠️)."""
    with engine.connect() as conn:
        try:
            df = pd.read_sql(text(f"SELECT * FROM {TABELA}"), conn)
        except Exception as e:  # tabela inexistente
            return [f"⚠️ Tabela {TABELA} não encontrada/ilegível ({str(e).splitlines()[0][:120]}). "
                    "Nenhum mês foi congelado automaticamente."]
    if df.empty:
        return [f"⚠️ A tabela {TABELA} existe, mas está vazia: nenhum mês congelado automaticamente."]

    out = []
    for (ano, mes), m in df.groupby(["ano", "mes"]):
        ultimo = calendar.monthrange(int(ano), int(mes))[1]
        nivel_dias = m[m["nivel"] == "Estado"] if (m["nivel"] == "Estado").any() else m
        dias = sorted(nivel_dias["dia"].unique())  # dias do total por Estado
        faltando = [d for d in range(1, ultimo + 1) if d not in set(dias)]
        em = pd.to_datetime(m["congelado_em"]).max() if "congelado_em" in m.columns else None
        out.append(f"\n=== {int(mes):02d}/{int(ano)} — congelado em {em:%d/%m/%Y %H:%M}" if em is not None
                   else f"\n=== {int(mes):02d}/{int(ano)}")
        out.append(f"   dias com dado: {len(dias)}/{ultimo} (de {min(dias)} a {max(dias)})"
                   + (f" | SEM dado nos dias: {faltando}" if faltando else " | todos os dias presentes"))
        if len(dias) < MIN_DIAS:
            out.append(f"   ⚠️ menos de {MIN_DIAS} dias: mês provavelmente congelado incompleto.")
        if faltando and max(dias) < ultimo:
            out.append(f"   ⚠️ o último dia congelado ({max(dias)}) é anterior ao fim do mês ({ultimo}).")
        if manual(int(ano), int(mes)):
            out.append("   ℹ️ existe número cadastrado à mão para este mês — ele VENCE o automático na tela.")

        tot = {}
        for nivel, n in m.groupby("nivel"):
            tot[nivel] = int(n["concluida"].sum())
        est = m[m["nivel"] == "Estado"].groupby("grupo")[["concluida", "improdutiva", "tecnicos"]].sum()
        for uf, r in est.iterrows():
            ef = r["concluida"] / (r["concluida"] + r["improdutiva"]) if (r["concluida"] + r["improdutiva"]) else 0
            out.append(f"   {uf}: Concluída {int(r['concluida']):,} | Improdutiva {int(r['improdutiva']):,} | "
                       f"Técnicos {int(r['tecnicos']):,} | Eficácia {ef:.1%}".replace(",", "."))
        base = tot.get("Estado")
        for nivel, v in tot.items():
            if nivel == "Estado" or base is None:
                continue
            dif = v - base
            marca = "✅" if dif == 0 else "⚠️"
            out.append(f"   {marca} soma de Concluída — Estado {base:,} x {nivel} {v:,} (dif. {dif:+,})".replace(",", "."))
    return out


def main():
    from services.database import obter_engine

    def _manual(ano, mes):
        from services import historico_mensal as h
        return (ano, mes) in h._HISTORICO or h._carregar_diario(ano, mes) is not None

    for linha in auditar(obter_engine(), _manual):
        print(linha)


if __name__ == "__main__":
    main()
