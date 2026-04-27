
"""
APP STREAMLIT — HOSPITAIS E LEITOS / DATASUS
VERSÃO COM FILTROS NO REQUEST

Consulta a API:
https://apidadosabertos.saude.gov.br/assistencia-a-saude/hospitais-e-leitos

Estrutura esperada da resposta:
{
  "hospitais_leitos": [
    {...}
  ]
}

Esta versão NÃO aplica filtro local.
Todos os filtros selecionados na interface são enviados como parâmetros do request.

Instalação:
    pip install -r requirements.txt

Execução:
    streamlit run app_hospitais_leitos_api_request_filters.py
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import pandas as pd
import requests
import streamlit as st
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


BASE_URL = "https://apidadosabertos.saude.gov.br"
ENDPOINT = "/assistencia-a-saude/hospitais-e-leitos"
URL = f"{BASE_URL}{ENDPOINT}"


UF_OPTIONS = [
    "", "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO",
    "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
    "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]


COLUNAS_NUMERICAS = [
    "quantidade_total_de_leitos_do_hosptial",
    "quantidade_total_de_leitos_sus_do_hosptial",
    "quantidade_de_leitos_de_uti_do_hosptial",
    "quantidade_de_leitos_de_uti_sus_do_hosptial",
    "quantidade_de_leitos_de_uti_adulto_do_hosptial",
    "quantidade_de_leitos_de_uti_sus_adulto_do_hosptial",
    "quantidade_de_leitos_de_uti_pediatrico_do_hosptial",
    "quantidade_de_leitos_de_uti_sus_pediatrico_do_hosptial",
    "quantidade_de_leitos_de_uti_neonatal_do_hosptial",
    "quantidade_de_leitos_de_uti_sus_neonatal_do_hosptial",
    "quantidade_de_leitos_de_uti_queimado_do_hosptial",
    "quantidade_de_leitos_de_uti_sus_queimado_do_hosptial",
    "quantidade_de_leitos_de_uti_coronariana_do_hosptial",
    "quantidade_de_leitos_de_uti_sus_coronariana_do_hosptial",
]


def criar_sessao() -> requests.Session:
    sessao = requests.Session()

    retry = Retry(
        total=5,
        connect=5,
        read=5,
        status=5,
        backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        raise_on_status=False,
    )

    adapter = HTTPAdapter(max_retries=retry)
    sessao.mount("https://", adapter)
    sessao.mount("http://", adapter)

    sessao.headers.update({
        "accept": "application/json",
        "user-agent": "app-hospitais-leitos-request-filters/1.0",
    })

    return sessao


def normalizar_resposta(dados: Any) -> list[dict]:
    """
    Extrai a lista de hospitais da resposta JSON.

    Estrutura observada:
        {"hospitais_leitos": [...]}
    """
    if isinstance(dados, list):
        return [x for x in dados if isinstance(x, dict)]

    if isinstance(dados, dict):
        for chave in ("hospitais_leitos", "data", "registros", "items", "results", "records"):
            valor = dados.get(chave)
            if isinstance(valor, list):
                return [x for x in valor if isinstance(x, dict)]

    return []


def preparar_numericos(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    out = df.copy()

    for col in COLUNAS_NUMERICAS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype(int)

    return out


def montar_params_request(
    municipio: str,
    uf: str,
    codigo_ibge: str,
    nome_hospital: str,
    cep: str,
    tipo_unidade: str,
    natureza_juridica: str,
    gestao: str,
    extra_params_text: str,
) -> dict:
    """
    Monta os parâmetros enviados diretamente no request.

    Importante:
    - Não há filtro local.
    - Se a API ignorar algum parâmetro, o app exibirá o que a API retornar.
    """
    params = {}

    municipio = municipio.strip().upper()
    uf = uf.strip().upper()
    codigo_ibge = codigo_ibge.strip()
    nome_hospital = nome_hospital.strip().upper()
    cep = "".join(ch for ch in cep if ch.isdigit())
    tipo_unidade = tipo_unidade.strip().upper()
    natureza_juridica = natureza_juridica.strip().upper()
    gestao = gestao.strip().upper()

    if municipio:
        params["nome_do_municipio_onde_fica_o_hospital"] = municipio

    if uf:
        params["unidade_da_federacao_onde_fica_o_hospital"] = uf

    if codigo_ibge:
        params["codigo_ibge_do_municipio"] = codigo_ibge

    if nome_hospital:
        params["nome_do_hospital"] = nome_hospital

    if cep:
        params["numero_do_cep_do_hospital"] = cep

    if tipo_unidade:
        params["descricao_do_tipo_da_unidade"] = tipo_unidade

    if natureza_juridica:
        params["descricao_da_natureza_juridica_do_hosptial"] = natureza_juridica

    if gestao:
        params["tipo_da_gestao_do_hospital"] = gestao

    # Parâmetros manuais no formato:
    # campo1=valor1
    # campo2=valor2
    for linha in extra_params_text.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        if "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        chave = chave.strip()
        valor = valor.strip()
        if chave and valor:
            params[chave] = valor

    return params


def coletar_com_filtros_no_request(
    params_filtro: dict,
    limit: int,
    offset_inicial: int,
    max_paginas: int,
    sleep: float,
    parar_pagina_menor_que_limit: bool,
    status=None,
    progress=None,
) -> tuple[pd.DataFrame, dict]:
    """
    Lê a API usando os filtros dentro do request.

    Não aplica filtro local.
    """
    sessao = criar_sessao()

    registros: list[dict] = []
    offset = int(offset_inicial)
    pagina = 0
    parou_por = ""
    inicio = datetime.now()

    assinaturas_vistas = set()
    urls_consultadas = []

    while pagina < int(max_paginas):
        params = dict(params_filtro)
        params["limit"] = int(limit)
        params["offset"] = int(offset)

        url_debug = f"{URL}?{urlencode(params)}"
        urls_consultadas.append(url_debug)

        try:
            resp = sessao.get(URL, params=params, timeout=60)
            resp.raise_for_status()
            dados = resp.json()
        except requests.exceptions.RequestException as e:
            parou_por = f"Erro HTTP/API no offset {offset}: {e}"
            break
        except ValueError as e:
            parou_por = f"Erro ao ler JSON no offset {offset}: {e}"
            break

        pagina_registros = normalizar_resposta(dados)

        if not pagina_registros:
            parou_por = "Página vazia retornada pela API."
            break

        assinatura = json.dumps(pagina_registros, sort_keys=True, ensure_ascii=False, default=str)
        if assinatura in assinaturas_vistas:
            parou_por = "A API repetiu uma página já lida; parada para evitar loop infinito."
            break

        assinaturas_vistas.add(assinatura)
        registros.extend(pagina_registros)

        pagina += 1

        if status is not None:
            status.info(
                f"Request com filtros | página {pagina:,} | offset {offset:,} | "
                f"recebidos {len(pagina_registros):,} | acumulado {len(registros):,}"
            )

        if progress is not None:
            progress.progress(min(pagina / max_paginas, 1.0))

        if parar_pagina_menor_que_limit and len(pagina_registros) < int(limit):
            parou_por = "Última página retornou menos registros que o limit."
            break

        offset += int(limit)
        time.sleep(float(sleep))

    if pagina >= int(max_paginas):
        parou_por = f"Limite máximo de páginas atingido: {max_paginas:,}."

    fim = datetime.now()

    df = pd.DataFrame(registros)
    df = preparar_numericos(df)

    resumo = {
        "endpoint": URL,
        "inicio": inicio.strftime("%Y-%m-%d %H:%M:%S"),
        "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
        "duracao_segundos": round((fim - inicio).total_seconds(), 1),
        "paginas_lidas": pagina,
        "registros_lidos": len(df),
        "limit": int(limit),
        "offset_inicial": int(offset_inicial),
        "max_paginas": int(max_paginas),
        "parou_por": parou_por,
        "filtros_enviados_no_request": params_filtro,
        "primeira_url_consultada": urls_consultadas[0] if urls_consultadas else None,
        "ultima_url_consultada": urls_consultadas[-1] if urls_consultadas else None,
    }

    return df, resumo


def soma_coluna(df: pd.DataFrame, coluna: str) -> int:
    if coluna not in df.columns or df.empty:
        return 0
    return int(pd.to_numeric(df[coluna], errors="coerce").fillna(0).sum())


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(
        index=False,
        sep=";",
        encoding="utf-8-sig",
    ).encode("utf-8-sig")


def json_bytes(df: pd.DataFrame) -> bytes:
    dados = df.to_dict(orient="records")
    return json.dumps(
        {"total": len(dados), "hospitais_leitos": dados},
        ensure_ascii=False,
        indent=2,
        default=str,
    ).encode("utf-8")


# ============================================================
# INTERFACE
# ============================================================

st.set_page_config(
    page_title="Hospitais e Leitos — Request Filters",
    page_icon="🏥",
    layout="wide",
)

st.title("🏥 Hospitais e Leitos — filtros no request")
st.caption("Consulta Python/Streamlit usando parâmetros enviados diretamente para a API.")

with st.expander("Como esta versão funciona", expanded=True):
    st.markdown(
        f"""
        Endpoint:

        `{URL}`

        Nesta versão, os campos preenchidos na tela são enviados diretamente como parâmetros da URL.
        O aplicativo **não aplica filtro local**. A tabela mostra exatamente os registros devolvidos pela API.

        Exemplo de request:

        `{URL}?nome_do_municipio_onde_fica_o_hospital=GOIANIA&unidade_da_federacao_onde_fica_o_hospital=GO&limit=100&offset=0`
        """
    )

st.sidebar.header("Filtros enviados no request")

municipio = st.sidebar.text_input(
    "Município",
    value="GOIANIA",
    help="Será enviado como nome_do_municipio_onde_fica_o_hospital.",
)

uf = st.sidebar.selectbox(
    "UF",
    options=UF_OPTIONS,
    index=UF_OPTIONS.index("GO"),
    help="Será enviado como unidade_da_federacao_onde_fica_o_hospital.",
)

codigo_ibge = st.sidebar.text_input(
    "Código IBGE do município",
    value="",
    help="Será enviado como codigo_ibge_do_municipio. Use se a API aceitar esse filtro.",
)

nome_hospital = st.sidebar.text_input(
    "Nome do hospital",
    value="",
    help="Será enviado como nome_do_hospital.",
)

cep = st.sidebar.text_input(
    "CEP do hospital",
    value="",
    help="Será enviado como numero_do_cep_do_hospital.",
)

tipo_unidade = st.sidebar.text_input(
    "Tipo de unidade",
    value="",
    placeholder="Ex.: HOSPITAL GERAL",
    help="Será enviado como descricao_do_tipo_da_unidade.",
)

natureza_juridica = st.sidebar.text_input(
    "Natureza jurídica",
    value="",
    placeholder="Ex.: HOSPITAL_PRIVADO",
    help="Será enviado como descricao_da_natureza_juridica_do_hosptial.",
)

gestao = st.sidebar.text_input(
    "Tipo da gestão",
    value="",
    placeholder="Ex.: M",
    help="Será enviado como tipo_da_gestao_do_hospital.",
)

with st.sidebar.expander("Parâmetros manuais extras"):
    extra_params_text = st.text_area(
        "Um por linha, no formato campo=valor",
        value="",
        height=120,
        placeholder="codigo_do_tipo_da_unidade=05\nnatureza_juridica_do_hospital=2062",
    )

st.sidebar.header("Paginação")

limit = st.sidebar.number_input("Limit por página", min_value=1, max_value=1000, value=100, step=50)
offset_inicial = st.sidebar.number_input("Offset inicial", min_value=0, value=0, step=100)
max_paginas = st.sidebar.number_input("Máximo de páginas", min_value=1, max_value=10000, value=100, step=10)
sleep = st.sidebar.number_input("Pausa entre páginas", min_value=0.0, max_value=5.0, value=0.05, step=0.05)

parar_pagina_menor_que_limit = st.sidebar.checkbox(
    "Parar quando a página vier com menos registros que o limit",
    value=True,
)

params_filtro = montar_params_request(
    municipio=municipio,
    uf=uf,
    codigo_ibge=codigo_ibge,
    nome_hospital=nome_hospital,
    cep=cep,
    tipo_unidade=tipo_unidade,
    natureza_juridica=natureza_juridica,
    gestao=gestao,
    extra_params_text=extra_params_text,
)

st.subheader("Request que será enviado")

params_preview = dict(params_filtro)
params_preview["limit"] = int(limit)
params_preview["offset"] = int(offset_inicial)
url_preview = f"{URL}?{urlencode(params_preview)}"

st.code(url_preview, language="text")

with st.expander("Parâmetros do request", expanded=False):
    st.json(params_preview)

consultar = st.button("Consultar API com filtros no request", type="primary")

if "df_hospitais_request" not in st.session_state:
    st.session_state["df_hospitais_request"] = None
    st.session_state["resumo_hospitais_request"] = None

if consultar:
    status = st.empty()
    progress = st.progress(0)

    df, resumo = coletar_com_filtros_no_request(
        params_filtro=params_filtro,
        limit=int(limit),
        offset_inicial=int(offset_inicial),
        max_paginas=int(max_paginas),
        sleep=float(sleep),
        parar_pagina_menor_que_limit=parar_pagina_menor_que_limit,
        status=status,
        progress=progress,
    )

    progress.empty()
    status.success("Consulta finalizada.")

    st.session_state["df_hospitais_request"] = df
    st.session_state["resumo_hospitais_request"] = resumo

df = st.session_state.get("df_hospitais_request")
resumo = st.session_state.get("resumo_hospitais_request")

if df is None:
    st.info("Monte os filtros e clique em **Consultar API com filtros no request**.")
    st.stop()

st.divider()

with st.expander("Resumo técnico da API", expanded=False):
    st.json(resumo)

st.subheader("Resultado bruto retornado pela API")

if df.empty:
    st.warning("A API não retornou registros para esse request.")
    st.stop()

total_leitos = soma_coluna(df, "quantidade_total_de_leitos_do_hosptial")
total_leitos_sus = soma_coluna(df, "quantidade_total_de_leitos_sus_do_hosptial")
total_uti = soma_coluna(df, "quantidade_de_leitos_de_uti_do_hosptial")
total_uti_sus = soma_coluna(df, "quantidade_de_leitos_de_uti_sus_do_hosptial")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Registros retornados", f"{len(df):,}")
c2.metric("Total de leitos", f"{total_leitos:,}")
c3.metric("Leitos SUS", f"{total_leitos_sus:,}")
c4.metric("Leitos UTI", f"{total_uti:,}", help=f"UTI SUS: {total_uti_sus:,}")

abas = st.tabs(["Tabela", "Resumo", "Download"])

with abas[0]:
    colunas_preferidas = [
        "nome_do_hospital",
        "nome_da_razao_social_do_hospital",
        "unidade_da_federacao_onde_fica_o_hospital",
        "nome_do_municipio_onde_fica_o_hospital",
        "descricao_do_tipo_da_unidade",
        "descricao_da_natureza_juridica_do_hosptial",
        "quantidade_total_de_leitos_do_hosptial",
        "quantidade_total_de_leitos_sus_do_hosptial",
        "quantidade_de_leitos_de_uti_do_hosptial",
        "quantidade_de_leitos_de_uti_sus_do_hosptial",
        "enderco_do_hospital",
        "numero_do_endereco_do_hospital",
        "nome_do_bairro_do_endereco_do_hosptial",
        "numero_do_cep_do_hospital",
        "codigo_ibge_do_municipio",
    ]

    colunas = [c for c in colunas_preferidas if c in df.columns]
    mostrar_todas = st.checkbox("Mostrar todas as colunas", value=False)

    if mostrar_todas or not colunas:
        st.dataframe(df, use_container_width=True, height=600)
    else:
        st.dataframe(df[colunas], use_container_width=True, height=600)

with abas[1]:
    st.markdown("#### Resumo dos registros retornados")

    if "unidade_da_federacao_onde_fica_o_hospital" in df.columns and "nome_do_municipio_onde_fica_o_hospital" in df.columns:
        resumo_mun = (
            df
            .groupby(["unidade_da_federacao_onde_fica_o_hospital", "nome_do_municipio_onde_fica_o_hospital"], dropna=False)
            .agg(
                hospitais=("nome_do_hospital", "count"),
                leitos_total=("quantidade_total_de_leitos_do_hosptial", "sum"),
                leitos_sus=("quantidade_total_de_leitos_sus_do_hosptial", "sum"),
                uti_total=("quantidade_de_leitos_de_uti_do_hosptial", "sum"),
                uti_sus=("quantidade_de_leitos_de_uti_sus_do_hosptial", "sum"),
            )
            .reset_index()
            .sort_values("hospitais", ascending=False)
        )
        st.dataframe(resumo_mun, use_container_width=True)

    if "descricao_da_natureza_juridica_do_hosptial" in df.columns:
        st.markdown("#### Por natureza jurídica")
        resumo_nat = (
            df
            .groupby("descricao_da_natureza_juridica_do_hosptial", dropna=False)
            .agg(
                hospitais=("nome_do_hospital", "count"),
                leitos_total=("quantidade_total_de_leitos_do_hosptial", "sum"),
                leitos_sus=("quantidade_total_de_leitos_sus_do_hosptial", "sum"),
                uti_total=("quantidade_de_leitos_de_uti_do_hosptial", "sum"),
            )
            .reset_index()
            .sort_values("hospitais", ascending=False)
        )
        st.dataframe(resumo_nat, use_container_width=True)

with abas[2]:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    col_d1, col_d2 = st.columns(2)

    with col_d1:
        st.download_button(
            "Baixar CSV retornado pela API",
            data=csv_bytes(df),
            file_name=f"hospitais_leitos_request_{ts}.csv",
            mime="text/csv",
        )

    with col_d2:
        st.download_button(
            "Baixar JSON retornado pela API",
            data=json_bytes(df),
            file_name=f"hospitais_leitos_request_{ts}.json",
            mime="application/json",
        )

st.caption(
    "Esta versão não faz filtro local. Se a API ignorar algum parâmetro, os registros retornados podem vir fora do recorte informado."
)
