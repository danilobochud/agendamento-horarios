"""Agendamento de horários com detecção de conflitos.

Caso simulado: salão de beleza de pequeno porte (Studio Aurora).
Dependências: apenas a biblioteca padrão do Python 3 (sqlite3, datetime, bisect).

Uso:
    python agendamento.py            # menu interativo (banco em agenda.db)
    python agendamento.py --demo     # carrega dados fictícios e mostra um exemplo
"""
import sqlite3
import sys
from bisect import bisect_left
from datetime import date, datetime, timedelta

FMT = "%Y-%m-%d %H:%M"
ABRE, FECHA = "09:00", "19:00"  # horário de funcionamento (seg. a sáb.)


class ConflitoError(Exception):
    """O intervalo pedido se sobrepõe a um atendimento já marcado."""


class DadoInvalidoError(Exception):
    """Dado de entrada inválido (formato, horário ou cadastro inexistente)."""


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS cliente (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    telefone TEXT NOT NULL,
    consentimento_lembrete INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS profissional (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS servico (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    duracao_min INTEGER NOT NULL CHECK (duracao_min > 0)
);
CREATE TABLE IF NOT EXISTS agendamento (
    id INTEGER PRIMARY KEY,
    cliente_id INTEGER NOT NULL REFERENCES cliente(id),
    profissional_id INTEGER NOT NULL REFERENCES profissional(id),
    servico_id INTEGER NOT NULL REFERENCES servico(id),
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'agendado'
        CHECK (status IN ('agendado', 'concluido', 'faltou', 'cancelado'))
);
CREATE INDEX IF NOT EXISTS idx_ag_prof_inicio ON agendamento (profissional_id, inicio);
CREATE TABLE IF NOT EXISTS lista_espera (
    id INTEGER PRIMARY KEY,
    cliente_id INTEGER NOT NULL REFERENCES cliente(id),
    profissional_id INTEGER NOT NULL REFERENCES profissional(id),
    servico_id INTEGER NOT NULL REFERENCES servico(id),
    dia TEXT NOT NULL,
    atendida INTEGER NOT NULL DEFAULT 0
);
"""


def conectar(caminho=":memory:"):
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


# ---------------------------------------------------------------- algoritmos
def ha_conflito(intervalos, ini, fim):
    """Verifica conflito em uma lista ordenada por início e sem sobreposições.

    Os intervalos são semiabertos [ini, fim). A busca binária encontra a posição
    do novo intervalo (O(log n)); basta comparar com o sucessor e o antecessor.
    """
    i = bisect_left(intervalos, (ini, ""))
    if i < len(intervalos) and intervalos[i][0] < fim:
        return True  # o sucessor começa antes de o novo terminar
    if i > 0 and intervalos[i - 1][1] > ini:
        return True  # o antecessor termina depois de o novo começar
    return False


def ha_conflito_linear(intervalos, ini, fim):
    """Versão direta da definição (O(n)), usada em testes e na comparação."""
    return any(a < fim and b > ini for a, b in intervalos)


# ------------------------------------------------------------------ cadastros
def cadastrar_cliente(con, nome, telefone, consentimento_lembrete=False):
    nome = (nome or "").strip()
    digitos = "".join(c for c in (telefone or "") if c.isdigit())
    if not nome:
        raise DadoInvalidoError("Nome obrigatório.")
    if len(digitos) not in (10, 11):
        raise DadoInvalidoError("Telefone deve ter 10 ou 11 dígitos (com DDD).")
    cur = con.execute(
        "INSERT INTO cliente (nome, telefone, consentimento_lembrete) VALUES (?, ?, ?)",
        (nome, digitos, 1 if consentimento_lembrete else 0),
    )
    con.commit()
    return cur.lastrowid


def cadastrar_profissional(con, nome):
    cur = con.execute("INSERT INTO profissional (nome) VALUES (?)", (nome,))
    con.commit()
    return cur.lastrowid


def cadastrar_servico(con, nome, duracao_min):
    cur = con.execute(
        "INSERT INTO servico (nome, duracao_min) VALUES (?, ?)", (nome, duracao_min)
    )
    con.commit()
    return cur.lastrowid


# --------------------------------------------------------------- agendamentos
def _calcular_intervalo(con, servico_id, inicio):
    linha = con.execute(
        "SELECT duracao_min FROM servico WHERE id = ?", (servico_id,)
    ).fetchone()
    if linha is None:
        raise DadoInvalidoError("Serviço inexistente.")
    try:
        ini = datetime.strptime(inicio, FMT)
    except (TypeError, ValueError):
        raise DadoInvalidoError("Data/hora inválida. Use AAAA-MM-DD HH:MM.")
    fim = ini + timedelta(minutes=linha["duracao_min"])
    if (
        fim.date() != ini.date()
        or ini.strftime("%H:%M") < ABRE
        or fim.strftime("%H:%M") > FECHA
    ):
        raise DadoInvalidoError(f"Fora do horário de funcionamento ({ABRE} às {FECHA}).")
    return ini.strftime(FMT), fim.strftime(FMT)


def _checar_conflito(con, profissional_id, ini, fim, ignorar_id=None):
    dia = ini[:10]
    linhas = con.execute(
        "SELECT inicio, fim FROM agendamento "
        "WHERE profissional_id = ? AND status = 'agendado' "
        "AND inicio >= ? AND inicio <= ? AND id IS NOT ? ORDER BY inicio",
        (profissional_id, dia + " 00:00", dia + " 23:59", ignorar_id),
    ).fetchall()
    intervalos = [(r["inicio"], r["fim"]) for r in linhas]
    if ha_conflito(intervalos, ini, fim):
        raise ConflitoError("Horário indisponível: há sobreposição com outro atendimento.")


def marcar(con, cliente_id, profissional_id, servico_id, inicio):
    ini, fim = _calcular_intervalo(con, servico_id, inicio)
    con.execute("BEGIN IMMEDIATE")
    try:
        _checar_conflito(con, profissional_id, ini, fim)
        cur = con.execute(
            "INSERT INTO agendamento (cliente_id, profissional_id, servico_id, inicio, fim) "
            "VALUES (?, ?, ?, ?, ?)",
            (cliente_id, profissional_id, servico_id, ini, fim),
        )
        con.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        con.rollback()
        raise DadoInvalidoError("Cliente, profissional ou serviço inexistente.")
    except Exception:
        con.rollback()
        raise


def remarcar(con, agendamento_id, novo_inicio):
    ag = con.execute("SELECT * FROM agendamento WHERE id = ?", (agendamento_id,)).fetchone()
    if ag is None or ag["status"] != "agendado":
        raise DadoInvalidoError("Só é possível remarcar atendimentos com status agendado.")
    ini, fim = _calcular_intervalo(con, ag["servico_id"], novo_inicio)
    con.execute("BEGIN IMMEDIATE")
    try:
        _checar_conflito(con, ag["profissional_id"], ini, fim, ignorar_id=agendamento_id)
        con.execute(
            "UPDATE agendamento SET inicio = ?, fim = ? WHERE id = ?",
            (ini, fim, agendamento_id),
        )
        con.commit()
    except Exception:
        con.rollback()
        raise


def cancelar(con, agendamento_id):
    """Cancela e devolve a oferta para o primeiro da lista de espera (ou None)."""
    ag = con.execute("SELECT * FROM agendamento WHERE id = ?", (agendamento_id,)).fetchone()
    if ag is None or ag["status"] != "agendado":
        raise DadoInvalidoError("Só é possível cancelar atendimentos com status agendado.")
    con.execute("UPDATE agendamento SET status = 'cancelado' WHERE id = ?", (agendamento_id,))
    con.commit()
    duracao = int(
        (datetime.strptime(ag["fim"], FMT) - datetime.strptime(ag["inicio"], FMT)).total_seconds() // 60
    )
    espera = con.execute(
        "SELECT le.id, le.cliente_id, le.servico_id FROM lista_espera le "
        "JOIN servico s ON s.id = le.servico_id "
        "WHERE le.profissional_id = ? AND le.dia = ? AND le.atendida = 0 "
        "AND s.duracao_min <= ? ORDER BY le.id LIMIT 1",
        (ag["profissional_id"], ag["inicio"][:10], duracao),
    ).fetchone()
    if espera is None:
        return None
    return {
        "espera_id": espera["id"],
        "cliente_id": espera["cliente_id"],
        "servico_id": espera["servico_id"],
        "profissional_id": ag["profissional_id"],
        "inicio": ag["inicio"],
    }


def entrar_na_lista_espera(con, cliente_id, profissional_id, servico_id, dia):
    cur = con.execute(
        "INSERT INTO lista_espera (cliente_id, profissional_id, servico_id, dia) "
        "VALUES (?, ?, ?, ?)",
        (cliente_id, profissional_id, servico_id, dia),
    )
    con.commit()
    return cur.lastrowid


def aceitar_oferta(con, oferta):
    ag_id = marcar(
        con, oferta["cliente_id"], oferta["profissional_id"], oferta["servico_id"], oferta["inicio"]
    )
    con.execute("UPDATE lista_espera SET atendida = 1 WHERE id = ?", (oferta["espera_id"],))
    con.commit()
    return ag_id


def registrar_comparecimento(con, agendamento_id, compareceu):
    status = "concluido" if compareceu else "faltou"
    cur = con.execute(
        "UPDATE agendamento SET status = ? WHERE id = ? AND status = 'agendado'",
        (status, agendamento_id),
    )
    con.commit()
    if cur.rowcount == 0:
        raise DadoInvalidoError("Atendimento inexistente ou já encerrado.")


# ------------------------------------------------------------------ consultas
def agenda_do_dia(con, dia, profissional_id=None):
    sql = (
        "SELECT a.id, a.inicio, a.fim, a.status, c.nome AS cliente, p.nome AS profissional, "
        "s.nome AS servico FROM agendamento a "
        "JOIN cliente c ON c.id = a.cliente_id "
        "JOIN profissional p ON p.id = a.profissional_id "
        "JOIN servico s ON s.id = a.servico_id "
        "WHERE a.inicio >= ? AND a.inicio <= ? AND a.status != 'cancelado'"
    )
    params = [dia + " 00:00", dia + " 23:59"]
    if profissional_id is not None:
        sql += " AND a.profissional_id = ?"
        params.append(profissional_id)
    return con.execute(sql + " ORDER BY a.profissional_id, a.inicio", params).fetchall()


def relatorio_faltas(con, de, ate):
    """Conta atendimentos encerrados no período e calcula a taxa de faltas."""
    linhas = con.execute(
        "SELECT status, COUNT(*) AS n FROM agendamento "
        "WHERE inicio >= ? AND inicio <= ? GROUP BY status",
        (de + " 00:00", ate + " 23:59"),
    ).fetchall()
    cont = {r["status"]: r["n"] for r in linhas}
    encerrados = cont.get("concluido", 0) + cont.get("faltou", 0)
    taxa = cont.get("faltou", 0) / encerrados if encerrados else None
    return {"contagem": cont, "taxa_faltas": taxa}


def lembretes_para_amanha(con, hoje):
    """Gera os textos dos lembretes (somente de clientes que consentiram).

    O programa apenas gera as mensagens; o envio fica a cargo do estabelecimento.
    """
    amanha = (hoje + timedelta(days=1)).strftime("%Y-%m-%d")
    linhas = con.execute(
        "SELECT c.nome, c.telefone, a.inicio, s.nome AS servico, p.nome AS profissional "
        "FROM agendamento a JOIN cliente c ON c.id = a.cliente_id "
        "JOIN servico s ON s.id = a.servico_id "
        "JOIN profissional p ON p.id = a.profissional_id "
        "WHERE a.status = 'agendado' AND c.consentimento_lembrete = 1 "
        "AND a.inicio >= ? AND a.inicio <= ? ORDER BY a.inicio",
        (amanha + " 00:00", amanha + " 23:59"),
    ).fetchall()
    return [
        (
            r["telefone"],
            f"Olá, {r['nome'].split()[0]}! Lembrete: {r['servico']} amanhã às "
            f"{r['inicio'][11:]} com {r['profissional']}. Para remarcar, responda esta mensagem.",
        )
        for r in linhas
    ]


# ------------------------------------------------------------------ interface
def popular_base_inicial(con):
    if con.execute("SELECT COUNT(*) FROM profissional").fetchone()[0] == 0:
        for nome in ("Ana", "Bruno", "Carla"):
            cadastrar_profissional(con, nome)
        for nome, dur in (
            ("Corte feminino", 60),
            ("Corte masculino", 30),
            ("Escova", 45),
            ("Manicure", 40),
            ("Coloração", 120),
        ):
            cadastrar_servico(con, nome, dur)


def _listar(con, tabela, extra=""):
    for r in con.execute(f"SELECT * FROM {tabela}"):
        print(f"  {r['id']}: {r['nome']}{extra and ' (' + str(r[extra]) + ' min)'}")


def _pedir_int(texto):
    try:
        return int(input(texto))
    except ValueError:
        raise DadoInvalidoError("Digite um número inteiro.")


def menu(con):
    opcoes = (
        "\n1) Cadastrar cliente  2) Marcar atendimento  3) Ver agenda do dia\n"
        "4) Cancelar atendimento  5) Registrar comparecimento  6) Relatório de faltas  0) Sair\n> "
    )
    while True:
        try:
            op = input(opcoes).strip()
            if op == "0":
                break
            elif op == "1":
                nome = input("Nome: ")
                tel = input("Telefone com DDD: ")
                ok = input("Autoriza lembretes por mensagem? (s/n): ").lower() == "s"
                print("Cliente cadastrado, id", cadastrar_cliente(con, nome, tel, ok))
            elif op == "2":
                _listar(con, "profissional")
                prof = _pedir_int("Profissional (id): ")
                _listar(con, "servico", "duracao_min")
                serv = _pedir_int("Serviço (id): ")
                cli = _pedir_int("Cliente (id): ")
                ini = input("Início (AAAA-MM-DD HH:MM): ")
                print("Atendimento marcado, id", marcar(con, cli, prof, serv, ini))
            elif op == "3":
                dia = input("Dia (AAAA-MM-DD): ")
                for r in agenda_do_dia(con, dia):
                    print(f"  [{r['id']}] {r['inicio'][11:]}-{r['fim'][11:]} {r['profissional']}: "
                          f"{r['cliente']} - {r['servico']} ({r['status']})")
            elif op == "4":
                oferta = cancelar(con, _pedir_int("Id do atendimento: "))
                print("Atendimento cancelado.")
                if oferta:
                    print(f"Há cliente na lista de espera (id {oferta['cliente_id']}) para ocupar "
                          f"o horário de {oferta['inicio']}.")
                    if input("Marcar agora? (s/n): ").lower() == "s":
                        print("Marcado, id", aceitar_oferta(con, oferta))
            elif op == "5":
                ag = _pedir_int("Id do atendimento: ")
                registrar_comparecimento(con, ag, input("Compareceu? (s/n): ").lower() == "s")
                print("Registrado.")
            elif op == "6":
                rel = relatorio_faltas(con, input("De (AAAA-MM-DD): "), input("Até (AAAA-MM-DD): "))
                taxa = rel["taxa_faltas"]
                print("Contagem:", rel["contagem"])
                print("Taxa de faltas:", "sem dados" if taxa is None else f"{taxa:.1%}")
            else:
                print("Opção inválida.")
        except (DadoInvalidoError, ConflitoError) as erro:
            print("Erro:", erro)


def demo():
    con = conectar()
    popular_base_inicial(con)
    c1 = cadastrar_cliente(con, "Cliente Teste Um", "(19) 90000-0001", True)
    c2 = cadastrar_cliente(con, "Cliente Teste Dois", "(19) 90000-0002", True)
    dia = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")
    print("Marcando 10:00 (Corte feminino, 60 min) com a Ana ->", marcar(con, c1, 1, 1, f"{dia} 10:00"))
    try:
        marcar(con, c2, 1, 2, f"{dia} 10:30")
    except ConflitoError as erro:
        print("Tentativa às 10:30 ->", erro)
    print("Marcando 11:00 (limite exato) ->", marcar(con, c2, 1, 2, f"{dia} 11:00"))
    for r in agenda_do_dia(con, dia):
        print(" ", r["inicio"][11:], "-", r["fim"][11:], r["profissional"], r["cliente"], r["servico"])
    for tel, msg in lembretes_para_amanha(con, date.today()):
        print("Lembrete para", tel, "->", msg)


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo()
    else:
        conexao = conectar("agenda.db")
        popular_base_inicial(conexao)
        menu(conexao)
