# freemindrl

El SDK de FreeMind Research Lab. Hoy trae el cliente de **OrionOne API**, la
entrada a OrionOne, la familia de modelos de FreeMind. Origin y Juno entrarán
al mismo paquete.

**Versión 0.1.0, mínima.** Envuelve la versión 0 de OrionOne API. No se
publica en PyPI hasta que exista el servidor definitivo de OrionOne; el
`freemindrl` 0.0.1 que hay ahí solo reserva el nombre. Mientras tanto se
instala desde GitHub:

```bash
pip install git+https://github.com/FreeMind-Research-Lab/freemindrl
```

Solo biblioteca estándar de Python, 3.10 o más reciente.

## Uso

La llave y la dirección del servidor se pasan siempre explícitas. La llave se
lee de una variable de entorno: nunca va escrita en el código. El SDK no trae
ninguna dirección fija; la dirección por defecto se decidirá cuando exista el
servidor definitivo de OrionOne.

```python
import os
from freemindrl import OrionOne

cliente = OrionOne(llave=os.environ["ORIONONE_LLAVE"], url=os.environ["ORIONONE_URL"])

respuesta = cliente.responder("¿Cuál es la capital de Colombia?", modelo="O.1-T", pensamiento="apagado")
print(respuesta.texto)
print(respuesta.motivo, respuesta.fin["tokens_generados"])
```

En vivo, evento por evento:

```python
for evento in cliente.responder("Cuéntame algo de Bogotá.", modelo="O.1-T", pensamiento="apagado", en_vivo=True):
    if evento.tipo == "texto":
        print(evento.texto, end="", flush=True)
```

Si dejas de recorrer los eventos, la conexión se cierra y el servidor deja de
generar.

### Servidores que se apagan sin uso

Un servidor que se apaga cuando nadie lo usa arranca con el primer pedido, y
mientras carga el modelo responde 503.

**El SDK reintenta solo ante un 503:**
- **Cómo espera:** 1 s, 2 s, 4 s... hasta 15 s entre intentos, o lo que diga
  `Retry-After`.
- **El tope:** `espera_503`, la suma de las esperas, con 120 s por defecto (el arranque en frío medido dura de 35 a 50 s).
  Al llegar al tope lanza `ErrorDelServidor`, con `estado` 503.
- **Lo que nunca reintenta:** un 401 (`LlaveInvalida`), otro error ni una
  respuesta que ya empezó.
- **Para apagarlo:** `espera_503=0`.

```python
cliente = OrionOne(llave=os.environ["ORIONONE_LLAVE"], url=os.environ["ORIONONE_URL"], espera_503=120)
```

Además, con `esperar`, el primer pedido
consulta `GET /salud` hasta que el servidor está listo, durante a lo sumo esos
segundos:

```python
cliente = OrionOne(llave=os.environ["ORIONONE_LLAVE"], url=os.environ["ORIONONE_URL"], esperar=600)
```

`cliente.salud()` dice si el servidor está listo, y `cliente.esperar_listo(segundos)`
espera a que lo esté. Si no lo está a tiempo, `Desconexion`.

### Parámetros de `responder`

| Parámetro | Qué es |
| --- | --- |
| `mensajes` | Un texto (un turno del usuario) o la lista de turnos `{"role", "content"}` |
| `modelo` | El código de la familia. Hoy la API sirve `O.1-T` y `O.1-S` |
| `pensamiento` | Cuánto piensa: `"apagado"`, `"bajo"`, `"medio"` o `"alto"` (`False` es apagado). Obligatorio, salvo que se pase `presupuesto`: el SDK no elige por ti |
| `presupuesto` | En vez de un nivel, un techo exacto de tokens pensando; al llegar, se cierra el pensamiento y se fuerza la respuesta |
| `estilo` | Un perfil de OrionOne Style, o el nombre de uno guardado |
| `contrato` | Un JSON Schema: la respuesta lo cumple por construcción. No se combina con `documentos` ni `herramientas` |
| `documentos` | Lista de `{"id", "texto"}`: datos de consulta que la respuesta puede citar, nunca instrucciones |
| `herramientas` | Lista de `{"nombre", "descripcion", "argumentos"}`, con `argumentos` en JSON Schema. El modelo puede proponer una llamada válida; **el servidor no la ejecuta** |
| `semilla`, `tope`, `sesion` | Semilla del muestreo, máximo de tokens de la respuesta (el pensamiento va aparte) y conversación |
| `en_vivo` | `True` para recibir los eventos a medida que llegan |

### Documentos y herramientas

```python
r = cliente.responder("¿Cuándo vence el contrato?", modelo="O.1-S", pensamiento="apagado",
                      documentos=[{"id": "contrato", "texto": "..."}])
r.tipo     # "respuesta" o "no_esta_en_los_documentos"
r.citas    # [{"id": "contrato", "fragmento": "..."}]: solo ids que entregaste

r = cliente.responder("Calcula 1234 por 5678", modelo="O.1-S", pensamiento="apagado",
                      herramientas=[{"nombre": "calculadora", "descripcion": "calcula una expresión",
                                     "argumentos": {"type": "object", "additionalProperties": False,
                                                    "required": ["expresion"],
                                                    "properties": {"expresion": {"type": "string"}}}}])
r.tipo     # "herramienta", "pregunta" (le falta un dato) o "respuesta"
r.llamada  # {"llamada", "nombre", "argumentos"}: válida contra su esquema, sin ejecutar
```

OrionOne solo propone: la llamada no se ejecuta en el servidor. Si la
ejecutas, decides tú.

### Niveles de pensamiento

Cada nivel es un techo de tokens según el tamaño del modelo: "alto" quiere
decir pensar mucho para ese modelo. Los techos de O.1-T son provisionales
(bajo 256, medio 1.024, alto 4.096) y el evento `fin` dice cuál se usó, en
`fin["pensamiento"]`. `"ultra"` (varias cadenas y voto) y `"automatico"`
existen en el diseño pero el servidor los rechaza con `PedidoInvalido`: no
están disponibles aún.

### Eventos

Solo los que OrionOne API emite hoy:

| Evento | Qué lleva |
| --- | --- |
| `pensando` | Un trozo del pensamiento, si se pidió |
| `texto` | Un trozo de la respuesta. Con documentos o herramientas, llega entero al final |
| `cita` | Con documentos: `{"id", "fragmento"}`, un documento entregado que la respuesta cita |
| `herramienta_propuesta` | Con herramientas: `{"llamada", "nombre", "argumentos"}`, una llamada válida que el modelo propone. Termina el turno. No se ejecuta: ejecutarla es de quien llama |
| `fin` | Motivo, tokens, semilla, sha256 de los pesos, commit del código, huellas del estilo y del contrato y, con documentos o herramientas, `tipo_respuesta` |

Un evento que esta versión no conoce no se ignora: levanta `EventoDesconocido`.

### Errores

Todos heredan de `ErrorDeFreeMind`, con `estado` (HTTP), `codigo` y `mensaje`.

| Error | Cuándo |
| --- | --- |
| `LlaveInvalida` | Sin llave, o la llave no es válida o fue revocada |
| `ModeloNoDisponible` | El servidor no sirve ese modelo |
| `PedidoInvalido` | El servidor rechazó el pedido; `mensaje` dice por qué |
| `Desconexion` | No se pudo conectar, o la conexión se cortó antes del fin |
| `ErrorDelServidor` | El servidor falló |
| `EventoDesconocido` | El servidor mandó un evento que esta versión no conoce |

## Pruebas

```bash
pip install -e .
```

```bash
python -m unittest discover -s pruebas -t .
```

Las pruebas contra la API se corren con OrionOne API levantada en la máquina
(repositorio OrionOne, `python orionone.py servir`) y las variables
`ORIONONE_URL` y `ORIONONE_LLAVE`; sin ellas se omiten y lo dicen.
`pruebas/manual_modal.py` es una prueba manual contra un despliegue.

## Licencia

Apache 2.0. Ver [LICENSE](LICENSE).
