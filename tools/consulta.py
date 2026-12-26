"""Entender os dados e selecionar feições (8 tools)."""
import statistics
from collections import Counter

from qgis.core import NULL, QgsFeatureRequest, QgsProject, QgsRasterLayer, QgsVectorLayer

from .base import LAYER, check_expr, field_index, find_layer, project_snapshot, vlayer
from .compat import NO_GEOMETRY, SELECT, geom_kind
from .registry import tool


def _is_null(v):
    return v is None or v == NULL


def _features(lyr, expression="", only_selected=False, geometry=True, fields=None):
    req = QgsFeatureRequest()
    if expression:
        check_expr(expression)
        req.setFilterExpression(expression)
    if not geometry and not expression:
        req.setFlags(NO_GEOMETRY)
    if fields and not expression:
        req.setSubsetOfAttributes(fields, lyr.fields())
    return lyr.getSelectedFeatures(req) if only_selected else lyr.getFeatures(req)


@tool("list_layers", "Lista todas as camadas do projeto com tipo, geometria, CRS, nº de feições, seleção e campos.")
def list_layers():
    return project_snapshot(max_layers=200, max_detailed=200)


@tool(
    "get_layer_info",
    "Detalhes de UMA camada: campos com tipo, extensão, fonte, CRS. O resumo das camadas já vem no estado do projeto; "
    "use esta tool só quando precisar dos tipos dos campos ou da fonte.",
    {"layer": LAYER},
    ["layer"],
)
def get_layer_info(layer):
    lyr = find_layer(layer)
    info = {"id": lyr.id(), "nome": lyr.name(), "crs": lyr.crs().authid(), "fonte": lyr.source(),
            "extensao": lyr.extent().toString(4)}
    if isinstance(lyr, QgsVectorLayer):
        info.update({
            "tipo": "vetor",
            "geometria": geom_kind(lyr),
            "provedor": lyr.providerType(),
            "feicoes": lyr.featureCount(),
            "selecionadas": lyr.selectedFeatureCount(),
            "campos": [{"nome": f.name(), "tipo": f.typeName()} for f in lyr.fields()],
        })
    elif isinstance(lyr, QgsRasterLayer):
        info.update({"tipo": "raster", "largura": lyr.width(), "altura": lyr.height(), "bandas": lyr.bandCount(),
                     "pixel": [lyr.rasterUnitsPerPixelX(), lyr.rasterUnitsPerPixelY()]})
    return info


@tool(
    "query_features",
    "Consulta feições: lista atributos das que satisfazem uma expressão QGIS (ou da seleção), ou só conta (count_only). "
    "Use para responder perguntas sobre os dados ('quantos lotes têm área > 500?', 'mostra 5 exemplos').",
    {
        "layer": LAYER,
        "expression": {"type": "string", "description": "Filtro QGIS, ex.: \"area\" > 500 AND \"bairro\" = 'Centro'. Vazio = todas"},
        "only_selected": {"type": "boolean", "description": "Só as feições selecionadas"},
        "count_only": {"type": "boolean", "description": "Só a contagem, sem listar"},
        "limit": {"type": "integer", "description": "Máx. de linhas listadas (padrão 10, máx. 100)"},
        "include_geometry": {"type": "boolean", "description": "Inclui a geometria em WKT (truncada)"},
    },
    ["layer"],
)
def query_features(layer, expression="", only_selected=False, count_only=False, limit=10, include_geometry=False):
    lyr = vlayer(layer)
    if count_only and not expression and not only_selected:
        return {"camada": lyr.name(), "total": lyr.featureCount()}
    limit = max(1, min(int(limit), 100))
    names = lyr.fields().names()
    rows, total = [], 0
    for f in _features(lyr, expression, only_selected, geometry=include_geometry):
        total += 1
        if count_only or len(rows) >= limit:
            continue
        row = {"fid": f.id(), **dict(zip(names, f.attributes()))}
        if include_geometry and f.hasGeometry():
            row["wkt"] = f.geometry().asWkt(6)[:800]
        rows.append(row)
    out = {"camada": lyr.name(), "total": total}
    if not count_only:
        out["feicoes"] = rows
        if total > len(rows):
            out["observacao"] = f"Mostrando {len(rows)} de {total}."
    return out


@tool(
    "get_field_statistics",
    "Estatísticas de um campo: total, nulos, mín, máx, soma, média, mediana, desvio (numérico) ou nº de distintos (texto). "
    "Aceita filtro por expressão ou só seleção.",
    {"layer": LAYER, "field": {"type": "string"}, "expression": {"type": "string", "description": "Filtro opcional"},
     "only_selected": {"type": "boolean"}},
    ["layer", "field"],
)
def get_field_statistics(layer, field, expression="", only_selected=False):
    lyr = vlayer(layer)
    field_index(lyr, field)
    vals = [f[field] for f in _features(lyr, expression, only_selected, geometry=False, fields=[field])]
    nonnull = [v for v in vals if not _is_null(v)]
    out = {"campo": field, "total": len(vals), "nulos": len(vals) - len(nonnull)}
    nums = [v for v in nonnull if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if nums and len(nums) == len(nonnull):
        out.update({"min": min(nums), "max": max(nums), "soma": sum(nums), "media": statistics.fmean(nums),
                    "mediana": statistics.median(nums), "desvio_padrao": statistics.stdev(nums) if len(nums) > 1 else 0})
    else:
        out["distintos"] = len({str(v) for v in nonnull})
    return out


@tool(
    "get_unique_values",
    "Valores únicos de um campo com a contagem de cada um (os mais frequentes primeiro).",
    {"layer": LAYER, "field": {"type": "string"}, "limit": {"type": "integer", "description": "Padrão 50"}},
    ["layer", "field"],
)
def get_unique_values(layer, field, limit=50):
    lyr = vlayer(layer)
    field_index(lyr, field)
    counts = Counter("(nulo)" if _is_null(f[field]) else f[field] for f in _features(lyr, geometry=False, fields=[field]))
    top = counts.most_common(max(1, int(limit)))
    return {"campo": field, "distintos": len(counts), "valores": [{"valor": v, "qtd": n} for v, n in top]}


@tool(
    "select_by_expression",
    "Seleciona (marca em amarelo) feições por expressão QGIS. NÃO cria camada nova; para isso use extract_by_expression.",
    {"layer": LAYER, "expression": {"type": "string", "description": "Ex.: \"populacao\" > 1000"},
     "method": {"type": "string", "enum": list(SELECT), "description": "Combinar com a seleção atual (padrão new)"}},
    ["layer", "expression"],
)
def select_by_expression(layer, expression, method="new"):
    lyr = vlayer(layer)
    check_expr(expression)
    if method not in SELECT:
        raise ValueError(f"method inválido. Use: {list(SELECT)}")
    lyr.selectByExpression(expression, SELECT[method])
    return {"camada": lyr.name(), "selecionadas": lyr.selectedFeatureCount()}


@tool(
    "select_by_location",
    "Seleciona feições pela relação espacial com outra camada (ex.: lotes que tocam o rio). NÃO cria camada nova; "
    "para isso use extract_by_location.",
    {
        "layer": LAYER,
        "reference_layer": {"type": "string", "description": "Camada de comparação"},
        "predicates": {"type": "array", "items": {"type": "string", "enum": ["intersects", "contains", "within", "touches",
                       "overlaps", "crosses", "equals", "disjoint"]}, "description": "Padrão ['intersects']"},
        "method": {"type": "string", "enum": list(SELECT), "description": "Padrão new"},
    },
    ["layer", "reference_layer"],
)
def select_by_location(layer, reference_layer, predicates=None, method="new"):
    from .processing_tools import PREDICATES, run_processing

    lyr = vlayer(layer)
    preds = [PREDICATES[p] for p in (predicates or ["intersects"])]
    run_processing("native:selectbylocation",
                   {"INPUT": lyr.id(), "INTERSECT": reference_layer, "PREDICATE": preds,
                    "METHOD": list(SELECT).index(method)}, load_outputs=False)
    return {"camada": lyr.name(), "selecionadas": lyr.selectedFeatureCount()}


@tool(
    "clear_selection",
    "Limpa a seleção de uma camada, ou de todas se 'layer' for omitido.",
    {"layer": {"type": "string", "description": "Nome/id (opcional)"}},
)
def clear_selection(layer=""):
    if layer:
        vlayer(layer).removeSelection()
        return {"limpou": layer}
    n = 0
    for lyr in QgsProject.instance().mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and lyr.selectedFeatureCount():
            lyr.removeSelection()
            n += 1
    return {"camadas_limpas": n}
