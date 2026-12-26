"""Compatibilidade QGIS 3.28+ (Qt5) e QGIS 4 (Qt6).

Vários enums mudaram de lugar entre versões (ex.: QgsUnitTypes.LayoutMillimeters ->
Qgis.LayoutUnit.Millimeters). Em vez de espalhar try/except pelo código, cada enum
é resolvido aqui uma vez, tentando o nome novo primeiro e o antigo depois.
"""
from qgis import core as qc


def enum(*paths):
    """Retorna o primeiro atributo que existir. Ex.: enum('Qgis.LayoutUnit.Millimeters', 'QgsUnitTypes.LayoutMillimeters')."""
    for path in paths:
        obj = qc
        try:
            for part in path.split("."):
                obj = getattr(obj, part)
            return obj
        except AttributeError:
            continue
    raise AttributeError(f"Nenhum destes existe nesta versão do QGIS: {paths}")


def as_int(value):
    """int() que funciona com enum do sip (Qt5) e com enum.Enum do Python (Qt6)."""
    if isinstance(value, int):
        return int(value)
    return int(getattr(value, "value", value))


def geom_kind(lyr):
    """'ponto' | 'linha' | 'polígono' | 'sem geometria' sem depender de QgsWkbTypes."""
    return {0: "ponto", 1: "linha", 2: "polígono"}.get(as_int(lyr.geometryType()), "sem geometria")


NO_GEOMETRY = enum("Qgis.FeatureRequestFlag.NoGeometry", "QgsFeatureRequest.NoGeometry")
LAYOUT_MM = enum("Qgis.LayoutUnit.Millimeters", "QgsUnitTypes.LayoutMillimeters")
LANDSCAPE = enum("QgsLayoutItemPage.Orientation.Landscape", "QgsLayoutItemPage.Landscape")
PORTRAIT = enum("QgsLayoutItemPage.Orientation.Portrait", "QgsLayoutItemPage.Portrait")
WRITER_OK = enum("QgsVectorFileWriter.WriterError.NoError", "QgsVectorFileWriter.NoError")
EXPORT_OK = enum("QgsLayoutExporter.ExportResult.Success", "QgsLayoutExporter.Success")
PARAM_OPTIONAL = enum("Qgis.ProcessingParameterFlag.Optional", "QgsProcessingParameterDefinition.FlagOptional")
RAMP_LINEAR = enum("Qgis.ShaderInterpolationMethod.Linear", "QgsColorRampShader.Interpolated")
BAND_STATS_ALL = enum("Qgis.RasterBandStatistic.All", "QgsRasterBandStats.All")
MSG_INFO = enum("Qgis.MessageLevel.Info", "Qgis.Info")
MSG_CRITICAL = enum("Qgis.MessageLevel.Critical", "Qgis.Critical")

SELECT = {
    "new": enum("Qgis.SelectBehavior.SetSelection", "QgsVectorLayer.SetSelection"),
    "add": enum("Qgis.SelectBehavior.AddToSelection", "QgsVectorLayer.AddToSelection"),
    "remove": enum("Qgis.SelectBehavior.RemoveFromSelection", "QgsVectorLayer.RemoveFromSelection"),
    "within_selection": enum("Qgis.SelectBehavior.IntersectSelection", "QgsVectorLayer.IntersectSelection"),
}
