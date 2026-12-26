"""Geoprocessamentos do dia a dia (5 tools). O resto vai por search_algorithms/run_algorithm.
clip_layer e reproject_layer aceitam vetor E raster.

Todas aceitam output_path (omitido = camada temporária) e output_name.
"""
from .base import vlayer
from .processing_tools import PREDICATES, run_processing
from .registry import tool

L = {"type": "string", "description": "Nome ou id da camada"}
OUT = {
    "output_path": {"type": "string", "description": "Arquivo de saída (.gpkg/.shp/.geojson). Omita para camada temporária"},
    "output_name": {"type": "string", "description": "Nome da camada resultante (opcional)"},
}
PREDS = {"type": "array", "items": {"type": "string", "enum": list(PREDICATES)}, "description": "Padrão ['intersects']"}


def _p(desc, typ="string", **extra):
    return {"type": typ, "description": desc, **extra}


def _preds(k):
    return [PREDICATES[p] for p in (k.get("predicates") or ["intersects"])]


def _algo(name, alg_id, description, props, required, build):
    all_props = {**props, **OUT}

    @tool(name, f"{description} [{alg_id}]", all_props, required)
    def _fn(**kw):
        unknown = [k for k in kw if k not in all_props]
        if unknown:
            raise ValueError(f"Parâmetros desconhecidos: {unknown}. Aceitos: {list(all_props)}")
        missing = [r for r in required if r not in kw]
        if missing:
            raise ValueError(f"Faltam parâmetros obrigatórios: {missing}")
        return run_processing(alg_id, build(kw), kw.get("output_path"), kw.get("output_name"))

    return _fn


def _buffer(k):
    lyr = vlayer(k["layer"])
    if lyr.crs().isGeographic() and abs(float(k["distance"])) > 0.5:
        raise ValueError(
            f"'{lyr.name()}' está em graus ({lyr.crs().authid()}): {k['distance']} seria em GRAUS, não metros. "
            "Use suggest_utm_crs e reproject_layer antes, e rode o buffer na camada reprojetada."
        )
    return {"INPUT": lyr.id(), "DISTANCE": float(k["distance"]), "SEGMENTS": int(k.get("segments", 8)),
            "DISSOLVE": bool(k.get("dissolve", False))}


_algo("buffer_layer", "native:buffer",
      "Buffer (zona de influência) ao redor das feições. Distância na unidade do CRS da camada (metros se projetada).",
      {"layer": L, "distance": _p("Distância (metros, em camada projetada)", "number"),
       "dissolve": _p("Unir todos os buffers num só", "boolean"), "segments": _p("Suavidade da curva (padrão 8)", "integer")},
      ["layer", "distance"], _buffer)

_algo("dissolve_layer", "native:dissolve", "Dissolve (une) feições: todas numa só, ou agrupadas por campo(s).",
      {"layer": L, "fields": _p("Campos de agrupamento (omita para unir tudo)", "array", items={"type": "string"})},
      ["layer"], lambda k: {"INPUT": k["layer"], "FIELD": k.get("fields", [])})

_algo("extract_by_expression", "native:extractbyexpression",
      "Cria uma camada NOVA só com as feições que satisfazem uma expressão.",
      {"layer": L, "expression": _p("Ex.: \"populacao\" > 10000")}, ["layer", "expression"],
      lambda k: {"INPUT": k["layer"], "EXPRESSION": k["expression"]})


def _is_raster(ref):
    from qgis.core import QgsRasterLayer

    from .base import find_layer

    return isinstance(find_layer(ref), QgsRasterLayer)


@tool(
    "clip_layer",
    "Recorta uma camada (vetor OU raster, ex.: MDE/ortomosaico) pelo polígono de outra (limite, talhão). "
    "Com only_selected usa só o polígono selecionado.",
    {"layer": L, "clip_layer": _p("Camada de recorte (polígonos)"),
     "only_selected": _p("Recortar só pelo polígono selecionado", "boolean"), **OUT},
    ["layer", "clip_layer"],
)
def clip_layer(layer, clip_layer, only_selected=False, output_path="", output_name=""):
    from . import raster as R

    mask = R.mask_source(clip_layer, only_selected)
    if _is_raster(layer):
        from .base import find_layer

        src = find_layer(layer)
        out = output_path or R.new_path(f"{src.name()}_recorte", "tif")
        R.run_raw("gdal:cliprasterbymasklayer", {"INPUT": src.source(), "MASK": mask, "CROP_TO_CUTLINE": True,
                                                 "KEEP_RESOLUTION": True, "OUTPUT": out})
        lyr = R.add_raster(out, output_name or f"{src.name()} (recorte)")
        return {"camadas_criadas": [{"id": lyr.id(), "nome": lyr.name()}], "arquivo": out}
    return run_processing("native:clip", {"INPUT": layer, "OVERLAY": mask}, output_path, output_name)


@tool(
    "reproject_layer",
    "Reprojeta uma camada (vetor OU raster) para outro CRS, gerando camada nova. set_project_crs=true também muda o "
    "CRS do projeto. Ex.: EPSG:31981 = SIRGAS 2000 / UTM 21S; 31982 = 22S; 31983 = 23S.",
    {"layer": L, "target_crs": _p("CRS de destino, ex.: EPSG:31981"),
     "set_project_crs": _p("Também definir este CRS no projeto", "boolean"), **OUT},
    ["layer", "target_crs"],
)
def reproject_layer(layer, target_crs, set_project_crs=False, output_path="", output_name=""):
    from qgis.core import QgsProject

    from .base import find_layer, get_crs

    crs = get_crs(target_crs)
    src = find_layer(layer)
    if src.crs() == crs:
        return {"camada": src.name(), "observacao": f"Já está em {target_crs}. Nada a fazer."}
    if _is_raster(layer):
        from . import raster as R

        out = output_path or R.new_path(f"{src.name()}_{crs.authid().replace(':', '')}", "tif")
        R.run_raw("gdal:warpreproject", {"INPUT": src.source(), "TARGET_CRS": crs, "RESAMPLING": 1, "OUTPUT": out})
        lyr = R.add_raster(out, output_name or f"{src.name()} ({crs.authid()})")
        result = {"camadas_criadas": [{"id": lyr.id(), "nome": lyr.name()}], "arquivo": out}
    else:
        result = run_processing("native:reprojectlayer", {"INPUT": layer, "TARGET_CRS": target_crs}, output_path,
                                output_name or f"{src.name()} ({crs.authid()})")
    if set_project_crs:
        QgsProject.instance().setCrs(crs)
        result["crs_projeto"] = crs.authid()
    return result
