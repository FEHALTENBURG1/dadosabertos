
"""
APP STREAMLIT — HOSPITAIS E LEITOS / DATASUS

Consulta a API:
https://apidadosabertos.saude.gov.br/assistencia-a-saude/hospitais-e-leitos

Estrutura esperada da resposta:
{
  "hospitais_leitos": [
    {...}
  ]
}

Instalação:
    pip install -r requirements.txt

Execução:
    streamlit run app_hospitais_leitos_api.py
"""

from __future__ import annotations

import io
import json
import re
import time
import unicodedata
from datetime import datetime
from typing import Any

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
        "user-agent": "app-hospitais-leitos-streamlit/1.0",
    })

    return sessao


def remover_acentos(texto: Any) -> str:
    if texto is None:
        return ""
    s = str(texto)
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.upper().strip()


def normalizar_resposta(dados: Any) -> list[dict]:
    """
    Extrai a lista de hospitais da resposta JSON.

    A estrutura observada é:
        {"hospitais_leitos": [...]}

    Mantém fallback para listas diretas e outras chaves.
    """
    if isinstance(dados, list):
        return [x for x in dados if isinstance(x, dict)]

    if isinstance(dados, dict):
        for chave in ("hospitais_leitos", "data", "registros", "items", "results", "records"):
            valor = dados.get(chave)
            if isinstance(valor, list):
                return [x for x in valor if isinstance(x, dict)]

    return []


def coletar_hospitais_api(
    limit: int = 500,
    max_paginas: int = 1000,
    sleep: float = 0.05,
    status=None,
    progress=None,
) -> tuple[pd.DataFrame, dict]:
    """
    Lê a API paginada por limit/offset.
    """
    sessao = criar_sessao()

    registros: list[dict] = []
    offset = 0
    pagina = 0
    parou_por = ""
    inicio = datetime.now()

    assinaturas_vistas = set()

    while pagina < max_paginas:
        params = {
            "limit": int(limit),
            "offset": int(offset),
        }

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
                f"Lendo API: página {pagina:,} | offset {offset:,} | "
                f"recebidos {len(pagina_registros):,} | acumulado {len(registros):,}"
            )

        if progress is not None:
            progress.progress(min(pagina / max_paginas, 1.0))

        if len(pagina_registros) < limit:
            parou_por = "Última página retornou menos registros que o limit."
            break

        offset += limit
        time.sleep(float(sleep))

    if pagina >= max_paginas:
        parou_por = f"Limite máximo de páginas atingido: {max_paginas:,}."

    fim = datetime.now()

    df = pd.DataFrame(registros)

    resumo = {
        "endpoint": URL,
        "inicio": inicio.strftime("%Y-%m-%d %H:%M:%S"),
        "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
        "duracao_segundos": round((fim - inicio).total_seconds(), 1),
        "paginas_lidas": pagina,
        "registros_lidos": len(df),
        "limit": limit,
        "max_paginas": max_paginas,
        "parou_por": parou_por,
    }

    return df, resumo


@st.cache_data(ttl=60 * 60, show_spinner=False)
def coletar_hospitais_cache(limit: int, max_paginas: int, sleep: float) -> tuple[pd.DataFrame, dict]:
    """
    Versão cacheada para evitar recarregar toda a API a cada filtro.
    """
    return coletar_hospitais_api(limit=limit, max_paginas=max_paginas, sleep=sleep)


def preparar_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    out = df.copy()

    for col in COLUNAS_NUMERICAS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype(int)

    if "nome_do_municipio_onde_fica_o_hospital" in out.columns:
        out["_municipio_norm"] = out["nome_do_municipio_onde_fica_o_hospital"].map(remover_acentos)
    else:
        out["_municipio_norm"] = ""

    if "nome_do_hospital" in out.columns:
        out["_hospital_norm"] = out["nome_do_hospital"].map(remover_acentos)
    else:
        out["_hospital_norm"] = ""

    if "nome_do_bairro_do_endereco_do_hosptial" in out.columns:
        out["_bairro_norm"] = out["nome_do_bairro_do_endereco_do_hosptial"].map(remover_acentos)
    else:
        out["_bairro_norm"] = ""

    return out


def filtrar_dataframe(
    df: pd.DataFrame,
    municipio: str,
    uf: str,
    nome_hospital: str,
    natureza: str,
    apenas_com_uti: bool,
    apenas_com_leitos_sus: bool,
) -> pd.DataFrame:
    if df.empty:
        return df

    out = df.copy()

    municipio_norm = remover_acentos(municipio)
    hospital_norm = remover_acentos(nome_hospital)

    if municipio_norm:
        out = out[out["_municipio_norm"].str.contains(re.escape(municipio_norm), na=False)]

    if uf and "unidade_da_federacao_onde_fica_o_hospital" in out.columns:
        out = out[out["unidade_da_federacao_onde_fica_o_hospital"].astype(str).str.upper().eq(uf)]

    if hospital_norm:
        out = out[out["_hospital_norm"].str.contains(re.escape(hospital_norm), na=False)]

    if natureza != "Todas" and "descricao_da_natureza_juridica_do_hosptial" in out.columns:
        if natureza == "Público":
            mask = out["descricao_da_natureza_juridica_do_hosptial"].astype(str).str.contains(
                "PUBLIC|FEDERAL|ESTADUAL|MUNICIPAL", case=False, regex=True, na=False
            )
        elif natureza == "Privado":
            mask = out["descricao_da_natureza_juridica_do_hosptial"].astype(str).str.contains(
                "PRIVADO", case=False, regex=True, na=False
            )
        elif natureza == "Filantrópico":
            mask = out["descricao_da_natureza_juridica_do_hosptial"].astype(str).str.contains(
                "FILANTROP|SEM FIM", case=False, regex=True, na=False
            )
        else:
            mask = pd.Series(True, index=out.index)

        out = out[mask]

    if apenas_com_uti and "quantidade_de_leitos_de_uti_do_hosptial" in out.columns:
        out = out[out["quantidade_de_leitos_de_uti_do_hosptial"] > 0]

    if apenas_com_leitos_sus and "quantidade_total_de_leitos_sus_do_hosptial" in out.columns:
        out = out[out["quantidade_total_de_leitos_sus_do_hosptial"] > 0]

    return out


def soma_coluna(df: pd.DataFrame, coluna: str) -> int:
    if coluna not in df.columns or df.empty:
        return 0
    return int(pd.to_numeric(df[coluna], errors="coerce").fillna(0).sum())


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.drop(columns=[c for c in df.columns if c.startswith("_")], errors="ignore").to_csv(
        index=False,
        sep=";",
        encoding="utf-8-sig",
    ).encode("utf-8-sig")


def json_bytes(df: pd.DataFrame) -> bytes:
    dados = df.drop(columns=[c for c in df.columns if c.startswith("_")], errors="ignore").to_dict(orient="records")
    return json.dumps({"total": len(dados), "hospitais_leitos": dados}, ensure_ascii=False, indent=2, default=str).encode("utf-8")


# ============================================================
# INTERFACE
# ============================================================

st.set_page_config(
    page_title="Hospitais e Leitos — DATASUS",
    page_icon="🏥",
    layout="wide",
)

st.title("🏥 Hospitais e Leitos — DATASUS")
st.caption("Consulta em Python/Streamlit usando a API de Dados Abertos do Ministério da Saúde.")

with st.expander("Sobre a API usada", expanded=True):
    st.markdown(
        f"""
        Endpoint consultado:

        `{URL}`

        A resposta esperada contém uma lista na chave `hospitais_leitos`.
        O aplicativo lê a API por paginação `limit`/`offset`, guarda em cache por 1 hora e aplica filtros localmente.
        """
    )

st.sidebar.header("Filtros")

municipio = st.sidebar.text_input(
    "Município",
    value="Goiânia",
    help="Pode digitar com ou sem acento. Ex.: Goiânia, Goiania, Brasília, Brasilia.",
)

uf = st.sidebar.selectbox("UF", options=UF_OPTIONS, index=UF_OPTIONS.index("GO"))

nome_hospital = st.sidebar.text_input("Nome do hospital contém", value="")

natureza = st.sidebar.selectbox(
    "Natureza jurídica",
    options=["Todas", "Público", "Privado", "Filantrópico"],
    index=0,
)

apenas_com_uti = st.sidebar.checkbox("Apenas hospitais com UTI", value=False)
apenas_com_leitos_sus = st.sidebar.checkbox("Apenas hospitais com leitos SUS", value=False)

st.sidebar.header("Configuração da API")

limit = st.sidebar.number_input("Limit por página", min_value=10, max_value=1000, value=500, step=50)
max_paginas = st.sidebar.number_input("Máximo de páginas", min_value=1, max_value=10000, value=1000, step=100)
sleep = st.sidebar.number_input("Pausa entre páginas", min_value=0.0, max_value=5.0, value=0.05, step=0.05)

usar_cache = st.sidebar.checkbox("Usar cache por 1 hora", value=True)

col_btn1, col_btn2 = st.columns([1, 4])

with col_btn1:
    consultar = st.button("Consultar API", type="primary")

with col_btn2:
    st.write("Clique para carregar/atualizar os dados da API e aplicar os filtros.")

if "df_base_hospitais" not in st.session_state:
    st.session_state["df_base_hospitais"] = None
    st.session_state["resumo_api"] = None

if consultar:
    status = st.empty()
    progress = st.progress(0)

    if usar_cache:
        df_base, resumo = coletar_hospitais_cache(int(limit), int(max_paginas), float(sleep))
    else:
        df_base, resumo = coletar_hospitais_api(
            limit=int(limit),
            max_paginas=int(max_paginas),
            sleep=float(sleep),
            status=status,
            progress=progress,
        )

    progress.empty()
    status.success("Consulta finalizada.")

    df_base = preparar_dataframe(df_base)

    st.session_state["df_base_hospitais"] = df_base
    st.session_state["resumo_api"] = resumo

df_base = st.session_state.get("df_base_hospitais")
resumo_api = st.session_state.get("resumo_api")

if df_base is None:
    st.info("Clique em **Consultar API** para começar.")
    st.stop()

df_filtrado = filtrar_dataframe(
    df=df_base,
    municipio=municipio,
    uf=uf,
    nome_hospital=nome_hospital,
    natureza=natureza,
    apenas_com_uti=apenas_com_uti,
    apenas_com_leitos_sus=apenas_com_leitos_sus,
)

st.divider()

if resumo_api:
    with st.expander("Resumo técnico da leitura da API", expanded=False):
        st.json(resumo_api)

st.subheader("Resultado")

if df_filtrado.empty:
    st.warning("Nenhum hospital encontrado com os filtros selecionados.")
    st.stop()

total_leitos = soma_coluna(df_filtrado, "quantidade_total_de_leitos_do_hosptial")
total_leitos_sus = soma_coluna(df_filtrado, "quantidade_total_de_leitos_sus_do_hosptial")
total_uti = soma_coluna(df_filtrado, "quantidade_de_leitos_de_uti_do_hosptial")
total_uti_sus = soma_coluna(df_filtrado, "quantidade_de_leitos_de_uti_sus_do_hosptial")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Hospitais", f"{len(df_filtrado):,}")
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
    ]

    colunas = [c for c in colunas_preferidas if c in df_filtrado.columns]
    mostrar_todas = st.checkbox("Mostrar todas as colunas", value=False)

    if mostrar_todas:
        st.dataframe(
            df_filtrado.drop(columns=[c for c in df_filtrado.columns if c.startswith("_")], errors="ignore"),
            use_container_width=True,
            height=600,
        )
    else:
        st.dataframe(df_filtrado[colunas], use_container_width=True, height=600)

with abas[1]:
    st.markdown("#### Por município")
    if "nome_do_municipio_onde_fica_o_hospital" in df_filtrado.columns:
        resumo_mun = (
            df_filtrado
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

    st.markdown("#### Por natureza jurídica")
    if "descricao_da_natureza_juridica_do_hosptial" in df_filtrado.columns:
        resumo_nat = (
            df_filtrado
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
            "Baixar CSV filtrado",
            data=csv_bytes(df_filtrado),
            file_name=f"hospitais_leitos_filtrado_{ts}.csv",
            mime="text/csv",
        )

    with col_d2:
        st.download_button(
            "Baixar JSON filtrado",
            data=json_bytes(df_filtrado),
            file_name=f"hospitais_leitos_filtrado_{ts}.json",
            mime="application/json",
        )

st.caption("Dados públicos via API de Dados Abertos do Ministério da Saúde. Conferir a data de atualização da fonte antes de uso decisório.")
