
# Hospitais e Leitos — filtros no request

Aplicação Python/Streamlit para consultar:

```text
https://apidadosabertos.saude.gov.br/assistencia-a-saude/hospitais-e-leitos
```

## Diferença desta versão

Esta versão **não aplica filtro local**.

Os filtros preenchidos na interface são enviados diretamente como parâmetros da URL, por exemplo:

```text
https://apidadosabertos.saude.gov.br/assistencia-a-saude/hospitais-e-leitos?nome_do_municipio_onde_fica_o_hospital=GOIANIA&unidade_da_federacao_onde_fica_o_hospital=GO&limit=100&offset=0
```

Se a API ignorar algum parâmetro, o app exibirá exatamente o que a API retornar.

## Como rodar localmente

```bash
pip install -r requirements.txt
streamlit run app_hospitais_leitos_api_request_filters.py
```

## Arquivos para Streamlit Cloud

Suba para o GitHub:

- `app_hospitais_leitos_api_request_filters.py`
- `requirements.txt`
