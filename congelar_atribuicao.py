"""
Congela a matriz de Atribuição nas atualizações das 07:00 e das 18:00.

    • 18:00 → no dia seguinte aparece na aba como "D-1 · dd/mm (18h)".
    • 07:00 → aparece no mesmo dia como "D0 · dd/mm (7h)", ao lado do D0 ao vivo.

Roda DEPOIS de cada atualização (ex.: Agendador do Windows às 07:10 e às 18:10, ou no fim do
orquestrador Zeus desses horários). Lê do Neon a base Zeus tratada + as atividades do OFSC, monta a
matriz de HOJE (RS e SC) exatamente como a aba mostra e grava em `atribuicao_congelamentos`.
Só os 2 últimos dias de cada horário ficam guardados.

Uso:
    python congelar_atribuicao.py                 # escolhe o horário pelo relógio (>=18h → 18h; >=7h → 7h)
    python congelar_atribuicao.py --hora 7        # congela o das 7h (só depois das 07:00)
    python congelar_atribuicao.py --hora 18       # congela o das 18h (só depois das 18:00)
    python congelar_atribuicao.py --hora 18 --forcar   # ignora o relógio e SOBRESCREVE o de hoje
    python congelar_atribuicao.py --dry-run       # mostra o que seria congelado, sem gravar
Se aquele horário de hoje já foi congelado, não troca (use --forcar para refazer).
"""
import argparse
import sys

import config
from services.atribuicao import (
    REGRAS, agora_local, calcular_quadro, carregar_atividades_sem_cache, carregar_mapeamento,
    horarios_do_quadro, montar_atividades,
)
from services.atribuicao_congelada import HORAS_CONGELAMENTO, congelar, ja_congelado


def _hora_pelo_relogio(agora) -> int | None:
    """Maior horário de congelamento que já passou hoje (18 depois das 18h; 7 depois das 7h)."""
    passadas = [h for h in HORAS_CONGELAMENTO if agora.hour >= h]
    return max(passadas) if passadas else None


def executar(hora: int | None, forcar: bool, dry_run: bool) -> bool:
    agora = agora_local()
    hoje = agora.date()

    if hora is None:
        hora = _hora_pelo_relogio(agora)
        if hora is None:
            print(f"[AVISO] Ainda são {agora:%H:%M}: o primeiro congelamento do dia é às {min(HORAS_CONGELAMENTO):02d}:00. "
                  "Use --hora ... --forcar para testar antes.")
            return False
    elif hora not in HORAS_CONGELAMENTO:
        print(f"[ERRO] --hora deve ser um de {list(HORAS_CONGELAMENTO)}.")
        return False

    if not forcar and agora.hour < hora:
        print(f"[AVISO] Ainda são {agora:%H:%M}: o congelamento é da atualização das {hora:02d}:00. "
              "Rode depois desse horário (ou use --forcar).")
        return False

    if not forcar and not dry_run and ja_congelado(hoje, hora):
        print(f"✅ A matriz das {hora:02d}:00 de {hoje:%d/%m/%Y} já foi congelada — nada a fazer (use --forcar para refazer).")
        return True

    from services.database import ler_dados_do_neon  # import tardio: precisa do .env

    print("📖 Lendo a base Zeus e as atividades do OFSC no Neon ...")
    zeus = ler_dados_do_neon(config.DATABASE_TABLE)
    ofsc = carregar_atividades_sem_cache()
    ativ = montar_atividades(zeus, ofsc, carregar_mapeamento(), hoje)
    dia = ativ[ativ["dia"] == hoje]
    if dia.empty:
        print(f"[ERRO] Sem atividades de hoje ({hoje:%d/%m/%Y}) — a base Zeus das {hora:02d}:00 já subiu?")
        return False

    quadros = {}
    for uf in REGRAS:
        d_uf = dia[dia["estado"] == uf]
        q = calcular_quadro(dia, uf, horarios_do_quadro(d_uf))
        quadros[uf] = q
        t = q.iloc[-1]
        print(f"   {uf}: {int(t['TOTAL'])} atividades → {int(t['HC_NEC'])} HC necessário (HC atual {int(t['HC'])}, GAP {int(t['GAP']):+d})")

    if dry_run:
        print("🧪 --dry-run: nada foi gravado.")
        return True

    n = congelar(hoje, hora, quadros, congelado_em=f"{agora:%d/%m/%Y %H:%M}", sobrescrever=forcar)
    destino = "amanhã aparece como D-1" if hora == max(HORAS_CONGELAMENTO) else "já aparece hoje como D0 (7h)"
    print(f"🧊 Matriz das {hora:02d}:00 de {hoje:%d/%m/%Y} congelada ({n} estado(s) gravado(s)); {destino}.")
    return True


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Congela a matriz de Atribuição das atualizações das 07:00 e 18:00.")
    ap.add_argument("--hora", type=int, choices=list(HORAS_CONGELAMENTO), help="7 ou 18 (padrão: pelo relógio)")
    ap.add_argument("--forcar", action="store_true", help="ignora o relógio e sobrescreve o congelamento de hoje")
    ap.add_argument("--dry-run", action="store_true", help="não grava, só mostra")
    args = ap.parse_args()
    sys.exit(0 if executar(args.hora, args.forcar, args.dry_run) else 1)
