# Catálogo de tools — QGIS Agent v0.4 (41 tools)

🔒 = pede confirmação mostrando o impacto. Coluna **Pedidos** = número dos 30 pedidos do dia a dia que a tool atende (29 e 30 ficam de fora de propósito: desenvolver plugin é trabalho de agente de código).

Testadas num QGIS 3.34 real com GRASS (`tests/smoke_test.py` + `tests/terrain_test.py`), exceto `manage_plugins`, que precisa da interface e de internet.


## Entender os dados e selecionar (8)

| Tool | O que faz | Pedidos |
|---|---|---|
| `list_layers` | Lista as camadas com tipo, CRS, feições, seleção e campos |  |
| `get_layer_info` | Detalhes de uma camada: tipos dos campos, fonte, extensão |  |
| `query_features` | Consulta ou conta feições por expressão ou seleção |  |
| `get_field_statistics` | Estatísticas de um campo (mín, máx, soma, média...) |  |
| `get_unique_values` | Valores únicos de um campo com contagem |  |
| `select_by_expression` | Seleciona feições por expressão |  |
| `select_by_location` | Seleciona feições pela relação espacial com outra camada |  |
| `clear_selection` | Limpa a seleção |  |

## Camadas e mapas base (4)

| Tool | O que faz | Pedidos |
|---|---|---|
| `add_layer` | Carrega arquivo (shp, gpkg, tif, csv, kml...) ou mapa base: osm, satélite, híbrido, topográfico | 1, 3 |
| `remove_layer` 🔒 | Remove camada do projeto (avisa se há edição não salva) |  |
| `set_layer_property` | Visibilidade, opacidade, nome e filtro de exibição |  |
| `save_layer_as` | Exporta vetor para gpkg, shp, geojson, csv, kml (Google Earth), dxf 3D (Civil 3D) | 25, 26 |

## Clicar/desenhar no mapa e achar arquivos (2)

| Tool | O que faz | Pedidos |
|---|---|---|
| `capture_on_map` | Pede para o usuário clicar um ponto ou desenhar linha/área e espera | 12, 13 |
| `find_files` | Acha arquivos nas pastas de dados configuradas (ex.: 'santa rita mde') | 3 |

## Mapa, medição e CRS (3)

| Tool | O que faz | Pedidos |
|---|---|---|
| `navigate_map` | Zoom na camada, seleção, feição, escala, tudo |  |
| `measure_layer` | Área/comprimento total ou de cada feição (ha por talhão) | 18, 19 |
| `suggest_utm_crs` | Sugere o SIRGAS 2000 / UTM certo para a área | 5 |

## Tabela de atributos (1)

| Tool | O que faz | Pedidos |
|---|---|---|
| `calculate_field` 🔒 | Calculadora de campo (fica pendente na edição, Ctrl+Z desfaz) |  |

## Geoprocessamento (5)

| Tool | O que faz | Pedidos |
|---|---|---|
| `buffer_layer` | Buffer; recusa camada em graus e orienta reprojetar | 22 |
| `dissolve_layer` | Dissolve tudo ou por campo |  |
| `extract_by_expression` | Cria camada nova com as feições filtradas |  |
| `clip_layer` | Recorta vetor OU raster (MDE, ortomosaico) pelo limite/talhão | 4 |
| `reproject_layer` | Reprojeta vetor OU raster; opcionalmente muda o CRS do projeto | 5 |

## Terreno (MDE) (6)

| Tool | O que faz | Pedidos |
|---|---|---|
| `download_dem` | Baixa o Copernicus 30 m da área, recortado e em UTM SIRGAS 2000 | 2 |
| `contours` | Curvas de nível no intervalo pedido, 3D, com mestras e cotas | 7 |
| `hillshade` | Relevo sombreado com exagero vertical + MDE colorido | 8 |
| `slope_analysis` | Declividade em %, classes EMBRAPA com ha, área e polígonos acima de um limite | 9, 20, 23 |
| `raster_statistics` | Cota mínima, máxima, média e amplitude (na área ou no talhão) | 21 |
| `terrain_profile` | Perfil ao longo de uma linha, com gráfico no chat, CSV e PNG | 13 |

## Hidrologia (1)

| Tool | O que faz | Pedidos |
|---|---|---|
| `hydrology` | GRASS: linhas de escoamento, acúmulo, risco de erosão (LS) e bacia de um ponto | 10, 11, 12 |

## Terraceamento (2)

| Tool | O que faz | Pedidos |
|---|---|---|
| `terrace_lines` | Loca terraços em nível (por EH ou EV) ou em desnível (gradiente e lado da saída) | 14, 15 |
| `terrace_report` | Chuva × capacidade (SCS-CN), simulação de rompimento em cascata, comprimento e volume de terra | 16, 17, 18 |

## Qualquer outro algoritmo (3)

| Tool | O que faz | Pedidos |
|---|---|---|
| `search_algorithms` | Busca algoritmos do Processing (entende português) | 27 |
| `describe_algorithm` | Parâmetros de um algoritmo, ou abre a janela dele | 27 |
| `run_algorithm` | Roda qualquer algoritmo do Processing |  |

## Simbologia (2)

| Tool | O que faz | Pedidos |
|---|---|---|
| `set_style` | Simbologia: única, categorizada, graduada, rampa raster, brilho/contraste | 6, 23 |
| `set_label` | Liga/desliga rótulos |  |

## Salvar e exportar (2)

| Tool | O que faz | Pedidos |
|---|---|---|
| `save_project` | Salva o projeto |  |
| `export_map` | Layout com título, legenda, escala e norte em PDF/PNG (A4 a A0) | 24 |

## Plugins (1)

| Tool | O que faz | Pedidos |
|---|---|---|
| `manage_plugins` 🔒 | Busca e instala plugins do repositório oficial (instalar pede confirmação) | 28 |

## Último recurso (1)

| Tool | O que faz | Pedidos |
|---|---|---|
| `run_pyqgis` 🔒 | Último recurso: roda código PyQGIS mostrando o código antes |  |
