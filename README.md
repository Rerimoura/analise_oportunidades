# 🎯 Análise de Oportunidades — Clientes sem Compra

> Aplicativo Streamlit conectado ao banco Neon Cloud (dados anonimizados) para identificar e priorizar clientes inativos da força de vendas.

<div align="center">

![Python](https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.x-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon_Cloud-336791?style=for-the-badge&logo=postgresql&logoColor=white)
![Plotly](https://img.shields.io/badge/Plotly-Interactive-3F4F75?style=for-the-badge&logo=plotly&logoColor=white)

</div>

---

## 📋 Sobre o projeto

Distribuidoras com grandes carteiras de clientes perdem receita silenciosamente quando clientes deixam de comprar. Este app resolve isso com uma análise completa de inativos — do estratégico ao operacional:

- **Identifica** todos os clientes sem compra a partir de um período configurável
- **Prioriza** os 20 de maior valor histórico (maior ROI de reativação)
- **Classifica** o risco de perda em 4 faixas via funil de reativação
- **Monitora** a tendência mensal de novos clientes adormecidos
- **Distribui** a carteira por vendedor, cidade e situação de crédito
- **Exporta** todos os relatórios em Excel com um clique

---

## 📊 Visões disponíveis

```
1. Evolução de clientes atendidos por mês (ano atual x ano anterior)
2. Funil de reativação por faixa de risco (🟢 1-3m / 🟡 4-6m / 🟠 7-12m / 🔴 +12m)
3. Top 20 clientes inativos por faturamento histórico
4. Tendência de novos dormentes por mês + média móvel 3 meses
5. Distribuição por meses sem compra (barras horizontais com gradiente)
6. Pivot: situação de crédito × meses sem compra
7. Pivot: vendedor × meses sem compra
8. Pivot: cidade × meses sem compra
9. Tabela detalhada completa com exportação Excel
```

---

## 🏗️ Arquitetura

```
Neon Cloud (PostgreSQL)
        │
        │  psycopg2 + SSL
        ▼
app_oportunidades.py (Streamlit)
        │
        ├── get_clientes_sem_compra()   → query principal com filtros dinâmicos
        ├── get_evolucao_clientes()     → clientes atendidos por mês
        ├── get_top20_inativos()        → faturamento histórico dos inativos
        ├── get_novos_dormentes_por_mes() → tendência de adormecimento
        └── _run_query()               → retry automático em quedas de SSL
```

---

## ⚙️ Configuração local

### 1. Clone o repositório

```bash
git clone https://github.com/SEU_USUARIO/SEU_REPO.git
cd SEU_REPO
```

### 2. Crie o ambiente virtual e instale dependências

```bash
python -m venv venv
source venv/bin/activate        # Linux/Mac
venv\Scripts\activate           # Windows

pip install -r requirements.txt
```

### 3. Configure as credenciais

Crie a pasta e o arquivo de secrets:

```bash
mkdir .streamlit
```

Crie o arquivo `.streamlit/secrets.toml`:

```toml
[postgres]
host     = "ep-xxxx.us-east-1.aws.neon.tech"
database = "neondb"
user     = "neondb_owner"
password = "sua-senha-neon"
port     = 5432
```

> ⚠️ **Nunca versione o `secrets.toml`** — ele já está no `.gitignore`.

### 4. Execute o app

```bash
streamlit run app_oportunidades.py
```

---

## 🚀 Deploy no Streamlit Community Cloud

1. Faça o push do repositório para o GitHub (ver instruções abaixo)
2. Acesse [share.streamlit.io](https://share.streamlit.io) e conecte sua conta GitHub
3. Clique em **New app** → selecione o repositório → `app_oportunidades.py`
4. Em **Advanced settings → Secrets**, cole o conteúdo do seu `secrets.toml`
5. Clique em **Deploy** — o app fica público em `https://SEU_APP.streamlit.app`

---

## 📁 Estrutura do repositório

```
analise-oportunidades-clientes/
│
├── app_oportunidades.py      # App principal
├── requirements.txt          # Dependências Python
├── .gitignore                # Exclui secrets e venv
├── README.md                 # Este arquivo
│
└── .streamlit/
    └── secrets.toml          # Credenciais (NÃO versionar)
```

---

## 🔒 Sobre os dados

Este app conecta ao banco **Neon Cloud** com dados **100% anonimizados** pelo [Pipeline de Anonimização Cloud](https://github.com/Rerimoura/anonimizar_dados):

- Razões sociais, CNPJs e cidades são fictícios gerados com Faker (pt_BR)
- Valores financeiros são anonimizados com fator aleatório (~55–80%)
- Chaves de relacionamento (códigos de cliente, vendedor, mercadoria) são preservadas
- Nenhum dado real é exposto publicamente

---

## 🔧 Filtros disponíveis

| Filtro | Comportamento |
|---|---|
| **Fornecedor** | Filtra vendas por nome do fornecedor (anonimizado) |
| **Cidade** | Filtra pela cidade fictícia do cliente |
| **Vendedor** | Filtra pelo último vendedor que atendeu o cliente |

> Selecionar "Todos" / "Todas" desativa o filtro correspondente.

---

## 📦 Dependências

```
streamlit
pandas
psycopg2-binary
plotly
xlsxwriter
```

---

## 📄 Licença

MIT License — sinta-se livre para usar, adaptar e distribuir.

---

<div align="center">

Desenvolvido por **Rerisson Moura** — Coordenador de Dados | BI & Big Data | 8+ anos

[![LinkedIn](https://img.shields.io/badge/LinkedIn-rerimoura-0077B5?style=flat-square&logo=linkedin)](https://linkedin.com/in/rerimoura)
[![Portfólio](https://img.shields.io/badge/Portfólio-artools--phi.vercel.app-2563EB?style=flat-square&logo=globe)](https://artools-phi.vercel.app)

</div>
