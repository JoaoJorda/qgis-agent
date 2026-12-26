"""Tabela de atributos (1 tool).

Regra: o agente NUNCA grava direto no arquivo. A calculadora deixa as alterações pendentes
no modo de edição, num único passo de desfazer (Ctrl+Z). O usuário confere e salva.
"""
from qgis.core import QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsField

from .base import FIELD_TYPES, LAYER, check_expr, qtype, vlayer
from .registry import tool


def _targets(lyr, where, only_selected):
    if only_selected:
        return lyr.getSelectedFeatures()
    if where:
        check_expr(where)
        return lyr.getFeatures(QgsFeatureRequest().setFilterExpression(where))
    return lyr.getFeatures()


def _preview(layer, field, expression, where="", only_selected=False, create_type=""):
    lyr = vlayer(layer)
    check_expr(expression)
    exists = lyr.fields().indexOf(field) >= 0
    if not exists and not create_type:
        raise ValueError(f"Campo '{field}' não existe. Passe create_type ({FIELD_TYPES}) para criá-lo.")
    if only_selected:
        n = lyr.selectedFeatureCount()
    elif where:
        n = sum(1 for _ in _targets(lyr, where, False))
    else:
        n = lyr.featureCount()
    if n == 0:
        raise ValueError("Nenhuma feição seria alterada (filtro/seleção vazia).")
    novo = f" (campo NOVO, tipo {create_type})" if not exists else ""
    return (f"Preencher o campo <b>{field}</b>{novo} em <b>{n} feições</b> de <b>{lyr.name()}</b> com:"
            f"<br><code>{expression}</code><br><br>"
            "As alterações ficam pendentes no modo de edição: você confere na tabela e salva, ou desfaz com Ctrl+Z.")


@tool(
    "calculate_field",
    "Calculadora de campo: preenche um campo com uma expressão QGIS (ex.: $area / 10000, upper(\"nome\")). "
    "Cria o campo se passar create_type. Fica PENDENTE no modo de edição (o usuário salva ou desfaz).",
    {
        "layer": LAYER,
        "field": {"type": "string", "description": "Campo de destino (shapefile: máx. 10 caracteres)"},
        "expression": {"type": "string"},
        "where": {"type": "string", "description": "Só as feições que satisfazem este filtro (opcional)"},
        "only_selected": {"type": "boolean", "description": "Só as selecionadas"},
        "create_type": {"type": "string", "enum": FIELD_TYPES, "description": "Cria o campo com este tipo se não existir"},
    },
    ["layer", "field", "expression"],
    confirm=_preview,
)
def calculate_field(layer, field, expression, where="", only_selected=False, create_type=""):
    lyr = vlayer(layer)
    exp = check_expr(expression)
    ctx = QgsExpressionContext()
    ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(lyr))
    exp.prepare(ctx)

    if not lyr.isEditable() and not lyr.startEditing():
        raise RuntimeError(f"Não foi possível editar '{lyr.name()}' (somente leitura?).")
    lyr.beginEditCommand(f"QGIS Agent: calcular {field}")
    try:
        if lyr.fields().indexOf(field) < 0:
            if not lyr.addAttribute(QgsField(field, qtype(create_type))):
                raise RuntimeError(f"Não foi possível criar o campo '{field}'.")
        idx = lyr.fields().indexOf(field)
        n = 0
        for f in _targets(lyr, where, only_selected):
            ctx.setFeature(f)
            val = exp.evaluate(ctx)
            if exp.hasEvalError():
                raise ValueError(f"Erro na expressão (feição {f.id()}): {exp.evalErrorString()}")
            lyr.changeAttributeValue(f.id(), idx, val)
            n += 1
    except Exception:
        lyr.destroyEditCommand()  # desfaz tudo que este comando fez
        raise
    lyr.endEditCommand()
    lyr.triggerRepaint()
    return {"camada": lyr.name(), "campo": field, "feicoes_alteradas": n, "status": "PENDENTE no modo de edição",
            "avise_o_usuario": "Confira na tabela de atributos e clique em Salvar edições, ou Ctrl+Z para desfazer."}
