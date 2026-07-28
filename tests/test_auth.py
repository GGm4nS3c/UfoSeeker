"""Tokens SOAP propietarios: DES-ECB con clave fija "WebLogin".

Los vectores de referencia se obtuvieron ejecutando el propio `js/des.js` de la
cámara bajo Node (`stringToHex(des("WebLogin", texto, 1, 0))`) y se verificaron
contra `openssl enc -des-ecb`. Si este test falla, el foco deja de funcionar:
la cámara responde 200 con cuerpo `passwordError`.
"""

import pytest

from ufocam.camera.auth import soap_token

# texto -> token que produce el frontend de la cámara
VECTORES = {
    "admin": "52851dbd7918bbae",
    "test-password": "491998698b71f1cc35f5c56411385b22",
    "abcdefgh": "4b24819b8505b9b5",           # exactamente un bloque, sin relleno
    "aa": "298bb458fe9abd9c",
    # 19 caracteres: tres bloques ECB independientes, relleno de ceros
    "unaClaveMuyLarga123": "49eb342da6e99b8a985291767247b4800ffd1e940e119fca",
}


@pytest.mark.parametrize(("texto", "esperado"), VECTORES.items())
def test_token_coincide_con_el_frontend(texto, esperado):
    assert soap_token(texto) == esperado


def test_token_es_hex_minuscula_y_multiplo_de_bloque():
    t = soap_token("admin")
    assert t == t.lower()
    assert len(t) % 16 == 0


def test_cadena_vacia_no_produce_token():
    """Sin credencial no hay token: mejor vacío que un token falso que la cámara rechace."""
    assert soap_token("") == ""
