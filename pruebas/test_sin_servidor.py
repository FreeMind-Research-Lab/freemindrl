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


if __name__ == "__main__":
    unittest.main()
