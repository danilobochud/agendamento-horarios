import random
import unittest
from datetime import date

from agendamento import (
    ConflitoError, DadoInvalidoError, aceitar_oferta, agenda_do_dia, cadastrar_cliente,
    cadastrar_profissional, cadastrar_servico, cancelar, conectar, entrar_na_lista_espera,
    ha_conflito, ha_conflito_linear, lembretes_para_amanha, marcar, registrar_comparecimento,
    relatorio_faltas, remarcar,
)

DIA = "2026-12-15"


class BaseTeste(unittest.TestCase):
    def setUp(self):
        self.con = conectar()
        self.ana = cadastrar_profissional(self.con, "Ana")
        self.bruno = cadastrar_profissional(self.con, "Bruno")
        self.corte = cadastrar_servico(self.con, "Corte feminino", 60)
        self.curto = cadastrar_servico(self.con, "Corte masculino", 30)
        self.longo = cadastrar_servico(self.con, "Coloração", 120)
        self.c1 = cadastrar_cliente(self.con, "Cliente Um", "(19) 90000-0001", True)
        self.c2 = cadastrar_cliente(self.con, "Cliente Dois", "(19) 90000-0002", False)
        self.c3 = cadastrar_cliente(self.con, "Cliente Tres", "(19) 90000-0003", True)


class TesteMarcacao(BaseTeste):
    def test_marcacao_sem_conflito(self):
        self.assertIsInstance(marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00"), int)

    def test_conflitos_de_todos_os_tipos(self):
        marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")  # 10:00-11:00
        casos = {
            "identico": (self.corte, "10:00"),
            "sobrepoe_inicio": (self.corte, "09:30"),
            "sobrepoe_fim": (self.corte, "10:30"),
            "contido": (self.curto, "10:15"),
            "contem": (self.longo, "09:30"),
        }
        for nome, (serv, hora) in casos.items():
            with self.subTest(nome):
                with self.assertRaises(ConflitoError):
                    marcar(self.con, self.c2, self.ana, serv, f"{DIA} {hora}")

    def test_limites_exatos_nao_conflitam(self):
        marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")  # 10:00-11:00
        marcar(self.con, self.c2, self.ana, self.curto, f"{DIA} 11:00")  # começa quando termina
        marcar(self.con, self.c3, self.ana, self.curto, f"{DIA} 09:30")  # termina quando começa

    def test_outro_profissional_no_mesmo_horario(self):
        marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")
        marcar(self.con, self.c2, self.bruno, self.corte, f"{DIA} 10:00")

    def test_cancelado_libera_horario(self):
        ag = marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")
        cancelar(self.con, ag)
        marcar(self.con, self.c2, self.ana, self.corte, f"{DIA} 10:00")

    def test_entradas_invalidas(self):
        with self.assertRaises(DadoInvalidoError):
            marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 08:30")  # antes de abrir
        with self.assertRaises(DadoInvalidoError):
            marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 18:30")  # passa do fechamento
        with self.assertRaises(DadoInvalidoError):
            marcar(self.con, self.c1, self.ana, 999, f"{DIA} 10:00")  # serviço inexistente
        with self.assertRaises(DadoInvalidoError):
            marcar(self.con, self.c1, self.ana, self.corte, "15/12/2026 10h")  # formato
        with self.assertRaises(DadoInvalidoError):
            marcar(self.con, 999, self.ana, self.corte, f"{DIA} 10:00")  # cliente inexistente
        with self.assertRaises(DadoInvalidoError):
            cadastrar_cliente(self.con, "", "19900000000")
        with self.assertRaises(DadoInvalidoError):
            cadastrar_cliente(self.con, "Fulano", "123")


class TesteRemarcacao(BaseTeste):
    def test_remarcar_para_horario_livre(self):
        ag = marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")
        remarcar(self.con, ag, f"{DIA} 14:00")
        self.assertEqual(agenda_do_dia(self.con, DIA)[0]["inicio"], f"{DIA} 14:00")

    def test_remarcar_para_horario_ocupado(self):
        ag = marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")
        marcar(self.con, self.c2, self.ana, self.corte, f"{DIA} 14:00")
        with self.assertRaises(ConflitoError):
            remarcar(self.con, ag, f"{DIA} 14:30")

    def test_remarcar_sobre_o_proprio_horario(self):
        ag = marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")
        remarcar(self.con, ag, f"{DIA} 10:30")  # sobrepõe só a si mesmo


class TesteListaDeEspera(BaseTeste):
    def test_oferta_vai_para_o_primeiro_da_fila_que_cabe(self):
        ag = marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")  # 60 min
        entrar_na_lista_espera(self.con, self.c2, self.ana, self.longo, DIA)  # 120 min: não cabe
        entrar_na_lista_espera(self.con, self.c3, self.ana, self.curto, DIA)  # 30 min: cabe
        oferta = cancelar(self.con, ag)
        self.assertEqual(oferta["cliente_id"], self.c3)
        novo = aceitar_oferta(self.con, oferta)
        self.assertIsInstance(novo, int)
        self.assertEqual(agenda_do_dia(self.con, DIA)[0]["cliente"], "Cliente Tres")

    def test_sem_lista_de_espera(self):
        ag = marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")
        self.assertIsNone(cancelar(self.con, ag))


class TesteRelatorioELembretes(BaseTeste):
    def test_taxa_de_faltas(self):
        a = marcar(self.con, self.c1, self.ana, self.curto, f"{DIA} 09:00")
        b = marcar(self.con, self.c2, self.ana, self.curto, f"{DIA} 10:00")
        c = marcar(self.con, self.c3, self.ana, self.curto, f"{DIA} 11:00")
        d = marcar(self.con, self.c1, self.ana, self.curto, f"{DIA} 12:00")
        registrar_comparecimento(self.con, a, True)
        registrar_comparecimento(self.con, b, True)
        registrar_comparecimento(self.con, c, True)
        registrar_comparecimento(self.con, d, False)
        rel = relatorio_faltas(self.con, DIA, DIA)
        self.assertAlmostEqual(rel["taxa_faltas"], 0.25)
        with self.assertRaises(DadoInvalidoError):
            registrar_comparecimento(self.con, d, True)  # já encerrado

    def test_relatorio_sem_dados(self):
        self.assertIsNone(relatorio_faltas(self.con, DIA, DIA)["taxa_faltas"])

    def test_lembretes_somente_com_consentimento_e_para_amanha(self):
        marcar(self.con, self.c1, self.ana, self.corte, f"{DIA} 10:00")  # consentiu
        marcar(self.con, self.c2, self.ana, self.corte, f"{DIA} 11:00")  # não consentiu
        marcar(self.con, self.c3, self.ana, self.corte, "2026-12-16 10:00")  # outro dia
        msgs = lembretes_para_amanha(self.con, date(2026, 12, 14))
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0][0], "19900000001")
        self.assertIn("10:00", msgs[0][1])


class TesteAlgoritmo(unittest.TestCase):
    def test_busca_binaria_equivale_a_definicao_linear(self):
        rng = random.Random(42)
        verificados = 0
        for _ in range(300):
            agenda = []
            for _ in range(rng.randint(0, 40)):
                ini = rng.randint(0, 600)
                fim = ini + rng.randint(1, 90)
                a, b = f"{ini:04d}", f"{fim:04d}"
                if not ha_conflito_linear(agenda, a, b):
                    agenda.append((a, b))
                    agenda.sort()
            for _ in range(60):
                ini = rng.randint(0, 700)
                fim = ini + rng.randint(1, 90)
                a, b = f"{ini:04d}", f"{fim:04d}"
                self.assertEqual(ha_conflito(agenda, a, b), ha_conflito_linear(agenda, a, b))
                verificados += 1
        self.assertEqual(verificados, 300 * 60)


if __name__ == "__main__":
    unittest.main(verbosity=2)
