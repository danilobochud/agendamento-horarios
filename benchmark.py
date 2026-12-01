"""Compara a verificação de conflito linear (O(n)) com a busca binária (O(log n))."""
import random
import time
from bisect import insort

from agendamento import ha_conflito, ha_conflito_linear


def montar_agenda(n):
    # n atendimentos de 45 min a cada 60 min (sem sobreposição), como strings comparáveis
    return [(f"{i * 60:09d}", f"{i * 60 + 45:09d}") for i in range(n)]


def medir(funcao, agenda, consultas):
    t0 = time.perf_counter()
    for ini, fim in consultas:
        funcao(agenda, ini, fim)
    return (time.perf_counter() - t0) / len(consultas) * 1e6  # microssegundos por consulta


if __name__ == "__main__":
    rng = random.Random(1)
    print(f"{'n':>8} {'linear (us)':>14} {'binaria (us)':>14} {'insort (us)':>13}")
    for n in (1_000, 10_000, 100_000):
        agenda = montar_agenda(n)
        consultas = []
        for _ in range(200):
            ini = rng.randint(0, n * 60)
            consultas.append((f"{ini:09d}", f"{ini + 30:09d}"))
        lin = medir(ha_conflito_linear, agenda, consultas)
        bin_ = medir(ha_conflito, agenda, consultas)
        copia = list(agenda)
        t0 = time.perf_counter()
        for k in range(200):
            insort(copia, (f"{n * 60 + k * 60 + 1:09d}", f"{n * 60 + k * 60 + 46:09d}"))
        ins = (time.perf_counter() - t0) / 200 * 1e6
        print(f"{n:>8} {lin:>14.2f} {bin_:>14.2f} {ins:>13.2f}")
