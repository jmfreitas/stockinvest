# Radar de Liquidações · S&P 500 e Nasdaq 100

Duas páginas estáticas (GitHub Pages):

- `index.html` — **Radar de liquidações**: patamares de preço, VIX e calendário de risco.
- `oportunidades.html` — **Oportunidades**: ações do S&P 500 e Nasdaq 100 ordenadas pelo potencial face ao preço-alvo médio dos analistas, com filtros de qualidade.

## Radar de liquidações

- **Indicador de risco (0–100)** de vendas forçadas, calculado a partir da tendência, do drawdown, do VIX, da curva do VIX, da última sessão e dos eventos próximos.
- **Gráfico** de 1 ano com as médias de 50 e 200 sessões e os patamares desenhados.
- **Escada de patamares**: máximo de 52 semanas, médias, mínimos de 20/60/250 sessões e números redondos, com a distância em % e em "dias típicos".
- **VIX e VIX3M**: regime de volatilidade e curva invertida.
- **Calendário de 60 dias**: vencimento de opções, triple witching, Fed, CPI, fim de mês e de trimestre, sessões curtas e feriados da NYSE.

## Oportunidades

- Tabela ordenável: preço, alvo médio, **potencial**, número de analistas, consenso (1 = compra forte … 5 = venda), queda desde o máximo de 52 semanas, P/L futuro, FCF yield, dívida líquida/EBITDA, **revisão do EPS esperado nos últimos 90 dias**, crescimento das receitas e capitalização.
- Filtros: índice, setor, consenso, mínimo de analistas (10 por omissão), capitalização e pesquisa.
- **Sinais de alerta**, escondidos por omissão: FCF negativo, revisões a descer mais de 5%, lucros a cair mais de 20%, dívida líquida acima de 4× o EBITDA, alvos muito dispersos.
- Gráfico do potencial mediano por setor, para veres para onde a rotação empurrou os preços.

## Dados

Os dados são atualizados automaticamente todos os dias úteis por uma GitHub Action. Não é preciso servidor nem chaves de API.

## Instalar (5 minutos)


1. Cria um repositório novo no GitHub (ex.: `radar-liquidacoes`), público, ou privado se tiveres um plano pago com Pages.
2. Carrega todos os ficheiros desta pasta, incluindo a pasta `.github` e o ficheiro `.nojekyll`.
   No site do GitHub: **Add file → Upload files** e arrasta o conteúdo descompactado.
3. **Settings → Actions → General → Workflow permissions**: escolhe **Read and write permissions** e grava.
4. **Actions → "Atualizar dados de mercado" → Run workflow**. Isto cria `data/market.json` com os dados reais.
5. **Settings → Pages → Build and deployment**: Source = *Deploy from a branch*, Branch = `main`, pasta `/ (root)`.
6. Passados 1–2 minutos, a página fica em `https://<o-teu-utilizador>.github.io/radar-liquidacoes/`.

A partir daí, a Action corre todos os dias úteis às 21:45 UTC, depois do fecho de Wall Street.

## Manutenção

- **Datas da Fed e do CPI**: estão no topo do `<script>` em `index.html` (`FIXED_EVENTS`). Atualizar uma vez por ano em
  federalreserve.gov/monetarypolicy/fomccalendars.htm e bls.gov/schedule/news_release/cpi.htm.
  As datas atuais vão até dezembro de 2027.
- **Feriados, vencimentos de opções e fins de trimestre** são calculados automaticamente.
- O passo dos fundamentais está marcado como opcional: se a Yahoo o bloquear, os preços continuam a ser atualizados e a página das oportunidades mostra os dados da última corrida boa.
- **Fontes dos preços**: a Yahoo bloqueia muitas vezes os servidores do GitHub (erro 429). Por isso, cada série tem alternativas: o **FRED** (Reserva Federal de St. Louis) para o S&P 500 e o Nasdaq 100, e a **CBOE** (fonte oficial) para o VIX e o VIX3M. O FRED só tem fechos e pode ter um dia de atraso. O rodapé da página mostra que fonte foi usada.
- **Fundamentais bloqueados?** Não há alternativa gratuita aos preços-alvo da Yahoo. Se a Action não os conseguir obter, corre no teu computador (precisa só de Python 3):
  ```
  python scripts/fetch_fundamentals.py
  git add data && git commit -m "Fundamentais" && git push
  ```
- Se a Action falhar, recebes um email do GitHub e a página continua com os últimos dados bons.

## Ficheiros

| Ficheiro | Para quê |
|---|---|
| `index.html` | A página (HTML, CSS e JS num só ficheiro) |
| `data/market.json` | Dados gerados pela Action, não editar à mão |
| `oportunidades.html` | Página das oportunidades |
| `scripts/fetch_data.py` | Descarrega os preços (só biblioteca padrão do Python) |
| `scripts/fetch_fundamentals.py` | Composição dos índices (Wikipedia) e preços-alvo e fundamentais (Yahoo). Demora 3–6 minutos |
| `data/fundamentals.json`, `data/universe.json` | Gerados pela Action |
| `.github/workflows/update-data.yml` | Agendamento diário |
| `scripts/make_demo.mjs` | Gera `preview.html` com dados simulados, opcional |

## Limites

Não existem dados públicos de liquidações nas ações, como há nas cripto (ex.: Coinglass). A página mostra **onde** e **quando** o risco de vendas em cascata é maior, não prevê liquidações. O indicador é heurístico e serve como ferramenta de informação. Não é aconselhamento financeiro.
