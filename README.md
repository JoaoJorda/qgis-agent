# QGIS Agent v0.4

Plugin do QGIS com painel de chat: você pede em português, o agente chama ferramentas e executa. Foco em levantamento de terreno e conservação de solo: voo de drone, curvas de nível, declividade, hidrologia e terraceamento.

## O que mudou da v0.3
- **Tools refeitas a partir dos 30 pedidos reais** (41 no total, ~8 mil tokens de schema). Saíram as de join e interseção (ainda dá via `run_algorithm`). Entraram terreno, hidrologia e terraceamento. Veja `TOOLS.md`, que mostra qual tool atende cada pedido.
- **Terreno**: baixar MDE Copernicus 30 m, curvas de nível 3D com mestras, relevo sombreado com exagero, declividade por classe EMBRAPA com hectares, cotas mín/máx e perfil com gráfico no chat.
- **Hidrologia (GRASS)**: linhas de escoamento, acúmulo, risco de erosão relativo (fator LS) e bacia de contribuição de um ponto, com o ponto encaixado no talvegue.
- **Terraceamento**: locação em nível (EV = EH × D) ou em desnível (gradiente e lado da saída d'água). Relatório com chuva × capacidade do canal (SCS-CN), rompimento em cascata, comprimento total e volume de terra.
- **"Esse ponto aqui", "essa linha que eu desenhei"**: o agente usa a seleção ou pede para você clicar/desenhar no mapa (`capture_on_map`).
- **"O voo da fazenda Santa Rita"**: `find_files` procura nas pastas de dados cadastradas no ⚙.
- MDE de drone mais fino que 1 m é processado em 1 m (menos ruído, hidrologia viável). Saídas de terreno ficam em `agente_saidas/` ao lado do projeto, não na pasta temporária que o QGIS apaga.
- DXF sai com Z (Civil 3D) e KML em graus (Google Earth). Mapas base: OSM, satélite, híbrido e topográfico.
- Gráfico do perfil aparece direto no chat. Tela ⚙ nova com pastas de dados e pasta de saídas.

## Instalar e configurar
Baixe o `qgis_agent_v0_4.zip` na [página de releases](https://github.com/JoaoJorda/qgis-agent/releases) e use QGIS → Complementos → Instalar a partir de ZIP. Não use o "Download ZIP" do GitHub: a pasta sai como `qgis-agent-main` e o QGIS não consegue importar o plugin.
No painel, ⚙: API key da Anthropic (ou variável `ANTHROPIC_API_KEY`), modelo, **pastas de dados** (onde ficam voos, MDEs, shapes) e pasta de saídas.
A hidrologia precisa do GRASS: no Windows ele já vem no instalador oficial e no OSGeo4W.

## Testes
Rode num projeto NOVO e vazio, no Console Python do QGIS:
- `tests/smoke_test.py`: tools gerais (55 verificações)
- `tests/terrain_test.py`: terreno, hidrologia e terraços num MDE sintético de resposta conhecida (36 verificações)
- `tests/agent_loop_test.py`: loop do agente com modelo simulado, sem gastar API (19 verificações)
- `tests/eval_pedidos.py`: **os seus 30 pedidos com o modelo de verdade**. Gasta tokens. Com `MODO_DEMO = True`, monta uma fazenda sintética; com `False`, usa o projeto aberto. Gera um relatório .md com passou/falhou, tools chamadas, passos, tempo e tokens.

```python
exec(open('C:/caminho/qgis_agent/tests/eval_pedidos.py', encoding='utf-8').read())
```

## Limites conhecidos
- Testado no QGIS 3.34 (Linux, com GRASS). Falta Windows e QGIS 4.x.
- Processing pesado ainda congela a tela até terminar.
- Terraceamento é estimativa para apoio à decisão (métodos e premissas vão na resposta). O projeto precisa de responsável técnico.
- `manage_plugins` não foi testado aqui (precisa da interface e de internet).
- Criar ou corrigir plugin está fora do escopo de propósito. Para isso, use o Claude Code.

## Estrutura
- `agent/` — loop, chamada à API (retry e cache) e prompt
- `tools/` — um módulo por área; `raster.py` tem os helpers de terreno, `compat.py` os enums QGIS 3/4
- `tests/` — testes e avaliação

## Licença
GPL v2 ou posterior. Veja [LICENSE](LICENSE).
