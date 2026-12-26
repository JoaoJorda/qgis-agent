"""Processing: executor genérico + busca/descrição de algoritmos (3 tools).

Qualquer geoprocessamento sem tool dedicada passa por aqui:
search_algorithms -> describe_algorithm -> run_algorithm.
"""
import os
import unicodedata

from qgis import core as qc
from qgis.core import (
    QgsApplication,
    QgsMapLayer,
    QgsProcessingException,
    QgsProcessingFeedback,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)

from .base import find_layer
from .compat import PARAM_OPTIONAL
from .registry import tool

PREDICATES = {"intersects": 0, "contains": 1, "equals": 2, "touches": 3, "overlaps": 4, "within": 5,
              "crosses": 6, "disjoint": 7}

# Só estes tipos de parâmetro recebem "nome da camada -> camada". Campos, expressões etc. ficam como texto.
_LAYER_PARAM_TYPES = tuple(
    getattr(qc, n) for n in (
        "QgsProcessingParameterFeatureSource", "QgsProcessingParameterVectorLayer",
        "QgsProcessingParameterRasterLayer", "QgsProcessingParameterMapLayer",
        "QgsProcessingParameterMultipleLayers", "QgsProcessingParameterMeshLayer",
        "QgsProcessingParameterPointCloudLayer",
    ) if hasattr(qc, n)
)
_LAYER_OUTPUTS = {"outputVector", "outputRaster", "outputLayer"}

# português -> termos em inglês usados nos nomes/tags dos algoritmos
_SYNONYMS = {
    "zona de influencia": "buffer", "area de influencia": "buffer", "recortar": "clip", "recorte": "clip",
    "dissolver": "dissolve", "unir feicoes": "dissolve", "centroide": "centroids", "envoltorio": "convex hull",
    "interseccao": "intersection", "intersecao": "intersection", "uniao": "union", "diferenca": "difference",
    "mesclar": "merge", "juntar camadas": "merge", "reprojetar": "reproject", "simplificar": "simplify",
    "suavizar": "smooth", "corrigir": "fix geometries", "geometria invalida": "fix geometries",
    "contar pontos": "count points polygon", "mapa de calor": "heatmap kernel density", "kernel": "kernel density",
    "declividade": "slope", "relevo sombreado": "hillshade", "curvas de nivel": "contour",
    "estatistica zonal": "zonal statistics", "poligonizar": "polygonize", "rasterizar": "rasterize",
    "grade": "grid", "malha": "grid", "pontos aleatorios": "random points", "mais proximo": "nearest distance",
    "distancia": "distance", "vertices": "vertices extract", "explodir": "explode singleparts",
    "partes simples": "singleparts", "voronoi": "voronoi", "thiessen": "voronoi", "linhas para poligonos": "lines to polygons",
    "poligonos para linhas": "polygons to lines", "area e perimetro": "geometry attributes",
    "adicionar geometria": "geometry attributes", "remover duplicados": "delete duplicate",
    "juntar atributos": "join attributes", "join espacial": "join attributes location", "mosaico": "merge raster",
    "calculadora raster": "raster calculator", "reclassificar": "reclassify", "amostrar raster": "sample raster values",
    "ponto em poligono": "point on surface", "isocrona": "service area", "rota": "shortest path",
    "contorno": "contour", "curva de nivel": "contour", "curvas": "contour", "cota": "elevation contour",
    "aspecto": "aspect", "orientacao de vertente": "aspect", "sombreamento": "hillshade", "relevo": "hillshade relief",
    "preencher depressoes": "fill sinks", "depressao": "fill sinks", "bacia": "watershed basin",
    "drenagem": "stream drainage watershed", "escoamento": "watershed flow accumulation", "volume": "surface volume",
    "corte e aterro": "surface volume", "nuvem de pontos": "point cloud", "interpolar": "interpolation idw tin",
    "tin": "tin interpolation", "idw": "idw interpolation", "juntar": "join attributes", "join": "join attributes",
    "procv": "join attributes", "uniao espacial": "join attributes location", "sobreposicao": "intersection",
}
_OPEN_DIALOG = None
_PROVIDER_RANK = {"native": 0, "qgis": 1, "gdal": 2}


class _Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.errors = []

    def reportError(self, error, fatalError=False):  # noqa: N802 (API do QGIS)
        self.errors.append(error)


def _algorithm(alg_id):
    alg = QgsApplication.processingRegistry().algorithmById(alg_id)
    if alg is None:
        raise ValueError(f"Algoritmo não existe nesta instalação: {alg_id}. Use search_algorithms.")
    return alg


def _resolve_layer(value):
    if isinstance(value, list):
        return [_resolve_layer(v) for v in value]
    if isinstance(value, str) and value and value != "TEMPORARY_OUTPUT" and not os.path.exists(value):
        try:
            return find_layer(value)
        except ValueError:
            return value
    return value


def run_processing(alg_id, params, output_path=None, output_name=None, load_outputs=True):
    """Executa um algoritmo e carrega as camadas geradas no projeto.

    - valida nomes de parâmetro contra a definição real do algoritmo;
    - converte nome de camada em camada SÓ em parâmetros de camada;
    - saída omitida = camada temporária; nunca sobrescreve arquivo existente.
    """
    import processing  # import tardio: o plugin Processing pode carregar depois do nosso

    alg = _algorithm(alg_id)
    defs = {p.name(): p for p in alg.parameterDefinitions()}
    unknown = [k for k in params if k not in defs]
    if unknown:
        raise ValueError(f"Parâmetros desconhecidos para {alg_id}: {unknown}. Aceitos: {list(defs)}")

    params = dict(params)
    if load_outputs and "OUTPUT" in defs and defs["OUTPUT"].isDestination():
        params["OUTPUT"] = os.path.expanduser(output_path) if output_path else params.get("OUTPUT", "TEMPORARY_OUTPUT")
    for name, p in defs.items():
        v = params.get(name)
        if p.isDestination() and isinstance(v, str) and v != "TEMPORARY_OUTPUT":
            v = os.path.expanduser(v)
            params[name] = v
            if os.path.isfile(v):
                raise FileExistsError(f"A saída já existe: {v}. Escolha outro nome de arquivo.")
            if os.path.dirname(v) and "://" not in v and not v.startswith(("memory:", "postgres:", "ogr:")):
                os.makedirs(os.path.dirname(v), exist_ok=True)
        elif isinstance(p, _LAYER_PARAM_TYPES) and v is not None:
            params[name] = _resolve_layer(v)

    feedback = _Feedback()
    try:
        result = processing.run(alg_id, params, feedback=feedback)
    except QgsProcessingException as e:
        detail = "; ".join(feedback.errors[-3:])
        raise RuntimeError(f"{alg_id} falhou: {e}" + (f" | {detail}" if detail else ""))

    created = []
    if load_outputs:
        prj = QgsProject.instance()
        source = params.get("INPUT")
        base_name = f"{alg.displayName()} - {source.name()}" if isinstance(source, QgsMapLayer) else alg.displayName()
        for out in alg.outputDefinitions():
            if out.type() not in _LAYER_OUTPUTS:
                continue
            val = result.get(out.name())
            lyr = None
            if isinstance(val, QgsMapLayer):
                lyr = val if prj.mapLayer(val.id()) is None else None
            elif isinstance(val, str) and val and prj.mapLayer(val) is None and os.path.exists(val.split("|")[0]):
                cls = QgsRasterLayer if out.type() == "outputRaster" else QgsVectorLayer
                lyr = cls(val, os.path.basename(val)) if cls is QgsRasterLayer else cls(val, os.path.basename(val), "ogr")
                lyr = lyr if lyr.isValid() else None
            if lyr is None:
                continue
            name = output_name or base_name
            if created:
                name = f"{name} ({out.name()})"
            lyr.setName(name)
            prj.addMapLayer(lyr)
            created.append({"id": lyr.id(), "nome": name,
                            "feicoes": lyr.featureCount() if isinstance(lyr, QgsVectorLayer) else None})

    outputs = {k: (v.name() if isinstance(v, QgsMapLayer) else v) for k, v in result.items()}
    return {"algoritmo": alg_id, "camadas_criadas": created, "saidas": outputs}


def _norm(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


@tool(
    "search_algorithms",
    "Busca algoritmos do Processing por palavras-chave (aceita português: 'declividade', 'mapa de calor', 'grade'). "
    "Use quando não houver tool dedicada.",
    {"query": {"type": "string"}, "limit": {"type": "integer", "description": "Padrão 10"}},
    ["query"],
)
def search_algorithms(query, limit=10):
    q = _norm(query)
    for pt, en in _SYNONYMS.items():
        if pt in q:
            q += " " + en
    words = [w for w in q.split() if len(w) > 2 or w in ("xy",)]
    scored = []
    for alg in QgsApplication.processingRegistry().algorithms():
        hay = _norm(" ".join([alg.id(), alg.displayName(), " ".join(alg.tags())]))
        score = sum(1 for w in set(words) if w in hay)
        if score:
            rank = _PROVIDER_RANK.get(alg.provider().id() if alg.provider() else "", 9)
            scored.append((-score, rank, alg.id(), alg))
    scored.sort(key=lambda s: s[:3])
    return [{"id": a.id(), "nome": a.displayName(), "grupo": a.group()} for *_, a in scored[: int(limit)]]


@tool(
    "describe_algorithm",
    "Parâmetros e saídas de um algoritmo (nome, tipo, opcional, padrão, opções de enum). Chame antes de run_algorithm. "
    "open_dialog=true ABRE a janela da ferramenta para o usuário preencher (quando ele quer achar/usar a ferramenta).",
    {"algorithm_id": {"type": "string", "description": "Ex.: native:buffer"},
     "open_dialog": {"type": "boolean", "description": "Abrir a janela da ferramenta na tela"}},
    ["algorithm_id"],
)
def describe_algorithm(algorithm_id, open_dialog=False):
    alg = _algorithm(algorithm_id)
    if open_dialog:
        import processing

        dlg = processing.createAlgorithmDialog(algorithm_id)
        if dlg is None:
            raise RuntimeError("Não consegui abrir a janela da ferramenta.")
        dlg.show()
        global _OPEN_DIALOG
        _OPEN_DIALOG = dlg  # mantém a janela viva
        return {"aberta": alg.displayName(), "menu": f"Caixa de Ferramentas de Processamento > {alg.group()} > {alg.displayName()}"}
    params = []
    for p in alg.parameterDefinitions():
        item = {"nome": p.name(), "descricao": p.description(), "tipo": p.type(),
                "opcional": bool(p.flags() & PARAM_OPTIONAL), "padrao": p.defaultValue()}
        if hasattr(p, "options"):
            item["opcoes"] = {i: o for i, o in enumerate(p.options())}  # passar o ÍNDICE
        params.append(item)
    return {"id": alg.id(), "nome": alg.displayName(), "resumo": alg.shortHelpString()[:600],
            "parametros": params, "saidas": [{"nome": o.name(), "tipo": o.type()} for o in alg.outputDefinitions()]}


@tool(
    "run_algorithm",
    "Executa QUALQUER algoritmo do Processing e carrega as camadas geradas. Em parâmetros de camada passe o nome ou id. "
    "OUTPUT omitido = camada temporária. Não sobrescreve arquivos.",
    {
        "algorithm_id": {"type": "string"},
        "parameters": {"type": "object", "description": "nome->valor conforme describe_algorithm. Ex.: {\"INPUT\": \"Lotes\", \"DISTANCE\": 50}"},
        "output_path": {"type": "string", "description": "Arquivo de saída (opcional)"},
        "output_name": {"type": "string", "description": "Nome da camada criada (opcional)"},
    },
    ["algorithm_id", "parameters"],
)
def run_algorithm(algorithm_id, parameters, output_path="", output_name=""):
    return run_processing(algorithm_id, parameters, output_path or None, output_name or None)
