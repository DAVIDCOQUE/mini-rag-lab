from types import SimpleNamespace

import pytest

from app.rag import prompt_builder
from app.rag.form_matcher import catalog_line


def _formato(nombre, descripcion=None, codigo=None):
    return SimpleNamespace(original_name=nombre, description=descripcion, form_code=codigo)


def test_el_codigo_sale_del_nombre_del_archivo_si_no_esta_cargado():
    formato = _formato("R-GA001_V12_FORMATO_MATRCULA_ACADMICA_EXTRAORDINARIA-12.pdf", "Formato matricula academica")

    assert catalog_line(formato) == "R-GA001: Formato matricula academica"


def test_el_codigo_cargado_manda_sobre_el_del_archivo():
    formato = _formato("R-GA001_V12.pdf", "Matricula", codigo="R-GA099")

    assert catalog_line(formato) == "R-GA099: Matricula"


@pytest.mark.parametrize("mensaje", ["¿Qué formatos hay?", "cuales formatos tienen", "dame la lista de formatos"])
def test_reconoce_cuando_piden_el_listado_de_formatos(mensaje):
    assert prompt_builder.asks_form_catalog(mensaje)


@pytest.mark.parametrize("mensaje", ["necesito el formato de cancelación", "¿Cómo es el formato APA?"])
def test_pedir_un_formato_concreto_no_es_pedir_el_listado(mensaje):
    assert not prompt_builder.asks_form_catalog(mensaje)
