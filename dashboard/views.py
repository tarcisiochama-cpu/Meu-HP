"""
Arquivo: dashboard/views.py
Descrição: Arquitetura de Views do Observatório de Sinistros Rodoviários (PRF).
           - Sistema Multípáginas estilo Liquid Glass (visionOS / macOS)
           - Carregamento único em memória (Singleton no início do servidor)
           - Filtragem reativa dinâmica com preservação de estado entre páginas
           - Geração de gráficos Plotly interativos com degradês, cantos arredondados
             e superfícies transparentes sem ruído visual.
"""

from pathlib import Path
import json
import urllib.parse
from django.shortcuts import render
from django.conf import settings
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go


# ==============================================================================
# 1. CARREGAMENTO E LIMPEZA DOS DADOS EM MEMÓRIA (EXECUTADO UMA ÚNICA VEZ)
# ==============================================================================
def _carregar_e_limpar_dados():
    """
    Função que localiza, lê e realiza a limpeza inicial do CSV da PRF.
    Executada na inicialização do servidor Django, mantendo o DataFrame em memória
    (RAM) para performance máxima em todas as requisições subsequentes.
    """
    caminhos = [
        settings.BASE_DIR / 'data' / 'datatran2026.csv',
        Path('data/datatran2026.csv'),
        Path('Projeto_transito/data/datatran2026.csv')
    ]
    
    caminho_csv = None
    for p in caminhos:
        if p.exists():
            caminho_csv = p
            break
            
    if not caminho_csv:
        raise FileNotFoundError("Arquivo 'data/datatran2026.csv' não foi encontrado.")

    # A. Leitura do arquivo CSV usando sep=';' e encoding='latin1'
    df = pd.read_csv(caminho_csv, sep=';', encoding='latin1')

    # B. Conversão de latitude, longitude e km para formato numérico float
    for col in ['latitude', 'longitude', 'km']:
        df[col] = df[col].astype(str).str.replace(',', '.', regex=False)
        df[col] = pd.to_numeric(df[col], errors='coerce')

    # C. Conversão de 'data_inversa' para o formato datetime nativo do Pandas
    df['data_inversa'] = pd.to_datetime(df['data_inversa'])

    return df


# DataFrame global residente em memória (Singleton de módulo)
DF_SINISTROS = _carregar_e_limpar_dados()


def _carregar_geojson_brasil():
    """
    Carrega a malha geográfica oficial dos 27 estados do Brasil (GeoJSON)
    e mantém em cache na memória junto ao DataFrame para não baixar a cada clique.
    Prioriza o arquivo local 'data/brazil_geo.json' para velocidade máxima (offline),
    com fallback seguro para download da malha caso o arquivo não exista.
    """
    caminhos_geo = [
        settings.BASE_DIR / 'data' / 'brazil_geo.json',
        Path('data/brazil_geo.json'),
        Path('Projeto_transito/data/brazil_geo.json')
    ]
    for p in caminhos_geo:
        if p.exists():
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass

    import urllib.request
    url = "https://raw.githubusercontent.com/codeforamerica/click_that_hood/master/public/data/brazil-states.geojson"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            geo_data = json.loads(resp.read().decode('utf-8'))
            salvar_path = settings.BASE_DIR / 'data' / 'brazil_geo.json'
            with open(salvar_path, 'w', encoding='utf-8') as f:
                json.dump(geo_data, f)
            return geo_data
    except Exception:
        return None


# GeoJSON e catálogo dos 27 estados carregados em memória (Singleton de módulo)
GEOJSON_BRASIL = _carregar_geojson_brasil()

DF_ESTADOS_BRASIL = pd.DataFrame([
    {'uf': f['properties']['sigla'], 'nome_estado': f['properties']['name']}
    for f in GEOJSON_BRASIL['features']
]) if (GEOJSON_BRASIL and 'features' in GEOJSON_BRASIL) else pd.DataFrame(columns=['uf', 'nome_estado'])

# Dicionário oficial de Regiões do Brasil para o Mega-Menu suspenso Liquid Glass
REGIOES_BRASIL = {
    'Norte': [
        ('AC', 'Acre'), ('AP', 'Amapá'), ('AM', 'Amazonas'),
        ('PA', 'Pará'), ('RO', 'Rondônia'), ('RR', 'Roraima'), ('TO', 'Tocantins')
    ],
    'Nordeste': [
        ('AL', 'Alagoas'), ('BA', 'Bahia'), ('CE', 'Ceará'),
        ('MA', 'Maranhão'), ('PB', 'Paraíba'), ('PE', 'Pernambuco'),
        ('PI', 'Piauí'), ('RN', 'Rio Grande do Norte'), ('SE', 'Sergipe')
    ],
    'Centro-Oeste': [
        ('DF', 'Distrito Federal'), ('GO', 'Goiás'),
        ('MT', 'Mato Grosso'), ('MS', 'Mato Grosso do Sul')
    ],
    'Sudeste': [
        ('ES', 'Espírito Santo'), ('MG', 'Minas Gerais'),
        ('RJ', 'Rio de Janeiro'), ('SP', 'São Paulo')
    ],
    'Sul': [
        ('PR', 'Paraná'), ('RS', 'Rio Grande do Sul'), ('SC', 'Santa Catarina')
    ]
}

# Opções para o menu de classificação com cores temáticas da Paraíba (Preto e Vermelho)
LISTA_CLASSIFICACOES = [
    {'nome': 'Com Vítimas Fatais', 'cor_dot': 'bg-[#C8102E]', 'cor_badge': 'text-[#C8102E] bg-red-50 border-red-200'},
    {'nome': 'Com Vítimas Feridas', 'cor_dot': 'bg-[#111111]', 'cor_badge': 'text-[#111111] bg-zinc-100 border-zinc-300'},
    {'nome': 'Sem Vítimas', 'cor_dot': 'bg-zinc-400', 'cor_badge': 'text-zinc-600 bg-zinc-50 border-zinc-200'},
]


# ==============================================================================
# 2. FUNÇÕES AUXILIARES DE ROTEAMENTO E FILTRAGEM DINÂMICA
# ==============================================================================
def get_brs_disponiveis(df_base, uf_selecionada=None, municipio_selecionado=None):
    """
    Regra Dinâmica Obrigatória:
    Extrai as BRs reais que cortam o município selecionado, o estado selecionado
    (ou Top 25 nacionais se vazio), ordenadas numericamente.
    """
    if municipio_selecionado and municipio_selecionado != 'TODOS':
        brs_raw = df_base[df_base['municipio'].astype(str).str.upper() == municipio_selecionado.upper()]['br'].dropna().unique()
    elif uf_selecionada and uf_selecionada != 'TODAS':
        brs_raw = df_base[df_base['uf'] == uf_selecionada]['br'].dropna().unique()
    else:
        brs_raw = df_base['br'].value_counts().head(25).index.tolist()
    
    brs_validas = sorted([int(b) for b in brs_raw if int(b) > 0])
    return [{'codigo': str(b), 'label': f"BR-{str(b).zfill(3)}"} for b in brs_validas]


def get_municipios_disponiveis(df_base, uf_selecionada=None):
    """
    Extrai a lista de municípios únicos com ocorrências.
    Se um estado estiver selecionado, filtra apenas municípios daquela UF.
    Se nenhum estado estiver selecionado, exibe os municípios acompanhados da UF para desambiguação.
    """
    if uf_selecionada and uf_selecionada != 'TODAS':
        df_mun = df_base[df_base['uf'] == uf_selecionada]
        muns = df_mun[['municipio', 'uf']].dropna().drop_duplicates().sort_values(by='municipio')
        return [
            {
                'nome_raw': str(row['municipio']).strip(),
                'label': str(row['municipio']).strip().title(),
                'uf': str(row['uf']).strip()
            }
            for _, row in muns.iterrows()
            if str(row['municipio']).strip()
        ]
    else:
        muns = df_base[['municipio', 'uf']].dropna().drop_duplicates().sort_values(by=['municipio', 'uf'])
        return [
            {
                'nome_raw': str(row['municipio']).strip(),
                'label': f"{str(row['municipio']).strip().title()} ({str(row['uf']).strip()})",
                'uf': str(row['uf']).strip()
            }
            for _, row in muns.iterrows()
            if str(row['municipio']).strip()
        ]


def filtrar_dados(request):
    """
    Função reutilizável de filtragem que processa os parâmetros GET (uf, municipio, classificacao, br)
    e garante que, ao alterar a UF ou Município, filtros incompatíveis sejam limpos automaticamente.
    """
    uf_selecionada = request.GET.get('uf', '').strip()
    municipio_selecionado = request.GET.get('municipio', '').strip()
    classificacao_selecionada = request.GET.get('classificacao', '').strip()
    br_selecionada = request.GET.get('br', '').strip()

    # Se selecionou município sem UF, infere a UF caso seja inequívoca no dataset
    if not uf_selecionada and municipio_selecionado and municipio_selecionado != 'TODOS':
        ufs_encontradas = DF_SINISTROS[
            DF_SINISTROS['municipio'].astype(str).str.upper() == municipio_selecionado.upper()
        ]['uf'].dropna().unique()
        if len(ufs_encontradas) == 1:
            uf_selecionada = str(ufs_encontradas[0])

    df_filtrado = DF_SINISTROS.copy()

    # 1. Filtro por Estado (UF)
    if uf_selecionada and uf_selecionada != 'TODAS':
        df_filtrado = df_filtrado[df_filtrado['uf'] == uf_selecionada]

    # Obter lista de municípios válidos para o estado atual
    lista_municipios = get_municipios_disponiveis(DF_SINISTROS, uf_selecionada)
    nomes_validos = {m['nome_raw'].upper() for m in lista_municipios}

    # Validação cruzada do Município: se não pertencer ao estado selecionado, limpa-o
    if municipio_selecionado and municipio_selecionado != 'TODOS':
        if municipio_selecionado.upper() not in nomes_validos:
            municipio_selecionado = ''
        else:
            df_filtrado = df_filtrado[df_filtrado['municipio'].astype(str).str.upper() == municipio_selecionado.upper()]

    # Obter lista de BRs válidas para este estado / município
    lista_brs = get_brs_disponiveis(DF_SINISTROS, uf_selecionada, municipio_selecionado)
    codigos_validos = {b['codigo'] for b in lista_brs}

    # Validação cruzada da BR
    if br_selecionada and br_selecionada != 'TODAS':
        if br_selecionada not in codigos_validos:
            br_selecionada = ''
        else:
            try:
                br_num = int(br_selecionada)
                df_filtrado = df_filtrado[df_filtrado['br'] == br_num]
            except ValueError:
                df_filtrado = df_filtrado[df_filtrado['br'].astype(str) == br_selecionada]

    # 2. Filtro por Classificação do Acidente
    if classificacao_selecionada and classificacao_selecionada != 'TODAS':
        df_filtrado = df_filtrado[df_filtrado['classificacao_acidente'] == classificacao_selecionada]

    filtros = {
        'uf': uf_selecionada,
        'municipio': municipio_selecionado,
        'classificacao': classificacao_selecionada,
        'br': br_selecionada,
        'tem_filtro_ativo': bool(uf_selecionada or municipio_selecionado or classificacao_selecionada or br_selecionada),
        'lista_municipios': lista_municipios,
        'lista_brs': lista_brs,
    }

    return df_filtrado, filtros


def get_base_context(request, df_filtrado, filtros, active_tab):
    """
    Gera o contexto base compartilhado por todas as 4 rotas da aplicação,
    incluindo KPIs no padrão brasileiro, estado dos filtros e query strings.
    """
    total_sinistros = len(df_filtrado)
    kpi_sinistros = f"{total_sinistros:,.0f}".replace(',', '.')

    if total_sinistros > 0:
        total_obitos = int(df_filtrado['mortos'].sum())
        total_feridos_graves = int(df_filtrado['feridos_graves'].sum())
        total_veiculos = int(df_filtrado['veiculos'].sum())
        letalidade = (total_obitos / total_sinistros) * 100

        kpi_obitos = f"{total_obitos:,.0f}".replace(',', '.')
        kpi_feridos_graves = f"{total_feridos_graves:,.0f}".replace(',', '.')
        kpi_veiculos = f"{total_veiculos:,.0f}".replace(',', '.')
        kpi_letalidade = f"{letalidade:.1f}%".replace('.', ',')
        letalidade_num = round(letalidade, 1)
    else:
        total_obitos = 0
        total_feridos_graves = 0
        total_veiculos = 0
        letalidade_num = 0.0
        kpi_obitos = '0'
        kpi_feridos_graves = '0'
        kpi_veiculos = '0'
        kpi_letalidade = '0,0%'

    # Preservar parâmetros ativos na URL
    params = {}
    if filtros['uf']:
        params['uf'] = filtros['uf']
    if filtros.get('municipio'):
        params['municipio'] = filtros['municipio']
    if filtros['classificacao']:
        params['classificacao'] = filtros['classificacao']
    if filtros['br']:
        params['br'] = filtros['br']

    query_string = f"?{urllib.parse.urlencode(params)}" if params else ""
    current_path = request.path

    def make_url(new_uf=None, new_mun=None, new_class=None, new_br=None, clear_br=False, clear_mun=False):
        p = params.copy()
        if new_uf is not None:
            if new_uf:
                p['uf'] = new_uf
            else:
                p.pop('uf', None)
        if clear_mun or (new_uf is not None and new_uf != filtros['uf']):
            p.pop('municipio', None)
        elif new_mun is not None:
            if new_mun:
                p['municipio'] = new_mun
            else:
                p.pop('municipio', None)
        if new_class is not None:
            if new_class:
                p['classificacao'] = new_class
            else:
                p.pop('classificacao', None)
        if clear_br or (new_uf is not None and new_uf != filtros['uf']) or (new_mun is not None and new_mun != filtros.get('municipio')):
            p.pop('br', None)
        elif new_br is not None:
            if new_br:
                p['br'] = new_br
            else:
                p.pop('br', None)
        qs = urllib.parse.urlencode(p)
        return f"{current_path}?{qs}" if qs else current_path

    regioes_com_urls = {}
    for reg, ufs in REGIOES_BRASIL.items():
        regioes_com_urls[reg] = [
            {'sigla': sigla, 'nome': nome, 'url': make_url(new_uf=sigla), 'ativa': sigla == filtros['uf']}
            for sigla, nome in ufs
        ]

    municipios_com_urls = [
        {
            'nome_raw': m['nome_raw'],
            'label': m['label'],
            'url': make_url(new_uf=m['uf'] if not filtros['uf'] else None, new_mun=m['nome_raw']),
            'ativa': m['nome_raw'].upper() == (filtros.get('municipio') or '').upper()
        }
        for m in filtros['lista_municipios']
    ]

    classificacoes_com_urls = [
        {
            'nome': item['nome'],
            'cor_dot': item['cor_dot'],
            'cor_badge': item['cor_badge'],
            'url': make_url(new_class=item['nome']),
            'ativa': item['nome'] == filtros['classificacao']
        }
        for item in LISTA_CLASSIFICACOES
    ]

    brs_com_urls = [
        {
            'codigo': b['codigo'],
            'label': b['label'],
            'url': make_url(new_br=b['codigo']),
            'ativa': b['codigo'] == filtros['br']
        }
        for b in filtros['lista_brs']
    ]

    uf_label = 'Todo o Brasil'
    if filtros['uf']:
        for ufs in REGIOES_BRASIL.values():
            for sigla, nome in ufs:
                if sigla == filtros['uf']:
                    uf_label = f"{sigla} — {nome}"
                    break

    municipio_label = filtros['municipio'].title() if filtros.get('municipio') else 'Todos'
    br_label = f"BR-{str(filtros['br']).zfill(3)}" if filtros['br'] else 'Todas as Rodovias'

    return {
        'total_sinistros_raw': total_sinistros,
        'total_obitos_raw': total_obitos,
        'kpi_sinistros': kpi_sinistros,
        'kpi_obitos': kpi_obitos,
        'kpi_feridos_graves': kpi_feridos_graves,
        'kpi_veiculos': kpi_veiculos,
        'kpi_letalidade': kpi_letalidade,
        'taxa_letalidade_num': letalidade_num,

        'uf_selecionada': filtros['uf'],
        'uf_label': uf_label,
        'municipio_selecionado': filtros.get('municipio', ''),
        'municipio_label': municipio_label,
        'classificacao_selecionada': filtros['classificacao'],
        'br_selecionada': filtros['br'],
        'br_label': br_label,
        'tem_filtro_ativo': filtros['tem_filtro_ativo'],

        'regioes_brasil': regioes_com_urls,
        'lista_municipios': municipios_com_urls,
        'lista_classificacoes': classificacoes_com_urls,
        'lista_brs': brs_com_urls,

        'url_todos_estados': make_url(new_uf=''),
        'url_todos_municipios': make_url(new_mun=''),
        'url_todas_classificacoes': make_url(new_class=''),
        'url_todas_brs': make_url(new_br=''),
        'url_limpar_tudo': current_path,

        'active_tab': active_tab,
        'query_string': query_string,
        'current_path': current_path,
    }


def _liquid_glass_layout(**custom_kwargs):
    """
    Retorna configuração de layout limpo, 100% transparente sobre cards brancos,
    com tipografia escura e tooltips no padrão Preto & Vermelho da Paraíba.
    """
    layout = dict(
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        bargap=0.28,
        font=dict(family='Inter, -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif', size=12, color='#18181B'),
        hoverlabel=dict(
            bgcolor="rgba(17, 17, 17, 0.94)",
            font_size=12,
            font_family="Inter, -apple-system, sans-serif",
            bordercolor="#C8102E"
        ),
        margin=dict(l=20, r=20, t=25, b=25),
        xaxis=dict(
            gridcolor="rgba(17, 17, 17, 0.08)",
            zerolinecolor="rgba(17, 17, 17, 0.12)",
            title=None,
            tickfont=dict(color='#52525B', size=11)
        ),
        yaxis=dict(
            gridcolor="rgba(17, 17, 17, 0.08)",
            zerolinecolor="rgba(17, 17, 17, 0.12)",
            title=None,
            tickfont=dict(color='#52525B', size=11)
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.04,
            xanchor="right",
            x=1,
            title=None,
            font=dict(size=11, color='#52525B')
        ),
    )
    for k, v in custom_kwargs.items():
        if k in layout and isinstance(layout[k], dict) and isinstance(v, dict):
            layout[k].update(v)
        else:
            layout[k] = v
    return layout


def _get_empty_figure():
    fig = go.Figure()
    fig.add_annotation(
        text="Nenhum registro encontrado para o recorte atual.",
        xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
        font=dict(size=14, color="#71717A")
    )
    fig.update_layout(**_liquid_glass_layout())
    return fig.to_html(full_html=False, config={'displayModeBar': False})


# ==============================================================================
# 3. ROTA 1: VISÃO GERAL EXECUTIVA (/)
# ==============================================================================
def index(request):
    df_filtrado, filtros = filtrar_dados(request)
    context = get_base_context(request, df_filtrado, filtros, active_tab='visao_geral')

    if len(df_filtrado) == 0:
        context['grafico_mapa'] = _get_empty_figure()
        context['top5_rodovias'] = []
        return render(request, 'dashboard/index.html', context)

    # 1. Mapa Coroplético dos 27 Estados do Brasil (GeoJSON Oficial)
    df_uf = df_filtrado.groupby('uf').agg(
        sinistros=('id', 'count'),
        mortos=('mortos', 'sum')
    ).reset_index()

    # Mescla com todos os 27 estados para garantir os contornos completos do Brasil
    if not DF_ESTADOS_BRASIL.empty:
        df_mapa = pd.merge(DF_ESTADOS_BRASIL, df_uf, on='uf', how='left')
        df_mapa['sinistros'] = df_mapa['sinistros'].fillna(0).astype(int)
        df_mapa['mortos'] = df_mapa['mortos'].fillna(0).astype(int)
        df_mapa['letalidade'] = (df_mapa['mortos'] / df_mapa['sinistros'] * 100).fillna(0.0).round(1)
    else:
        df_mapa = df_uf
        df_mapa['nome_estado'] = df_mapa['uf']
        df_mapa['letalidade'] = (df_mapa['mortos'] / df_mapa['sinistros'] * 100).fillna(0.0).round(1)

    # Escala de cores temática da Paraíba (Cinza claro -> Vermelho Paraíba -> Preto Paraíba)
    if filtros.get('classificacao') == 'Com Vítimas Fatais':
        metrica_cor = 'mortos'
        escala_cores = ["#FEF2F2", "#DC2626", "#7F1D1D"]
        titulo_colorbar = "Óbitos"
    else:
        metrica_cor = 'sinistros'
        escala_cores = ["#F4F4F5", "#FCA5A5", "#C8102E", "#111111"]
        titulo_colorbar = "Sinistros"

    fig_mapa = px.choropleth(
        df_mapa,
        geojson=GEOJSON_BRASIL,
        locations="uf",
        featureidkey="properties.sigla",
        color=metrica_cor,
        color_continuous_scale=escala_cores,
        hover_name="nome_estado",
        custom_data=["mortos", "letalidade"]
    )

    # Remove o mapa-múndi cinza ao fundo e enquadra o contorno nítido do Brasil
    fig_mapa.update_geos(
        fitbounds="locations",
        visible=False
    )

    # Contorno nítido com bordas brancas e tooltip personalizado
    fig_mapa.update_traces(
        marker_line_color="rgba(255,255,255,0.95)",
        marker_line_width=1.2,
        hovertemplate="<b>%{hovertext}</b><br>Sinistros: %{z:,}<br>Óbitos: %{customdata[0]:,}<br>Letalidade: %{customdata[1]:.1f}%<extra></extra>"
    )

    # Layout transparente integrado ao card com barra de cores discreta
    layout_mapa = _liquid_glass_layout(
        margin=dict(l=0, r=0, t=10, b=0),
        coloraxis_colorbar=dict(
            title=dict(
                text=titulo_colorbar,
                font=dict(family='Inter, -apple-system, sans-serif', size=11, color='#111111')
            ),
            tickfont=dict(family='Inter, -apple-system, sans-serif', size=10, color='#52525B'),
            thickness=12,
            len=0.65,
            bgcolor='rgba(255,255,255,0.92)',
            bordercolor='rgba(228,228,231,0.9)',
            borderwidth=1,
            yanchor='middle',
            y=0.5
        )
    )
    fig_mapa.update_layout(**layout_mapa)
    context['grafico_mapa'] = fig_mapa.to_html(full_html=False, config={'displayModeBar': False})

    # 2. Resumo das Top 5 Rodovias mais críticas do recorte
    br_summary = df_filtrado.groupby('br').agg(
        sinistros=('id', 'count'),
        mortos=('mortos', 'sum'),
        feridos_graves=('feridos_graves', 'sum')
    ).reset_index()

    mun_counts = df_filtrado.groupby(['br', 'municipio'])['id'].count().reset_index()
    if not mun_counts.empty:
        idx_max = mun_counts.groupby('br')['id'].idxmax()
        top_mun_per_br = mun_counts.loc[idx_max].rename(columns={'municipio': 'municipio_critico', 'id': 'sinistros_municipio'})
        br_summary = pd.merge(br_summary, top_mun_per_br[['br', 'municipio_critico', 'sinistros_municipio']], on='br', how='left')
    else:
        br_summary['municipio_critico'] = 'N/D'
        br_summary['sinistros_municipio'] = 0

    br_summary['letalidade'] = (br_summary['mortos'] / br_summary['sinistros'] * 100).round(1)
    br_top5 = br_summary.sort_values(by='sinistros', ascending=False).head(5)

    lista_top5 = []
    for _, row in br_top5.iterrows():
        lista_top5.append({
            'br_formatada': f"BR-{str(int(row['br'])).zfill(3)}",
            'sinistros': f"{int(row['sinistros']):,}".replace(',', '.'),
            'mortos': f"{int(row['mortos']):,}".replace(',', '.'),
            'feridos_graves': f"{int(row['feridos_graves']):,}".replace(',', '.'),
            'letalidade': f"{row['letalidade']:.1f}%".replace('.', ','),
            'letalidade_num': row['letalidade'],
            'municipio': str(row.get('municipio_critico', 'N/D')).title(),
            'sinistros_mun': int(row.get('sinistros_municipio', 0))
        })
    context['top5_rodovias'] = lista_top5

    return render(request, 'dashboard/index.html', context)


# ==============================================================================
# 4. ROTA 2: ANÁLISE DE RODOVIAS E TRECHOS CRÍTICOS (/rodovias/)
# ==============================================================================
def rodovias(request):
    df_filtrado, filtros = filtrar_dados(request)
    context = get_base_context(request, df_filtrado, filtros, active_tab='rodovias')

    if len(df_filtrado) == 0:
        context['tabela_rodovias'] = []
        context['grafico_pista'] = _get_empty_figure()
        context['grafico_sentido'] = _get_empty_figure()
        return render(request, 'dashboard/rodovias.html', context)

    # Tabela Completa de Rodovias com ranking e trecho crítico
    br_summary = df_filtrado.groupby('br').agg(
        sinistros=('id', 'count'),
        mortos=('mortos', 'sum'),
        feridos_graves=('feridos_graves', 'sum'),
        veiculos=('veiculos', 'sum')
    ).reset_index()

    mun_counts = df_filtrado.groupby(['br', 'municipio'])['id'].count().reset_index()
    if not mun_counts.empty:
        idx_max = mun_counts.groupby('br')['id'].idxmax()
        top_mun_per_br = mun_counts.loc[idx_max].rename(columns={'municipio': 'municipio_critico', 'id': 'sinistros_municipio'})
        br_summary = pd.merge(br_summary, top_mun_per_br[['br', 'municipio_critico', 'sinistros_municipio']], on='br', how='left')
    else:
        br_summary['municipio_critico'] = 'N/D'
        br_summary['sinistros_municipio'] = 0

    br_summary['letalidade'] = (br_summary['mortos'] / br_summary['sinistros'] * 100).round(1)
    br_summary = br_summary.sort_values(by='sinistros', ascending=False)

    tabela_rodovias = []
    for idx, row in enumerate(br_summary.itertuples(), start=1):
        tabela_rodovias.append({
            'posicao': idx,
            'br_formatada': f"BR-{str(int(row.br)).zfill(3)}",
            'br_codigo': str(int(row.br)),
            'sinistros': f"{int(row.sinistros):,}".replace(',', '.'),
            'mortos': f"{int(row.mortos):,}".replace(',', '.'),
            'feridos_graves': f"{int(row.feridos_graves):,}".replace(',', '.'),
            'letalidade': f"{row.letalidade:.1f}%".replace('.', ','),
            'letalidade_num': row.letalidade,
            'letalidade_width': min(int(row.letalidade * 3.5), 100),
            'municipio': str(getattr(row, 'municipio_critico', 'N/D')).title(),
            'sinistros_mun': int(getattr(row, 'sinistros_municipio', 0))
        })
    context['tabela_rodovias'] = tabela_rodovias

    # 1. Gráfico Comparativo por Tipo de Pista com cantos arredondados e cores modernas
    df_pista = df_filtrado.groupby('tipo_pista').agg(
        Sinistros=('id', 'count'),
        Óbitos=('mortos', 'sum')
    ).reset_index()

    fig_pista = px.bar(
        df_pista,
        x='tipo_pista',
        y=['Sinistros', 'Óbitos'],
        barmode='group',
        color_discrete_map={'Sinistros': '#111111', 'Óbitos': '#C8102E'},
        labels={'value': '', 'variable': '', 'tipo_pista': ''}
    )
    fig_pista.update_traces(marker_cornerradius=8)
    fig_pista.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=20, r=20, t=15, b=20),
            legend=dict(orientation='h', yanchor='bottom', y=1.04, xanchor='right', x=1, title=None)
        )
    )
    context['grafico_pista'] = fig_pista.to_html(full_html=False, config={'displayModeBar': False})

    # 2. Gráfico de Distribuição por Sentido da Via (Crescente vs. Decrescente)
    df_sentido = df_filtrado.copy()
    if 'sentido_via' in df_sentido.columns:
        df_sentido['sentido_limpo'] = (
            df_sentido['sentido_via']
            .fillna('Não Informado')
            .astype(str)
            .str.strip()
            .str.replace('"', '', regex=False)
            .str.capitalize()
        )
    else:
        df_sentido['sentido_limpo'] = 'Não Informado'

    resumo_sentido = df_sentido.groupby('sentido_limpo').agg(
        Sinistros=('id', 'count'),
        Óbitos=('mortos', 'sum')
    ).reset_index()

    resumo_sentido['letalidade'] = (
        (resumo_sentido['Óbitos'] / resumo_sentido['Sinistros']) * 100
    ).fillna(0.0).round(1)

    ordem_map = {'Crescente': 0, 'Decrescente': 1}
    resumo_sentido['ordem'] = resumo_sentido['sentido_limpo'].map(lambda x: ordem_map.get(x, 2))
    resumo_sentido = resumo_sentido.sort_values(by='ordem').drop(columns=['ordem'])

    cores_sentido = {
        'Crescente': '#111111',       # Preto Paraíba
        'Decrescente': '#C8102E',     # Vermelho Paraíba
        'Não informado': '#A1A1AA',   # Cinza neutro
        'Não Informado': '#A1A1AA'
    }
    cores_lista = [cores_sentido.get(s, '#52525B') for s in resumo_sentido['sentido_limpo']]

    fig_sentido = go.Figure(data=[go.Pie(
        labels=resumo_sentido['sentido_limpo'],
        values=resumo_sentido['Sinistros'],
        hole=0.64,
        marker=dict(
            colors=cores_lista,
            line=dict(color='rgba(255,255,255,0.95)', width=2.5)
        ),
        textinfo='percent',
        textfont=dict(family='Inter, -apple-system, sans-serif', size=13, color='#FFFFFF'),
        hoverinfo='none',
        customdata=list(zip(
            resumo_sentido['Óbitos'],
            resumo_sentido['letalidade'],
            resumo_sentido['Sinistros']
        )),
        hovertemplate=(
            "<b>Sentido %{label}</b><br>"
            "Sinistros: %{customdata[2]:,}<br>"
            "Proporção: %{percent}<br>"
            "Óbitos: %{customdata[0]:,}<br>"
            "Letalidade: %{customdata[1]:.1f}%"
            "<extra></extra>"
        )
    )])

    total_sentido = int(resumo_sentido['Sinistros'].sum())
    total_sentido_fmt = f"{total_sentido:,}".replace(',', '.')

    fig_sentido.add_annotation(
        text=f"<b>{total_sentido_fmt}</b><br><span style='font-size:11px; color:#52525B; font-weight:500'>Sinistros</span>",
        x=0.5, y=0.5, showarrow=False,
        font=dict(family='Inter, -apple-system, sans-serif', size=16, color='#111111')
    )

    fig_sentido.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=15, r=15, t=15, b=25),
            showlegend=True,
            legend=dict(
                orientation='h',
                yanchor='bottom',
                y=-0.15,
                xanchor='center',
                x=0.5,
                font=dict(size=11, color='#3F3F46')
            )
        )
    )
    context['grafico_sentido'] = fig_sentido.to_html(full_html=False, config={'displayModeBar': False})

    return render(request, 'dashboard/rodovias.html', context)


# ==============================================================================
# 5. ROTA 3: FATOR HUMANO E DINÂMICA DOS SINISTROS (/causas/)
# ==============================================================================
def causas(request):
    df_filtrado, filtros = filtrar_dados(request)
    context = get_base_context(request, df_filtrado, filtros, active_tab='causas')

    if len(df_filtrado) == 0:
        context['grafico_causas'] = _get_empty_figure()
        context['grafico_tipos'] = _get_empty_figure()
        context['tabela_causas'] = []
        return render(request, 'dashboard/causas.html', context)

    # 1. Gráfico Top 12 Causas Determinantes (Barras com degradê e cantos arredondados)
    df_causas = df_filtrado['causa_acidente'].value_counts().head(12).reset_index()
    df_causas.columns = ['causa_acidente', 'total']

    fig_causas = px.bar(
        df_causas,
        x='total',
        y='causa_acidente',
        orientation='h',
        color='total',
        color_continuous_scale=[[0, '#D4D4D8'], [1, '#111111']],
        labels={'total': '', 'causa_acidente': ''}
    )
    fig_causas.update_traces(marker_cornerradius=8)
    fig_causas.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=10, r=20, t=10, b=20),
            yaxis=dict(categoryorder='total ascending', title=None),
            xaxis=dict(title=None),
            showlegend=False,
            coloraxis_showscale=False
        )
    )
    context['grafico_causas'] = fig_causas.to_html(full_html=False, config={'displayModeBar': False})

    # 2. Gráfico Top 10 Tipos de Acidente
    df_tipos = df_filtrado['tipo_acidente'].value_counts().head(10).reset_index()
    df_tipos.columns = ['tipo_acidente', 'total']

    fig_tipos = px.bar(
        df_tipos,
        x='total',
        y='tipo_acidente',
        orientation='h',
        color='total',
        color_continuous_scale=[[0, '#FECDD3'], [1, '#C8102E']],
        labels={'total': '', 'tipo_acidente': ''}
    )
    fig_tipos.update_traces(marker_cornerradius=8)
    fig_tipos.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=10, r=20, t=10, b=20),
            yaxis=dict(categoryorder='total ascending', title=None),
            xaxis=dict(title=None),
            showlegend=False,
            coloraxis_showscale=False
        )
    )
    context['grafico_tipos'] = fig_tipos.to_html(full_html=False, config={'displayModeBar': False})

    # 3. Tabela Detalhada Causa vs. Letalidade
    causas_group = df_filtrado.groupby('causa_acidente').agg(
        sinistros=('id', 'count'),
        mortos=('mortos', 'sum'),
        feridos_graves=('feridos_graves', 'sum')
    ).reset_index()

    causas_group['letalidade'] = (causas_group['mortos'] / causas_group['sinistros'] * 100).round(1)
    causas_top = causas_group.sort_values(by='sinistros', ascending=False).head(20)

    tabela_causas = []
    for idx, row in enumerate(causas_top.itertuples(), start=1):
        if row.letalidade >= 15.0:
            badge_class = "text-[#C8102E] bg-red-50 border border-red-200"
            badge_texto = "Crítica"
        elif row.letalidade >= 7.0:
            badge_class = "text-[#111111] bg-zinc-100 border border-zinc-300"
            badge_texto = "Alta"
        else:
            badge_class = "text-zinc-600 bg-zinc-50 border border-zinc-200"
            badge_texto = "Moderada"

        tabela_causas.append({
            'posicao': idx,
            'causa': str(row.causa_acidente),
            'sinistros': f"{int(row.sinistros):,}".replace(',', '.'),
            'mortos': f"{int(row.mortos):,}".replace(',', '.'),
            'feridos_graves': f"{int(row.feridos_graves):,}".replace(',', '.'),
            'letalidade': f"{row.letalidade:.1f}%".replace('.', ','),
            'badge_class': badge_class,
            'badge_texto': badge_texto
        })
    context['tabela_causas'] = tabela_causas

    return render(request, 'dashboard/causas.html', context)


# ==============================================================================
# 6. ROTA 4: INTELIGÊNCIA TEMPORAL E CLIMA (/temporal/)
# ==============================================================================
def temporal(request):
    df_filtrado, filtros = filtrar_dados(request)
    context = get_base_context(request, df_filtrado, filtros, active_tab='temporal')

    if len(df_filtrado) == 0:
        context['grafico_mensal'] = _get_empty_figure()
        context['grafico_dias'] = _get_empty_figure()
        context['grafico_fase_dia'] = _get_empty_figure()
        context['grafico_clima'] = _get_empty_figure()
        return render(request, 'dashboard/temporal.html', context)

    # 1. Gráfico Evolução Mensal com Área em Degradê (Area Spline)
    df_mensal = df_filtrado.groupby(df_filtrado['data_inversa'].dt.strftime('%Y-%m')).agg(
        Sinistros=('id', 'count'),
        Óbitos=('mortos', 'sum')
    ).reset_index().rename(columns={'data_inversa': 'Mês'})

    fig_mensal = go.Figure()
    fig_mensal.add_trace(go.Scatter(
        x=df_mensal['Mês'],
        y=df_mensal['Sinistros'],
        name='Sinistros',
        mode='lines+markers',
        line=dict(color='#111111', width=3.5, shape='spline'),
        fill='tozeroy',
        fillcolor='rgba(17, 17, 17, 0.08)',
        marker=dict(size=7, color='#111111', line=dict(color='#FFFFFF', width=1.5))
    ))
    fig_mensal.add_trace(go.Scatter(
        x=df_mensal['Mês'],
        y=df_mensal['Óbitos'],
        name='Óbitos',
        mode='lines+markers',
        line=dict(color='#C8102E', width=3, shape='spline'),
        marker=dict(size=6, color='#C8102E', line=dict(color='#FFFFFF', width=1.5))
    ))
    fig_mensal.update_layout(
        **_liquid_glass_layout(
            hovermode='x unified',
            margin=dict(l=20, r=20, t=15, b=20),
            legend=dict(orientation='h', yanchor='bottom', y=1.04, xanchor='right', x=1)
        )
    )
    context['grafico_mensal'] = fig_mensal.to_html(full_html=False, config={'displayModeBar': False})

    # 2. Gráfico Distribuição por Dia da Semana (Barras modernas)
    ordem_dias = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
    dias_label = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo']
    dias_map = dict(zip(ordem_dias, dias_label))

    df_dias = df_filtrado.groupby('dia_semana').agg(
        Sinistros=('id', 'count'),
        Óbitos=('mortos', 'sum')
    ).reindex(ordem_dias).reset_index()
    df_dias['dia_formatado'] = df_dias['dia_semana'].map(dias_map)

    fig_dias = px.bar(
        df_dias,
        x='dia_formatado',
        y=['Sinistros', 'Óbitos'],
        barmode='group',
        color_discrete_map={'Sinistros': '#111111', 'Óbitos': '#C8102E'},
        labels={'value': '', 'variable': '', 'dia_formatado': ''}
    )
    fig_dias.update_traces(marker_cornerradius=8)
    fig_dias.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=15, r=15, t=15, b=20),
            legend=dict(orientation='h', yanchor='bottom', y=1.04, xanchor='right', x=1),
            xaxis=dict(title=None)
        )
    )
    context['grafico_dias'] = fig_dias.to_html(full_html=False, config={'displayModeBar': False})

    # 3. Gráfico Fase do Dia (Severidade Noite vs. Dia)
    ordem_fases = ['Amanhecer', 'Pleno dia', 'Anoitecer', 'Plena Noite']
    df_fase = df_filtrado.groupby('fase_dia').agg(
        Sinistros=('id', 'count'),
        Óbitos=('mortos', 'sum')
    ).reindex([f for f in ordem_fases if f in df_filtrado['fase_dia'].unique()]).reset_index()

    fig_fase = px.bar(
        df_fase,
        x='fase_dia',
        y=['Sinistros', 'Óbitos'],
        barmode='group',
        color_discrete_map={'Sinistros': '#27272A', 'Óbitos': '#C8102E'},
        labels={'value': '', 'variable': '', 'fase_dia': ''}
    )
    fig_fase.update_traces(marker_cornerradius=8)
    fig_fase.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=15, r=15, t=15, b=20),
            legend=dict(orientation='h', yanchor='bottom', y=1.04, xanchor='right', x=1),
            xaxis=dict(title=None)
        )
    )
    context['grafico_fase_dia'] = fig_fase.to_html(full_html=False, config={'displayModeBar': False})

    # 4. Gráfico Condições Meteorológicas (Donut Moderno com Total Centralizado)
    df_clima = df_filtrado['condicao_metereologica'].value_counts().head(7).reset_index()
    df_clima.columns = ['clima', 'total']

    cores_clima = ['#111111', '#C8102E', '#3F3F46', '#EF4444', '#71717A', '#991B1B', '#D4D4D8']
    fig_clima = go.Figure(data=[go.Pie(
        labels=df_clima['clima'],
        values=df_clima['total'],
        hole=0.68,
        marker=dict(colors=cores_clima, line=dict(color='rgba(255,255,255,0.9)', width=2.5)),
        textinfo='percent',
        hoverinfo='label+value+percent'
    )])
    
    total_clima_formatado = f"{int(df_clima['total'].sum()):,}".replace(',', '.')
    fig_clima.add_annotation(
        text=f"<b>{total_clima_formatado}</b><br><span style='font-size:10px; color:#52525B'>Sinistros</span>",
        x=0.5, y=0.5, showarrow=False,
        font=dict(family='Inter, -apple-system, sans-serif', size=15, color='#111111')
    )
    fig_clima.update_layout(
        **_liquid_glass_layout(
            margin=dict(l=15, r=15, t=15, b=25),
            showlegend=True,
            legend=dict(orientation='h', yanchor='bottom', y=-0.18, xanchor='center', x=0.5, font=dict(size=10))
        )
    )
    context['grafico_clima'] = fig_clima.to_html(full_html=False, config={'displayModeBar': False})

    return render(request, 'dashboard/temporal.html', context)
