"""Lo que se comprueba sin servidor.

    python -m unittest discover -s pruebas -t .
"""

from __future__ import annotations

import re
import socket
import unittest
from pathlib import Path

from freemindrl import Desconexion, OrionOne

PAQUETE = Path(__file__).resolve().parents[1] / "src" / "freemindrl"
RAIZ = Path(__file__).resolve().parents[1]


class SinServidor(unittest.TestCase):
    def test_exige_llave_y_url(self):
        for llave, url in ((None, "https://servidor"), ("", "https://servidor"), ("x", None), ("x", ""),
                           ("x", "servidor-sin-esquema")):
            with self.assertRaises(ValueError):
                OrionOne(llave=llave, url=url)

    def test_la_llave_no_se_muestra(self):
        cliente = OrionOne(llave="secreto-de-prueba", url="https://servidor")
        self.assertNotIn("secreto-de-prueba", repr(cliente))

    def test_ni_llaves_ni_direcciones_fijas(self):
        # Condición del repositorio: ninguna llave ni dirección de un servidor
        # en el código, los ejemplos o las pruebas.
        files = [p for p in RAIZ.rglob("*") if p.is_file() and p.suffix in (".py", ".md", ".toml")
                 and ".git" not in p.parts]
        for path in files:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"oo_[A-Za-z0-9_-]{20,}", f"{path.name} parece tener una llave")
            self.assertNotRegex(text, r"\.modal\.run|modal\.com/apps", f"{path.name} tiene una dirección fija")
            self.assertIsNone(re.search(r"https?://(?!servidor\b|localhost\b|127\.0\.0\.1\b|www\.apache\.org"
                                        r"|github\.com/FreeMind-Research-Lab)", text),
                              f"{path.name} tiene una dirección que no es de ejemplo")

    def test_sin_servidor_es_desconexion(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cliente = OrionOne(llave="x", url=f"http://127.0.0.1:{port}", tiempo_maximo=5)
        with self.assertRaises(Desconexion):
            cliente.responder("Hola", modelo="O.1-T", pensamiento=False)

    def test_esperar_sin_servidor_es_desconexion(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cliente = OrionOne(llave="x", url=f"http://127.0.0.1:{port}", esperar=1)
        self.assertFalse(cliente.salud())
        with self.assertRaises(Desconexion) as caught:
            cliente.responder("Hola", modelo="O.1-T", pensamiento=False)
        self.assertIn("/salud", str(caught.exception))

    def test_pensamiento_obligatorio(self):
        cliente = OrionOne(llave="x", url="http://127.0.0.1:9")
        for kwargs in ({}, {"pensamiento": True}, {"pensamiento": 3}, {"pensamiento": "bajo", "presupuesto": 8},
                       {"pensamiento": False, "presupuesto": 8}, {"presupuesto": -1}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                cliente.responder("Hola", modelo="O.1-T", **kwargs)


class ServidorDePrueba(unittest.TestCase):
    """Un servidor de mentira en 127.0.0.1 que responde eventos fijos: prueba
    cómo el SDK lee las citas y las llamadas propuestas, sin OrionOne."""

    def _serve(self, events):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        received = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                received.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for kind, data in events:
                    self.wfile.write(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode("utf-8"))

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}", received

    def test_citas(self):
        url, received = self._serve([("texto", {"texto": "Vence en marzo."}),
                                     ("cita", {"id": "contrato", "fragmento": "vence en marzo"}),
                                     ("fin", {"motivo": "fin", "tipo_respuesta": "respuesta"})])
        docs = [{"id": "contrato", "texto": "El contrato vence en marzo."}]
        r = OrionOne(llave="x", url=url).responder("¿Cuándo vence?", modelo="O.1-S", pensamiento=False,
                                                   documentos=docs)
        self.assertEqual(received["documentos"], docs)
        self.assertNotIn("herramientas", received)
        self.assertEqual((r.texto, r.tipo, r.citas), ("Vence en marzo.", "respuesta",
                                                      [{"id": "contrato", "fragmento": "vence en marzo"}]))
        self.assertIsNone(r.llamada)

    def test_llamada_propuesta(self):
        call = {"llamada": "llamada-1", "nombre": "calculadora", "argumentos": {"expresion": "2*3"}}
        url, received = self._serve([("herramienta_propuesta", call),
                                     ("fin", {"motivo": "fin", "tipo_respuesta": "herramienta"})])
        tools = [{"nombre": "calculadora", "descripcion": "calcula",
                  "argumentos": {"type": "object", "additionalProperties": False, "required": ["expresion"],
                                 "properties": {"expresion": {"type": "string"}}}}]
        cliente = OrionOne(llave="x", url=url)
        r = cliente.responder("Calcula 2 por 3", modelo="O.1-S", pensamiento=False, herramientas=tools)
        self.assertEqual(received["herramientas"], tools)
        self.assertEqual((r.texto, r.tipo, r.llamada), ("", "herramienta", call))
        kinds = [e.tipo for e in cliente.responder("x", modelo="O.1-S", pensamiento=False, herramientas=tools,
                                                    en_vivo=True)]
        self.assertEqual(kinds, ["herramienta_propuesta", "fin"])


FIN = [("texto", {"texto": "Bogotá."}), ("fin", {"motivo": "fin"})]


class ReintentoAnte503(unittest.TestCase):
    """Criterio de criterios/2026-11-28-reintento-503.md: solo un 503 se
    reintenta, con espera creciente y un tope; nunca un 401 ni otro estado."""

    def _serve(self, script):
        """Un servidor que responde, pedido por pedido, lo que diga script:
        (estado, encabezados, cuerpo) para un error; ("eventos", lista) para
        un 200; ("corte", eventos) para un 200 que se corta antes del fin; o
        "colgar" para cerrar sin responder. El último se repite."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        bodies = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
                step = script[min(len(bodies), len(script)) - 1]
                if step == "colgar":
                    self.close_connection = True
                    return
                if step[0] in ("eventos", "corte"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for kind, data in step[1]:
                        self.wfile.write(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode("utf-8"))
                    return
                status, extra, payload = step
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for name, value in extra.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}", bodies

    def _client(self, url, **kwargs):
        pauses = []
        cliente = OrionOne(llave="x", url=url, tiempo_maximo=10, **kwargs)
        cliente._dormir = pauses.append
        return cliente, pauses

    CARGANDO = (503, {}, {"error": {"codigo": "cargando", "mensaje": "el modelo está cargando"}})

    def test_r1_reintenta_hasta_lograrlo(self):
        url, bodies = self._serve([self.CARGANDO] * 3 + [("eventos", FIN)])
        cliente, pauses = self._client(url)
        r = cliente.responder("¿Capital de Colombia?", modelo="O.1-S", pensamiento=False)
        self.assertEqual((r.texto, r.motivo), ("Bogotá.", "fin"))
        self.assertEqual(len(bodies), 4)
        self.assertEqual(len(set(bodies)), 1, "los reintentos no mandaron el mismo cuerpo")
        self.assertEqual(pauses, [1, 2, 4])

    def test_r1_en_vivo(self):
        url, bodies = self._serve([self.CARGANDO, ("eventos", FIN)])
        cliente, _ = self._client(url)
        kinds = [e.tipo for e in cliente.responder("x", modelo="O.1-S", pensamiento=False, en_vivo=True)]
        self.assertEqual((kinds, len(bodies)), (["texto", "fin"], 2))

    def test_r2_espera_creciente_con_techo(self):
        url, _ = self._serve([self.CARGANDO] * 6 + [("eventos", FIN)])
        cliente, pauses = self._client(url)
        cliente.responder("x", modelo="O.1-S", pensamiento=False)
        self.assertEqual(pauses, [1, 2, 4, 8, 15, 15])

    def test_r2_retry_after(self):
        def busy(value):
            return (503, {"Retry-After": value}, {"error": {"codigo": "cargando", "mensaje": "cargando"}})

        url, _ = self._serve([busy("3"), busy("40"), busy("mañana"), ("eventos", FIN)])
        cliente, pauses = self._client(url)
        cliente.responder("x", modelo="O.1-S", pensamiento=False)
        self.assertEqual(pauses, [3, 15, 4], "Retry-After: lo que dice, con techo; ilegible, la espera creciente")

    def test_r3_tope(self):
        from freemindrl import ErrorDelServidor

        url, bodies = self._serve([self.CARGANDO])
        cliente, pauses = self._client(url, espera_503=10)
        with self.assertRaises(ErrorDelServidor) as caught:
            cliente.responder("x", modelo="O.1-S", pensamiento=False)
        self.assertEqual(pauses, [1, 2, 4, 3], "ninguna espera pasa el tope")
        self.assertEqual(sum(pauses), 10)
        self.assertEqual((caught.exception.estado, caught.exception.codigo), (503, "cargando"))
        self.assertEqual(len(bodies), 5)
        self.assertIn("5 intentos", str(caught.exception))

    def test_r3_tope_por_defecto_120(self):
        from freemindrl import ErrorDelServidor

        url, bodies = self._serve([self.CARGANDO])
        cliente, pauses = self._client(url)
        self.assertEqual(cliente.espera_503, 120)
        with self.assertRaises(ErrorDelServidor) as caught:
            cliente.responder("x", modelo="O.1-S", pensamiento=False)
        self.assertEqual(sum(pauses), 120, "por defecto, la espera total es exactamente 120 s")
        self.assertTrue(all(p <= 15 for p in pauses))
        self.assertEqual((caught.exception.estado, len(bodies)), (503, len(pauses) + 1))

    def test_r3_cero_apaga(self):
        from freemindrl import ErrorDelServidor

        url, bodies = self._serve([self.CARGANDO, ("eventos", FIN)])
        cliente, pauses = self._client(url, espera_503=0)
        with self.assertRaises(ErrorDelServidor) as caught:
            cliente.responder("x", modelo="O.1-S", pensamiento=False)
        self.assertEqual((len(bodies), pauses, caught.exception.estado), (1, [], 503))
        with self.assertRaises(ValueError):
            OrionOne(llave="x", url=url, espera_503=-1)

    def test_r4_nunca_otra_cosa(self):
        from freemindrl import ErrorDelServidor, LlaveInvalida, ModeloNoDisponible, PedidoInvalido

        def err(status, code):
            return (status, {}, {"error": {"codigo": code, "mensaje": code}})

        cases = [(err(401, "llave_invalida"), LlaveInvalida), (err(400, "pedido_invalido"), PedidoInvalido),
                 (err(404, "no_encontrado"), PedidoInvalido), (err(422, "contrato_no_soportado"), PedidoInvalido),
                 (err(400, "modelo_no_disponible"), ModeloNoDisponible), (err(500, "interno"), ErrorDelServidor),
                 (err(502, "pasarela"), ErrorDelServidor), (err(504, "plazo"), ErrorDelServidor),
                 ("colgar", Desconexion)]
        for step, kind in cases:
            with self.subTest(step=step if step == "colgar" else step[0]):
                url, bodies = self._serve([step, ("eventos", FIN)])
                cliente, pauses = self._client(url)
                with self.assertRaises(kind):
                    cliente.responder("x", modelo="O.1-S", pensamiento=False)
                self.assertEqual((len(bodies), pauses), (1, []), "reintentó algo que no es un 503")

    def test_r5_nunca_con_la_respuesta_empezada(self):
        url, bodies = self._serve([("corte", [("texto", {"texto": "Bog"})]), ("eventos", FIN)])
        cliente, pauses = self._client(url)
        with self.assertRaises(Desconexion):
            cliente.responder("x", modelo="O.1-S", pensamiento=False)
        self.assertEqual((len(bodies), pauses), (1, []))


if __name__ == "__main__":
    unittest.main()
