
# Hospitais e Leitos — DATASUS / Streamlit

Aplicação Python/Streamlit para consultar a API:

```text
https://apidadosabertos.saude.gov.br/assistencia-a-saude/hospitais-e-leitos
```

## Como rodar localmente

```bash
pip install -r requirements.txt
streamlit run app_hospitais_leitos_api.py
```

## O que o app faz

- Lê a API por paginação `limit` e `offset`.
- Espera a resposta na chave `hospitais_leitos`.
- Permite filtrar por município, UF, nome do hospital, natureza jurídica e presença de UTI/leitos SUS.
- Mostra resumo de leitos.
- Permite baixar CSV e JSON.

## Arquivos para Streamlit Cloud

Suba para o GitHub:

- `app_hospitais_leitos_api.py`
- `requirements.txt`
