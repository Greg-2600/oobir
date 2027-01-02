# OOBIR — AI-Powered Stock Analysis Platform

![Python](https://img.shields.io/badge/Python-3.13+-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/REST_API-FastAPI-green?logo=fastapi)
![Docker](https://img.shields.io/badge/Cloud_Native-Docker-blue?logo=docker)
![AI](https://img.shields.io/badge/AI-Ollama_LLM-purple?logo=ai)
![HTML5](https://img.shields.io/badge/Web_UI-HTML5_CSS3_JS-orange?logo=html5)
![Tests](https://img.shields.io/badge/Tests-1819_Passing-brightgreen)
![Status](https://img.shields.io/badge/Status-Production_Ready-success)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23966299.svg)](https://doi.org/10.5281/zenodo.23966299)
[![CI](https://github.com/Greg-2600/oobir/actions/workflows/ci.yml/badge.svg)](https://github.com/Greg-2600/oobir/actions/workflows/ci.yml)
[![Security](https://github.com/Greg-2600/oobir/actions/workflows/security.yml/badge.svg)](https://github.com/Greg-2600/oobir/actions/workflows/security.yml)
[![UI Selenium Smoke](https://github.com/Greg-2600/oobir/actions/workflows/ui-selenium.yml/badge.svg)](https://github.com/Greg-2600/oobir/actions/workflows/ui-selenium.yml)

> **Enterprise-grade stock analysis combining REST APIs, AI-powered insights, technical & fundamental analysis in a cloud-native architecture**

## 🚀 What is OOBIR?

**OOBIR** is a production-ready **REST API-first stock analysis platform** powered by artificial intelligence and built with modern cloud-native architecture. Developed in **Python** with **FastAPI**, containerized with **Docker**, and enhanced by **Ollama LLM**, OOBIR delivers comprehensive stock market intelligence through both **fundamental** and **technical analysis** approaches.

**Key Differentiators:**

- 🔌 **REST API First**: 53 production-ready endpoints including data, AI analysis, ownership/analyst data, trading strategy, ML prediction, batch export, and screener routes with auto-generated OpenAPI docs
- 🤖 **AI-Powered**: Local Ollama LLM (Llama 3.2) for privacy-preserving intelligent analysis
- ☁️ **Cloud-Native**: Docker containerization for deployment anywhere (AWS, Azure, GCP, on-premises)
- 🐍 **Python-Driven**: Modern Python 3.13+ with type hints, async support, and clean architecture
- 📊 **Dual Analysis**: Combines fundamental metrics (P/E, earnings) with technical indicators (SMA, RSI, MACD)
- 🌐 **Triple Interface**: CLI tool, REST API, and interactive Web UI—all powered by single codebase

## Table of Contents

- [Quick Start](#-quick-start-2-minutes)
- [Bootstrapping Historical Data](#bootstrapping-historical-data)
- [Operations Guide](docs/OPERATIONS.md)
- [Deployment Guide](DEPLOY.md)
- [Azure Compose Deployment](deploy/azure-compose/README.md)
- [Azure k3s Rollback](docs/AZURE_K3S.md)
- [API Versioning and Deprecation Policy](docs/API_VERSIONING.md)
- [Changelog](CHANGELOG.md)
- [Key Features](#-key-features)
- [Machine Learning Predictions](#machine-learning-predictions)
- [REST API](#rest-api)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)

### Technology Stack

| Layer | Technology | Purpose |
| ------- | ----------- | --------- |
| **Backend** | Python 3.13+ | Core business logic and data processing |
| **REST API** | FastAPI | High-performance async API endpoints |
| **AI/LLM** | Ollama (Llama 3.2) | Local, privacy-preserving AI analysis |
| **ML** | scikit-learn | Gradient-boosted price-direction model + backtesting |
| **Frontend** | HTML5/CSS3/JavaScript | Interactive Web dashboard |
| **Containers** | Docker & Docker Compose | Cloud-native deployment |
| **Data Source** | yfinance (Stooq fallback for UI and ML price history) | Real-time market data |
| **Time-Series DB** | TimescaleDB | Price history & technical indicator storage |

### Analysis Capabilities

- **📊 Fundamental Analysis**: P/E ratios, earnings, balance sheets, income statements, analyst targets
- **📈 Technical Analysis**: Candlestick charts, SMA (20/50), RSI, MACD, Bollinger Bands, volume analysis
- **💼 Trading Strategy**: AI-generated entry/exit targets, stop loss, risk/reward ratios, timeframe recommendations
- **🤖 AI-Powered Insights**: LLM-generated recommendations, sentiment analysis, pattern recognition
- **🧠 ML Forecasts**: scikit-learn price-direction model with interactive AI Predictions lab
- **🔄 Correlation Analysis**: N×N rolling correlation heatmap with hierarchical clustering dendrogram
- **📉 Volatility Lab**: Implied volatility, IV Rank, IV Percentile, and volatility cone charts
- **🎲 Monte Carlo Backtesting**: Strategy backtesting with 1K–50K simulation runs and percentile outcomes
- **🎯 Portfolio Optimization**: Efficient frontier with tangency portfolio (maximum Sharpe ratio)
- **📅 Earnings Calendar**: Upcoming and historical earnings with EPS surprise data
- **💰 Dividend Tracking**: Ex-dates, pay dates, yield-on-cost and dividend income projections, with a versioned JSON backup of the saved holdings
- **💼 Portfolio Tracker**: Holdings with P&L, sector allocation donut chart, localStorage persistence, and a versioned JSON backup
- **⭐ Watchlist**: Sortable multi-ticker watchlist with price/volume/change data, localStorage persistence, and a versioned JSON backup
- **🏦 Options Analyzer**: Live option chain with calls/puts, Greeks (delta/gamma/theta/vega), and P&L builder
- **🌐 REST API**: 53 production-ready endpoints with OpenAPI documentation
- **☁️ Cloud-Native**: Docker containerization for any cloud (AWS, Azure, GCP) or on-premises

## 📸 Screenshots

### Landing Page — Stock Screener

![Landing Page](docs/screenshots/01_landing_page.png)

### Stock Analysis — Overview & Trading Strategy

![Stock Overview](docs/screenshots/02_stock_overview.png)

### Company Summary & Price History Chart

![Fundamentals & Chart](docs/screenshots/04_fundamentals_data.png)

### REST API Documentation (Swagger UI)

![API Docs](docs/screenshots/05_api_docs.png)

### Stock Screener Page

![Stock Screener](docs/screenshots/06_stock_screener.png)

### Market Briefing — Daily Dashboard

![Market Briefing](docs/screenshots/07_market_briefing.png)

---

## ⚡ Quick Start (2 Minutes)

### Using Docker (Recommended)

```bash
# 1. Create .env and replace the placeholder credentials
#    Compose requires POSTGRES_PASSWORD and OOBIR_API_KEYS.
cp .env.example .env

# 2. Start the stack. AI analysis is off by default and Ollama is optional.
docker compose up -d --build

# 3. Optional: enable AI. Use the local Ollama profile:
docker compose --profile ollama up -d --build
docker compose --profile ollama exec oobir_ollama ollama pull huihui_ai/llama3.2-abliterate:3b
# Then set OOBIR_AI_ENABLED=true for the app.
#
# Or use a hosted OpenAI-compatible backend instead of Ollama:
# OOBIR_AI_ENABLED=true
# OOBIR_LLM_BACKEND=openai_compatible
# OOBIR_LLM_BASE_URL=https://your-provider.example/v1
# OOBIR_LLM_MODEL=your-model-name
# OOBIR_LLM_API_KEY=replace-with-your-provider-api-key

# 4. Access the platform
# 🌐 Web UI: http://localhost:2009
# 📚 API Docs: http://localhost:2010/docs
# ✅ Health Check: curl http://localhost:2010/health

# Note: UI port 2009 is intentional, chosen to reflect Bitcoin's first year (2009).
```

PostgreSQL is not published on the host; it is reachable only from other
Compose services at `postgres:5432`. Compose has no default database password
or API key. Copy `.env.example` to `.env`, change both values, and keep the
result out of git. Set `OOBIR_ENV=production` (or `prod`) to make the app refuse
to start when `OOBIR_API_KEYS` or `PGPASSWORD` is missing instead of using the
development fallbacks.

### Local Development

```bash
# 1. Setup Python environment
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 2. Start API server (direct runs default to 127.0.0.1:8000)
python flow_api.py
# API runs on http://localhost:8000

# 3. Serve Web UI (separate terminal)
cd web && python -m http.server 2009
# Open http://localhost:2009/?api_base=http://localhost:8000
```

**That's it!** Search for any stock ticker (e.g., AAPL, MSFT, TSLA) in the Web UI to see real-time analysis.

## Bootstrapping Historical Data

After `docker compose up -d --build`, run the bootstrap script to fetch all S&P 500 prices and fundamentals and load them into Postgres:

```bash
scripts/bootstrap_db_data.sh
```

Optional overrides:

```bash
# Use a custom ticker file
scripts/bootstrap_db_data.sh sp500_tickers.txt

# Increase fetch batch size (default: 50)
BATCH_SIZE=75 scripts/bootstrap_db_data.sh

# The sync tooling accepts the same cap under its shared variable
OOBIR_SYNC_BATCH_SIZE=75 scripts/bootstrap_db_data.sh
```

The script handles everything in one shot: fetches price history and fundamentals from Yahoo Finance, loads both into Postgres, computes technical indicators, and prints a summary of loaded ticker counts.

### Verify loaded data

```bash
docker compose exec postgres psql -U oobir -d oobir -c "
SELECT COUNT(DISTINCT ticker) AS price_tickers FROM price_history;
SELECT COUNT(DISTINCT ticker) AS fundamentals_tickers FROM fundamentals;
SELECT COUNT(DISTINCT ticker) AS indicator_tickers FROM technical_indicators;
"
```

### Incremental daily refresh

The `daily-sync` container runs automatically on weekdays at 6 PM ET, keeping prices, fundamentals, and technical indicators up to date for all tracked tickers. To trigger a manual sync:

```bash
# Sync all tracked tickers
docker compose exec daily-sync python scripts/daily_sync.py

# Sync specific tickers only
docker compose exec daily-sync python scripts/daily_sync.py AAPL MSFT TSLA

# Prices only or fundamentals only
docker compose exec daily-sync python scripts/daily_sync.py --prices-only
docker compose exec daily-sync python scripts/daily_sync.py --fundamentals-only
```

When no tickers are given, the sync also adds S&P 500 members that are not in
the database yet. It adds up to 50 new members per run and fetches about one
year of prices for each new member. The constituent list comes from the public
Wikipedia page when it is reachable and has a plausible size, otherwise the
checked in `sp500_tickers.txt` is used. The other file,
`sp500_missing_tickers.txt`, stays unchanged because the ML universe reads it
and it is an older subset of the index. Runs with explicit tickers keep the
previous behavior and do not preload.

Resource limits and locking keep one sync from consuming all RAM on a 4 GB
server:

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `OOBIR_SYNC_BATCH_SIZE` | `50` | Tickers fetched per batch. A short pause between batches lets memory be released. |
| `OOBIR_SYNC_MAX_TICKERS` | `0` | Optional per-run cap; `0` or unset means all tracked tickers. |
| `OOBIR_SYNC_BATCH_PAUSE` | `1.0` | Seconds to sleep between batches. |
| `OOBIR_SYNC_LOCK` | `oobir-daily-sync.lock` in the process temporary directory (`tempfile.gettempdir()`, often `/tmp`, overridable with `TMPDIR`) | Process lock. A second sync exits non-zero without fetching. |
| `OOBIR_HEAVY_JOB_LOCK` | off | Optional shared lock path (or `1` for `oobir-heavy-job.lock` in the process temporary directory) used by both sync and ML jobs. |
| `OOBIR_SP500_PRELOAD` | `1` | Set to `0` to turn off the preload of new S&P 500 members. |
| `OOBIR_SP500_PRELOAD_MAX_NEW` | `50` | New index members added per run. `0` adds none. |
| `OOBIR_SP500_PRELOAD_PERIOD` | `1y` | yfinance period for the first fetch of a new member. |
| `OOBIR_SP500_SOURCE` | `auto` | Set to `fallback` to skip Wikipedia and use `sp500_tickers.txt`. |

The `--no-sp500-preload` flag turns off preload for one run. The
`OOBIR_SYNC_MAX_TICKERS` cap applies to the combined list, with tracked tickers
first. If the cap leaves no room, no new members are added that run and the
sync says so in its preload summary.

Do not run a full daily sync and an ML train/backtest at the same time on a small
host. For an explicit cross-guard, set `OOBIR_HEAVY_JOB_LOCK` to the same path
for the sync and the API/ML process; a running sync then rejects a new ML job
(and vice versa). The sync always holds its own `OOBIR_SYNC_LOCK`.

## 🎯 Key Features

### 1. Interactive Web Dashboard

- **Real-time stock search** with instant data loading
- **Professional candlestick charts** with hover tooltips
- **Technical indicators overlay**: SMA 20 (blue), SMA 50 (orange), Bollinger Bands (purple)
- **On-demand AI analysis** via buttons (no slow auto-loading)
- **Responsive design** optimized for desktop and tablet
- **Exploration rail** for quick backtracking and recent ticker jumps
- **Saved compare workspace** to pin and compare multiple tickers side-by-side
- **Market radar cards** for biggest moves, volume standouts, and dividend names
- **Since-last-view context** with change badges and optional revisit markers
- **Enhanced Data Visualization**:
  - ✓ **Color-coded Fundamentals**: Green (good) / Red (bad) indicators for P/E, PEG, Dividend Yield, etc.
  - ✓ **Smart Analyst Targets**: Visual arrows (↑↓→) showing upside/downside potential vs current price
  - ✓ **Option Chain Summary**: Simplified call/put analysis with In-The-Money, Volume, Open Interest metrics
  - ✓ **Technical Signal Cards**: Visual bars for RSI, Stochastic, ADX with color-coded signals (Overbought/Oversold/Neutral)
  - ✓ **Hover Tooltips Everywhere**: Non-technical explanations for every metric — fundamentals, technical indicators, section nav chips, ML Model Lab controls, and result cards. Just hover over `?` circles or any labeled element for plain-English explanations.

- **Dark Mode**: Toggle between light and dark themes with system preference detection and localStorage persistence. Dark theme features slate-blue tones (`bg: rgb(15,23,42)`, header `rgb(30,41,59)`).

- **Custom Favicon**: SVG favicon (`favicon.svg`) with blue rounded rectangle and "oo" monogram, matching the brand across all HTML pages

### 2. Market Briefing Dashboard

- **Single-screen daily overview** (`web/dashboard.html`) that fits the viewport without scrolling
- **Everything at a glance**: index snapshot, futures & pre-market, Fear & Greed, top movers, ML direction signals, earnings this week, key macro events and sector rotation
- **Hourly auto-refresh** with a manual refresh button
- **Per-section loading states** so every card shows progress while its data is in flight
- **Full company names and floating tooltips** with sector and industry detail on hover
- **Zero-config** — resolves the API from the serving origin, so it works behind any reverse proxy
- **Easy to find** — linked from the header nav on every page, plus a promo banner on the landing page and a quick link on the search page

### 3. Comprehensive REST API

- **53 production endpoints** spanning data, ownership/analyst data, AI analysis, trading strategy, ML prediction, batch export, screener, caching, and health checks
- **Auto-generated documentation** with Swagger UI
- **CORS enabled** for web applications
- **Health monitoring** for app and AI services
- **Error handling** with meaningful HTTP status codes

### 4. Machine Learning Price-Direction Lab

- **Pure scikit-learn** directional model — no LLM in the request path
- **Interactive Model Lab** (`web/predictions.html`) with live-tunable model, horizon, margin, feature groups, folds, and train cap
- **Four estimator families**: gradient boosting, random forest, extra trees, logistic regression
- **Walk-forward backtesting** with honest metrics (accuracy, balanced accuracy, per-class F1, majority baseline)
- **Feature drivers** via permutation importance, plus label/class balance
- **Date-bounded TimescaleDB history fetch** and in-process result caching for responsiveness

### 5. AI-Powered Analysis & Trading Strategy

- **Fundamental analysis**: Company metrics, growth trends, financial health
- **Technical analysis**: Chart patterns, indicator interpretation, trend identification
- **Balance sheet analysis**: Asset quality, debt levels, liquidity
- **Income statement analysis**: Revenue trends, profitability, margins
- **News sentiment**: AI-powered sentiment from recent articles
- **Action recommendations**: Buy/sell/hold with detailed reasoning
- **Trading strategy**: Entry/exit targets, stop loss, risk/reward ratios, timeframe—all intelligently calculated from technical indicators and analyst targets

### 6. Intelligent Caching Layer

- **Market-aware SQLite caching** for all data and AI endpoints
- **Smart expiration logic** respecting US stock market hours (9:30 AM - 4:00 PM ET)
- **Cache management APIs** for stats, selective invalidation, and full flush
- **Performance optimization** reducing external API calls and LLM inference by up to 10x
- **Transparent operation** with automatic cache hit/miss handling—no configuration needed

### 7. Cloud-Native Architecture

- **Docker containerization** for consistent deployment
- **Multi-container orchestration** with Docker Compose
- **Service mesh** (Ollama + FastAPI + Nginx) with automatic health checks
- **Horizontal scalability** via stateless design
- **Environment parity** across dev, staging, production

### 8. Dual Analysis Approach

**Fundamental Analysis:**

- P/E ratio, market cap, EPS, dividend yield
- Balance sheet: assets, liabilities, equity
- Income statement: revenue, operating income, net income
- Analyst targets and consensus recommendations
- Earnings calendar and corporate events

**Technical Analysis:**

- 120+ days of OHLCV (candlestick) data
- Moving averages: SMA 20, SMA 50
- Volatility indicators: Bollinger Bands
- Momentum: RSI (14-period)
- Trend: MACD with signal line
- Volume analysis and patterns

### 9. Intelligent Trading Strategy Generation

**Automatically Generated Entry/Exit Strategy:**

- **Entry Targets**: Calculated from technical support levels and analyst targets
- **Exit Targets**: Three levels (conservative 5%, moderate 10%, aggressive 20%)
- **Stop Loss**: Determined from key technical support and SMA levels
- **Risk/Reward Ratio**: Calculated for position sizing and trade validation
- **Timeframe**: Intelligently suggested based on strategy confidence (1-6 months)
- **Confidence Levels**: HIGH/MEDIUM/LOW based on signal strength from multiple technical indicators
- **Integrated Analysis**: Combines RSI, MACD, Moving Averages, Bollinger Bands with analyst price targets

**Strategy Types:**

- **LONG**: Bullish setup with bullish technical signals (≥65% bullish indicators)
- **SHORT**: Bearish setup with bearish signals (≤35% bullish indicators)
- **WAIT**: Neutral/mixed signals with unclear direction (<35% or >65% threshold not met)

All strategies are displayed in the Web UI with color-coded cards (green for LONG, red for SHORT, gray for WAIT) and include supporting technical signals for validation.

### 10. Advanced Analysis Pages

Ten dedicated single-page tools for deep-dive market analysis, all accessible from the main nav on every page:

#### 📊 Correlation Matrix (`correlation-matrix.html`)

- **N×N rolling correlation heatmap** for up to 40 tickers with configurable window (5–200 days)
- **Hierarchical clustering dendrogram** auto-reorders rows/columns by similarity
- **Color scale** from red (negative) through white (zero) to blue (positive)
- **Live fetch** of any ticker from the API — no pre-loaded universe required
- **NaN guards** and missing-data handling for incomplete datasets

#### 📉 Volatility Dashboard (`volatility.html`)

- **Implied Volatility (IV)** chart over rolling 6-month windows
- **IV Rank** — current IV vs. the 1-year range (0–100%)
- **IV Percentile** — percentage of days in the past year below current IV
- **Volatility Cone** — overlay of IV term structure (30/60/90 day) vs. historical realized vol
- **Historical Volatility** (realized) with std deviation and percentile
- **Stock vs. Market** comparison using SPY as the market proxy

#### 🔄 Backtester (`backtest.html`)

- **Monte Carlo simulation** (1,000–50,000 runs) with configurable initial capital ($1K–$10M)
- **Entry/Exit strategies**: SMA crossover, buy-and-hold, and custom price targets
- **Position sizing**: Fixed amount or fixed % of portfolio
- **Results**: Portfolio balance distribution, percentile outcomes, max drawdown, Sharpe-like ratio
- **NaN guard** preventing crashes when no trades occur (e.g., SMA crossover produces no signals)

#### 🎯 Portfolio Optimizer (`optimizer.html`)

- **Efficient Frontier** computation across 10–100 portfolios with risk-free rate
- **Tangency portfolio** highlighted — maximum Sharpe ratio
- **Risk/Return scatter** with color-coded portfolios (green = efficient, red = dominated)
- **Asset inputs**: Add tickers with allocation %, expected return, and volatility
- **Null-safe**: Handles empty or zero-variance inputs gracefully

#### 📰 News Sentiment Timeline (`news-timeline.html`)

- **Price vs. sentiment overlay chart** — normalized price line with bullish/bearish article bars grouped by week
- **Mock news fallback** when yfinance returns no articles (ensures page always renders)
- **Sentiment-colored article cards** — green (bullish >0.2), red (bearish <-0.2), gray (neutral)
- **Source attribution** and date display on each article

#### 📅 Earnings & Dividend Calendar (`calendar.html`)

- **Upcoming earnings** with confirmed/expected badges, EPS estimates, and time-of-day (BM/AM/PM)
- **Historical earnings** surprise data (actual vs. estimated)
- **Dividend dates**: Ex-date, pay date, amount, yield — with a dividend calendar heatmap
- **Market indices**: Broad market events (FOMC, CPI, NFP) as informational chips

#### 💰 Dividend Tracker (`dividends.html`)

- **Holdings table** with shares, cost basis, yield on cost, and projected income
- **JSON backup**: Export downloads a versioned file. Import merges holdings with the same symbol and date, or replaces the list after confirmation
- **State persisted** in the browser and on the server (`GET`/`PUT /api/holdings/dividends`)

#### 💼 Portfolio Tracker (`portfolio.html`)

- **Holdings table**: Ticker, shares, cost basis, current price, total value, unrealized P&L ($ and %)
- **Sector allocation donut chart** with labeled percentages
- **Individual ticker cards** with 7-day mini-chart, P&L, and yield
- **"Add ticker" form** to append new positions to the holdings list
- **JSON backup**: Export downloads a versioned file of the saved holdings. Import merges by symbol or replaces the list after confirmation
- **State persisted** in the browser and on the server (`GET`/`PUT /api/holdings/portfolio`), so another browser can load the same list

#### ⭐ Watchlist (`watchlist.html`)

- **Sortable watchlist table**: Ticker, price, 1D/1W/1M change, volume, market cap, P/E
- **Color-coded change cells**: Green for up, red for down
- **"Add ticker" chip** to append new tickers without navigating away
- **JSON backup**: Export downloads a versioned file. Import merges by symbol or replaces the list after confirmation
- **Saved in the browser and on the server** (`GET`/`PUT /api/holdings/watchlist`) — the list survives a browser restart and loads on another browser

#### 🏦 Options Analyzer (`options.html`)

- **Option chain table** for a given ticker at a given expiration
- **Calls and puts** split into In-The-Money and Out-of-The-Money sections
- **Columns**: Strike, Last, Chg, Bid, Ask, Volume, Open Interest, IV, Delta, Gamma, Theta, Vega
- **Strategy builder**: Leg-by-leg option position entry with combined P&L view
- **Expiration date picker** — fetch chains for any available expiry

#### 📈 Sector Comparison (`compare-sectors.html`)

- **Compare up to 6 sectors/industries** across 8 metrics: 1-month return, 1-year return, P/E, Forward P/E, PEG, Div Yield, 52-week beta, 5-year revenue growth
- **Horizontal bar chart** per metric with best-in-class highlighted in blue
- **Ranking table** with weighted composite score

#### 📋 Market Briefing (`dashboard.html`)
>
> 📖 **Deep dive:** see [`docs/MARKET_BRIEFING.md`](docs/MARKET_BRIEFING.md).

The single-page daily market overview — everything worth knowing at a glance, on one screen, refreshed automatically.

- **Fits a single screen** — the page pins to the viewport (`100vh`, no page scroll) and lays out as a responsive grid that adapts to the window size
- **Index snapshot** — SPY, QQQ, DIA and IWM with live price, % change and the full fund name
- **Futures & pre-market** — S&P 500, Nasdaq, Russell, Oil, Gold and DXY with instrument descriptions
- **Sentiment panel** — Fear & Greed gauge (0–100) alongside VIX, put/call ratio and advance/decline breadth
- **Top movers** — ranked by absolute move with price, % change, volume and a `GAP` badge for moves over 5%
- **ML direction signals** — 5-day model prediction with confidence bar per ticker
- **Earnings this week** — BMO/AMC badge, date and EPS estimate per company
- **Key macro events** — ISM, Retail Sales, NFP, CPI and FOMC with high/medium impact ratings
- **Sector rotation** — 2×5 heatmap of the 10 SPDR sectors across 3M/6M/YTD/1Y, leaders on the left, laggards on the right
- **Company names everywhere** — full legal names from `/api/fundamentals-db`, with a per-symbol fallback for tickers outside the bulk list
- **Floating tooltips** — hover any ticker for its full name plus sector and industry; hover futures, macro events and sectors to see what each row measures
- **Per-section loading indicators** — every card shows an animated `LOADING` state while its data is in flight, then swaps to content
- **Auto-refreshes every 60 minutes** — plus a manual `↻ Refresh` button

The dashboard needs no API key configuration of its own: it calls the same-origin `/api/*` paths through nginx, so it works unchanged behind a reverse proxy.

#### Where to find it

| Entry point | What you see |
| --- | --- |
| **Header nav** on every page | A `Briefing` link, last in the primary nav |
| **Stock Screen** (`index.html`) | A promo banner above the Market Radar, with a "Refreshes hourly" badge |
| **Search** (`search.html`) | A "Market Briefing" quick-link pill |
| **Direct URL** | `/dashboard.html` |

### 11. Database Infrastructure

- **TimescaleDB** (PostgreSQL extension) as the primary time-series store for price history and technical indicators
- **Hypertable partitioning** on `price_history` and `technical_indicators` tables for fast queries on large datasets
- **Chunk pruning** on date-bounded fetches — ML price history queries avoid scanning expired chunks
- **Batch fundamentals API** (`GET`/`POST /api/batch/fundamentals`) for bulk-loading S&P 500+ tickers in a single call; the GET form accepts `?symbols=AAPL,MSFT` and works through the read-only web proxy
- **Incremental sync** via `daily-sync` container that runs on weekdays at 6 PM ET

## 🏗️ Architecture

### System Architecture

```text
┌─────────────────────────────────────────────────────────────┐
│                    PRESENTATION LAYER                        │
│  ┌──────────────┬──────────────┬──────────────────────────┐ │
│  │  CLI Tool    │   REST API   │   Interactive Web UI     │ │
│  │  (flow.py)   │ (FastAPI)    │   (HTML5/CSS3/JS)        │ │
│  │              │ • 53 Endpoints│   • Candlestick Charts  │ │
│  │              │ • OpenAPI Docs│   • Real-time Search    │ │
│  │              │ • Health Checks│  • ML Model Lab        │ │
│  └──────────────┴──────────────┴──────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                 BUSINESS LOGIC LAYER (Python)                │
│  ┌──────────────────────┬──────────────────┬───────────────┐ │
│  │   Data Processing    │  AI Analysis     │  ML Engine    │ │
│  │   • Fundamental      │  • LLM prompts   │  • Features   │ │
│  │   • Technical        │  • Sentiment     │  • Models     │ │
│  │   • Price history    │  • Recommendations│ • Backtest   │ │
│  │   • News/screening   │  • Report gen    │  • Explain    │ │
│  └──────────────────────┴──────────────────┴───────────────┘ │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│              EXTERNAL SERVICES & DATA SOURCES                │
│  ┌──────────────────────────────┬──────────────────────────┐│
│  │  Market Data (yfinance)      │  AI Engine (Ollama)      ││
│  │  • Real-time quotes          │  • Llama 3.2 model       ││
│  │  • Historical prices         │  • Local inference       ││
│  │  • Company fundamentals      │  • Privacy-preserving    ││
│  │  • News & analyst data       │  • Context-aware AI      ││
│  └──────────────────────────────┴──────────────────────────┘│
└─────────────────────────────────────────────────────────────┘
```

### Container Architecture (Docker)

```text
┌──────────────────────────────────────────────────────────────────┐
│                        Docker Host                                │
│                                                                   │
│  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐ │
│  │   Nginx    │  │  FastAPI   │  │  Ollama    │  │   Timescale│ │
│  │  (oobir_   │  │  (oobir_   │  │  (oobir_   │  │  (oobir_   │ │
│  │   web)     │  │   app)     │  │  ollama)   │  │  postgres) │ │
│  │            │  │            │  │            │  │            │ │
│  │ Port: 2009 │  │ Port: 2010 │  │ 11436 opt. │  │ internal   │ │
│  │            │  │            │  │            │  │            │ │
│  │ Serves:    │  │ Provides:  │  │ Runs:      │  │ Stores:    │ │
│  │ • Web UI   │  │ • REST API │  │ • LLM      │  │ • Prices   │ │
│  │ • Static   │  │ • OpenAPI  │  │ • Inference│  │ • Indicators│
│  └────────────┘  └────────────┘  └────────────┘  └────────────┘ │
│                       ↓                         ↑                  │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │              SQLite Cache (cache.db in app container)        │ │
│  │  • API result caching  • Market-aware expiration             │ │
│  └─────────────────────────────────────────────────────────────┘ │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │             daily-sync (oobir_daily_sync) — weekdays 6 PM ET  │ │
│  └──────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────┘
```

### Caching Infrastructure

OOBIR includes a **sophisticated SQLite-based caching layer** (`db.py`) with **market-aware expiration logic** that intelligently balances performance with data freshness.

#### How It Works

The cache system respects US stock market hours (9:30 AM - 4:00 PM ET, Mon-Fri) to determine when data should be refreshed. Session times use the `America/New_York` clock, including daylight saving time, not the server's local timezone.

- **During Market Hours**: Cache expires if data was cached before today's 9:30 AM market open—ensuring fresh intraday data
- **After Market Close**: Cache remains valid through the night—avoiding unnecessary refetches during overnight analysis
- **Weekends**: Cache valid for 24 hours (no session open applies). Weekday exchange holidays are not on a separate calendar, so they follow the 9:30 AM ET open
- **Absolute TTL**: Market-aware data expires after 24 hours regardless of market state

**Example Timeline:**

```text
Monday 9:20 AM  → Cache price history
Monday 9:30 AM  → Market opens: cache expires (data is from before open)
Monday 11:00 AM → Fetch fresh data, cache it
Monday 2:00 PM  → Still cached (within market hours)
Monday 5:00 PM  → Market closed: cache still valid
Tuesday 9:20 AM → Cache still valid (< 24 hours old)
Tuesday 9:31 AM → Market opens: cache expires (old data from before open)
```

#### Cache Features

| Feature | Details |
| --------- | --------- |
| **Storage** | SQLite database (`cache.db`, auto-initialized) |
| **Endpoints** | All data endpoints leverage caching automatically |
| **Statistics** | Track hits, misses, and memory usage via API |
| **Control** | Per-symbol invalidation or full flush on demand |
| **Transparency** | No configuration needed—works automatically |

#### Cache Management API

```bash
# View cache statistics. This read does not require a key.
curl http://localhost:2010/api/cache/stats

# Clear cache for specific symbol. Writes require X-API-Key.
curl -X DELETE -H "X-API-Key: $API_KEY" http://localhost:2010/api/cache/AAPL

# Remove all expired entries
curl -X DELETE -H "X-API-Key: $API_KEY" http://localhost:2010/api/cache/expired

# Flush entire cache
curl -X POST -H "X-API-Key: $API_KEY" http://localhost:2010/api/cache-flush
```

**Sample Statistics Response:**

```json
{
  "total_entries": 45,
  "endpoints": {
    "price-history": 15,
    "fundamentals": 12,
    "news": 10,
    "ai-recommendation": 8
  },
  "by_symbol": {
    "AAPL": 8,
    "MSFT": 7,
    "TSLA": 5
  },
  "database_size_mb": 0.23,
  "oldest_entry_minutes": 12,
  "newest_entry_seconds": 3
}
```

#### Implementation Details

**Market-Aware Expiration Logic** (in `db.py`):

```python
def _should_expire_cache(cached_at_str: str) -> bool:
    # Always expire if older than 24 hours.
    if (now - cached_at).total_seconds() > 86400:
        return True

    # Weekends have no session. On a weekday, once 9:30 AM America/New_York
    # has passed, entries cached before that open are stale. Entries cached
    # after the open stay valid through the close and overnight.
    if is_weekday and now_et >= today_open_et and cached_at < today_open_et:
        return True
    return False
```

**FastAPI Integration** (in `flow_api.py`):

- All data endpoints automatically cache results using `with_cache()` wrapper
- AI analysis endpoints use `with_ai_cache()` with `market_aware=True` flag
- Cache hits return immediately; misses trigger fresh API calls

**Testing**: Comprehensive test suite in `tests/test_cache_layer.py` covers:

- CRUD operations (set, get, clear)
- Market-aware expiration with datetime mocking
- Complex data serialization (nested dicts, lists, empty data)
- Cache statistics and metrics

Run cache tests: `pytest tests/test_cache_layer.py -v`

### Technology Principles

1. **Single Codebase, Multiple Interfaces**: Business logic (`flow.py`) implemented once, exposed via CLI, REST API, and Web UI
2. **REST API First**: All functionality accessible via standardized HTTP endpoints
3. **AI Integration**: Ollama LLM seamlessly integrated for intelligent analysis
4. **Cloud-Native Design**: Stateless services support horizontal scaling
5. **Separation of Concerns**: Distinct layers for presentation, logic, and data
6. **Python-Powered**: Modern Python 3.13+ with type hints and async support

## Features

### 🎨 Interactive Web Dashboard

- **Real-Time Stock Search**: Search any ticker symbol with instant data loading
- **Enhanced Stock Header**:
  - Company name with sector/industry display
  - Horizontal price trend summary (1D/1W/1M % change, 52W range, volume vs avg)
  - Clickable OOBIR logo for quick return to landing page
- **Company Summary Box**: Full business description with key details (website, employees, CEO, location)
- **Candlestick Chart with Technical Indicators**: Professional price history visualization with:
  - SMA 20 (blue line) - 20-period moving average
  - SMA 50 (orange line) - 50-period moving average
  - Bollinger Bands (purple shaded area) - 20-period with 2 standard deviations
  - Hover tooltips showing OHLC data
- **Smart Card Display**: Automatically hides empty data cards when no information available
- **Comprehensive Financial Data**:
  - Fundamentals (P/E ratio, market cap, earnings, etc.)
  - Price history (120+ days of OHLCV data)
  - Balance sheet metrics
  - Income statement data
  - Analyst targets and consensus
  - Earnings calendar
- **On-Demand AI Analysis Buttons**: Click to run AI analysis (appears only when needed to avoid slow auto-loading):
  - AI Recommendation (buy/sell/hold with reasoning)
  - Technical Analysis (pattern recognition and indicator interpretation)
  - News & Sentiment Analysis (AI-powered sentiment from recent news)
- **Responsive Design**: Optimized for desktop and tablet viewing

### 📋 Market Briefing Dashboard

- **One-Screen Daily Overview**: The whole day's market picture on a single viewport — no scrolling
- **Nine Live Cards**:
  - Index snapshot (SPY / QQQ / DIA / IWM) with fund names
  - Futures & pre-market (ES, NQ, RTY, CL, GC, DXY)
  - Sentiment gauge with Fear & Greed, VIX, put/call and breadth
  - Top movers ranked by absolute move, with a `GAP` badge past 5%
  - ML direction signals with confidence bars
  - Earnings this week with BMO/AMC timing and EPS estimates
  - Key macro events with high/medium impact ratings
  - Sector rotation heatmap (10 SPDR sectors × 3M/6M/YTD/1Y)
- **Company Names Everywhere**: Bulk-loaded from `/api/fundamentals-db` with per-symbol fallback
- **Floating Tooltips**: Full company name plus sector and industry on every ticker
- **Per-Section Loading States**: Each card shows its own animated loading indicator
- **Auto-Refresh**: Rebuilds itself every 60 minutes

### 🤖 Advanced AI & LLM Capabilities

- **LLM-Powered Intelligence**: Integrated Ollama LLM (huihui_ai/llama3.2-abliterate:3b) for sophisticated AI analysis
- **9 Specialized AI Analysis Functions**: Fundamental, technical, balance sheet, income statement, and full report generation
- **AI Technical Analysis**: LLM-powered analysis of technical indicators (precomputed SMA, RSI, MACD, Bollinger Bands, volume)
- **AI News Sentiment Analysis**: LLM-powered sentiment analysis of recent news articles for market context
- **Intelligent Recommendations**: AI-generated buy/sell/hold recommendations available in detailed, sentence, or single-word formats
- **Context-Aware Reasoning**: LLM synthesizes multiple data sources to provide nuanced, multi-perspective analysis

### 🧠 Machine Learning Prediction Lab

- **Scikit-Learn Directional Model**: Predicts UP / FLAT / DOWN forward return with no LLM in the request path
- **Integrated into Stock Results**: Full Model Lab is embedded directly in the stock results page (no page navigation needed) — scroll to "AI Predictions" section chip
- **Interactive Model Lab**: Tune model family, horizon, flat band, feature groups, folds, and training cap live from the AI Predictions page
- **Four Estimator Families**: Histogram gradient boosting, random forest, extra trees, and logistic regression
- **Walk-Forward Backtesting**: Honest out-of-sample metrics (accuracy, balanced accuracy, per-class F1, majority baseline)
- **Explainability**: Permutation-importance feature drivers and training-set class balance per run
- **Fast & Cached**: Date-bounded TimescaleDB history fetch plus in-process caching of identical configurations
- **CLI Tooling**: `python -m ml train|predict|backtest|registry` for reproducible offline experiments

### 📊 Data Intelligence Layer

- **Multi-Source Financial Data**: Real-time and historical data across fundamentals, technicals, options, and analyst consensus
- **Earnings Intelligence**: Calendar events, quarterly financials, and historical trends
- **Market Sentiment**: Real-time news aggregation with AI-powered sentiment analysis
- **Stock Screening**: Algorithmic screening for undervalued large-cap stocks

### 🐳 Cloud & Container Deployment

- **Docker-First Architecture**: Containerized application with Docker Compose orchestration
- **Cloud-Native Ready**: Deploy to AWS, Azure, GCP, or on-premises with identical reproducibility
- **Service Mesh Integration**: Multi-container setup (app + web + Ollama) with automatic health checks
- **Environment Parity**: Guaranteed consistency across development, staging, and production
- **Scalability**: Stateless design supports horizontal scaling, load balancing, and orchestration (Kubernetes-compatible)

### Code Quality & Linting

Contributor PRs must pass the offline gates in `.github/workflows/ci.yml` and
`.github/workflows/security.yml`. Run the same checks locally before pushing:

```bash
# Python lint and formatting (configured in .ruff.toml)
ruff check .
ruff format --check .

# Type check (configured in mypy.ini). Local only; not a workflow job.
# Scope is routers/, ml/, scripts/, app_version.py, request_metrics.py,
# db.py, flow_api.py, flow.py, and the other helpers.
# Third-party imports without stubs use ignore_missing_imports.
# Requires dev-requirements.txt.
python -m mypy

# JavaScript (configured in eslint.config.cjs)
npm ci --no-audit --no-fund
npm run lint:js

# Shell scripts
shellcheck -x scripts/*.sh tests/scripts/*.sh

# YAML and GitHub Actions workflows
yamllint .github docker-compose.yml

# Markdown (configured in .markdownlint-cli2.jsonc)
npx markdownlint-cli2 "README.md" "docs/**/*.md"

# SQL migrations
sqlfluff lint db/init

# Python security scan
bandit -q -r . -x ./.git,./tests,./node_modules

# Offline test suite with the CI coverage floor
pytest --ignore=tests/ui --cov=. --cov-fail-under=81
```

`python -m mypy` reads `mypy.ini`. That file checks `routers/`, `ml/`,
`scripts/`, and `app_version.py`, plus `request_metrics.py`, `fastapi_app.py`,
`api_errors.py`, `lazy_import.py`, `rate_limit.py`, `runtime_env.py`,
`job_lock.py`, `sp500_universe.py`, `market_data_fallback.py`,
`llm_backends.py`, `db_timescale.py`, `db.py`, `flow_api.py`, and `flow.py`.
It includes bodies of functions that have no annotations, and sets
`ignore_missing_imports` for
third-party libraries. It is a local command: no workflow runs mypy as its own
step. `tests/test_mypy_routers.py` runs the configured scope when mypy is
installed and skips when it is not, and it checks that the scope listed here
names every entry in `mypy.ini` without stale extras. It also fails offline if
any path listed in `mypy.ini` is missing from the tree.

CI also runs Hadolint on the `Dockerfile`, Actionlint on the workflows, and
CodeQL/Gitleaks security scans. Selenium tests under `tests/ui/` need a
browser, so the default pytest command excludes that directory. The manual,
`workflow_dispatch`-only `ui-selenium.yml` workflow runs two smoke tests in
`tests/ui/test_ui.py`; it is not part of the CI gate. The shared mobile nav
browser test is local only, while the offline Node mobile nav test in
`tests/test_nav_mobile.py` runs in the default suite. See [Testing](#testing).

`tests/test_web_a11y_dom.py` checks every `web/*.html` page offline. It
parses the static document with the standard-library `html.parser` and does
not open a browser. Text inside `script` and `style` is ignored. Each page
must have:

- a non-empty `lang` attribute on `<html>`
- exactly one `h1`
- one "Skip to main content" link, placed before every other focusable
  control, whose target is a `<main>` element or `role="main"` and has
  `tabindex="-1"` so keyboard focus can move there
- an associated `<label>` or non-empty `aria-label` on every `input`,
  `select`, and `textarea` (`type="hidden"` is exempt; button-like inputs
  are checked as buttons)
- an `alt` attribute on every `img` (empty `alt` is allowed for decorative
  images)
- a `scope` of `col`, `row`, `colgroup`, or `rowgroup` on every `th`
- an accessible name on every `button` and on `input` types `button`,
  `submit`, `reset`, and `image` (visible text, `aria-label`,
  `aria-labelledby`, `alt`, `value`, or `title`)

```bash
pytest tests/test_web_a11y_dom.py -v
```

`tests/test_web_static_assets.py` also parses every `web/*.html` page offline.
Every local `src` and `href` must point to an existing file under `web/` or a
registered GET route; external URLs, protocol-relative URLs, non-HTTP schemes,
and in-page fragments are ignored.

```bash
pytest tests/test_web_static_assets.py -v
```

`tests/test_web_nav_links.py` reads the `NAV_LINKS` array and `ALIASES` object
from `web/nav.js` offline and fails when a target is missing, duplicated,
external, or not a top-level `web/*.html` page, when an alias does not name a
real page and a `NAV_LINKS` target, or when a top-level `web/*.html` page is
unreachable from both.

```bash
pytest tests/test_web_nav_links.py -v
```

`tests/test_api_docs_routes.py` parses every route bullet in the README's API
Endpoints section and requires each method and path to match
`tests/snapshots/flow_api_routes.json`, ignoring query strings and fragments.
Renamed, stale, or duplicated route bullets fail offline.

```bash
pytest tests/test_api_docs_routes.py -v
```

`tests/test_markdown_local_links.py` parses every relative inline link, image,
and reference definition in all tracked Markdown files offline. Each target
must resolve to an existing file in the repository; external URLs,
protocol-relative URLs, in-page anchors, and code blocks are ignored.

```bash
pytest tests/test_markdown_local_links.py -v
```

`tests/test_market_briefing_docs_routes.py` parses the "Endpoints Used by the
Market Briefing" table in `README.md` offline and requires every documented
method and path to match a GET route in `tests/snapshots/flow_api_routes.json`,
ignoring query strings and fragments. Non-GET, stale, duplicate, and malformed
rows fail offline. It also extracts every `/api/...` endpoint path from
`docs/MARKET_BRIEFING.md` and requires each one to be a GET route in the same
snapshot, skipping the `/api/...` placeholder and external URLs.

```bash
pytest tests/test_market_briefing_docs_routes.py -v
```

`tests/test_ml_predictions_docs_routes.py` parses the `Method`/`Path` table in
the API reference section of `docs/ML_PREDICTIONS.md` offline and requires every
documented route to be a GET route in `tests/snapshots/flow_api_routes.json`,
ignoring query strings and fragments. Stale, wrong-method, duplicate, and
malformed rows fail offline.

```bash
pytest tests/test_ml_predictions_docs_routes.py -v
```

`tests/test_readme_test_paths.py` extracts every `tests/...py` path named in
`README.md` offline and fails when one does not resolve to an existing file in
the repository. Paths in commands, code spans, labels, and pytest node ids are
covered.

```bash
pytest tests/test_readme_test_paths.py -v
```

`tests/test_web_app_deferred_loaders.py` executes the shared `web/app.js`
deferred section loader and new-load-session helpers in Node. It covers loader
registration, one-shot asynchronous triggering, rejection reporting,
`IntersectionObserver` targeting and cleanup, the no-observer fallback, reset
behavior, and aborting the previous load session.

```bash
pytest tests/test_web_app_deferred_loaders.py -v
```

`tests/test_web_app_section_nav.py` executes the `web/app.js` results section
navigation in Node. It covers section-chip clicks that trigger deferred
loaders, the scroll offset, active-chip state, missing and empty targets, and
`IntersectionObserver` updates for the most visible intersecting section.

```bash
pytest tests/test_web_app_section_nav.py -v
```

`tests/test_web_app_visited_context.py` executes the `web/app.js` visited and
recent ticker helpers and `buildPortfolioContext` in Node. It covers local and
session storage read and write fallbacks, normalization, deduplication, the
visited and recent display limits, and the active-ticker exclusion.

```bash
pytest tests/test_web_app_visited_context.py -v
```

`tests/test_web_app_error_pdf.py` executes the `web/app.js` error banner and
PDF export helpers in Node. It covers the `showError` and `hideError` banner
state, the missing-library and missing-container notices, single- and
multi-page PDF rendering, empty AI-card removal, filename sanitization,
wrapper cleanup, and the failure alert.

```bash
pytest tests/test_web_app_error_pdf.py -v
```

`tests/test_web_app_news_loaders.py` executes the `web/app.js` news-sentiment
loaders (`initializeNewsSentiment`, `loadNewsSentiment`, and
`loadNewsSentimentBackground`) in Node. It covers the initial button wiring,
ticker encoding, loading state, escaped success render, HTTP and network
failures, the retry button, background sentiment application and chart
refresh, silent HTTP failure and abort paths, missing button or chart guards,
and malformed JSON.

```bash
pytest tests/test_web_app_news_loaders.py -v
```

`tests/test_web_app_transitions.py` executes the `web/app.js` page transition
and ticker-click helpers (`showLandingPage`, `showResultsPage`, and
`handleTickerClick`) in Node. It covers the landing and results class changes,
ticker input clearing and focus, the stock loader calls, error banner clearing,
and the empty-ticker guard.

```bash
pytest tests/test_web_app_transitions.py -v
```

`tests/test_web_app_compare_controls.py` executes the `web/app.js` compare-set
controls and ticker mutation helpers (`saveCompareTickers`,
`addTickerToCompare`, `removeTickerFromCompare`, `clearCompareTickers`,
`renderCompareSetsMarkup`, `wireCompareSetActions`,
`normalizeCompareTicker`, and `normalizeCompareSetName`) in Node. It covers
normalization, the three-ticker cap, active-ticker exclusion, duplicate
move-to-front behavior, escaped saved-set markup, blank-name guards, and
load/delete click handling.

```bash
pytest tests/test_web_app_compare_controls.py -v
```

`tests/test_web_app_compare_loaders.py` executes the `web/app.js` compare
data, price-series, and sparkline loaders (`fetchCompareRecord`,
`fetchPriceHistorySeries`, `populateSparklineNode`, and
`populateSparklineNodes`) in Node. It covers cache hits, URL encoding,
HTTP-error, network-error, and malformed-JSON fallbacks, loading states, and
disconnected nodes.

```bash
pytest tests/test_web_app_compare_loaders.py -v
```

`tests/test_web_app_state_storage.py` executes the `web/app.js`
revisit-marker and compare-state storage helpers (`isRevisitMarkersEnabled`,
`getLastViewSnapshots`, `getCompareTickers`, and `saveCompareSets`) in Node. It
covers defaults, local/session fallbacks, malformed stored JSON, the
twelve-set cap, storage failures, and storage round trips.

```bash
pytest tests/test_web_app_state_storage.py -v
```

`tests/test_web_app_search_stock_loaders.py` executes the `web/app.js` search
and stock-load helpers (`handleSearch`, `loadAllStocks`, and `loadStockData`)
in Node. It covers search validation, landing-page ticker extraction and caps,
results-page rendering, deferred section loaders, snapshot fallbacks, HTTP
failures, and aborted loads.

```bash
pytest tests/test_web_app_search_stock_loaders.py -v
```

`tests/test_web_app_decision_summary_fallback.py` executes the standalone
`web/app.js` decision-summary fallback (`renderDecisionSummaryFallback`) in
Node. It covers the missing-container guard, the RSI, MACD, moving-average, and
P/E thresholds, bullish, bearish, and neutral action labels, the note cap, and
malformed indicator and fundamentals payloads.

```bash
pytest tests/test_web_app_decision_summary_fallback.py -v
```

`tests/test_web_app_trend_prediction.py` executes the `web/app.js` trend
prediction renderer (`renderTrendPrediction`) in Node. It covers the
missing-container and empty-input guards, bullish, bearish, neutral, and
no-signal states, the banner copy, colors, signal counts and key-signal list,
indicator threshold boundaries, and partial indicator payloads.

```bash
pytest tests/test_web_app_trend_prediction.py -v
```

### 🚀 REST API & Platform Features

- **53 Comprehensive Endpoints**: data, AI analysis, trading strategy, ML prediction, batch export, screener, cache management, and health checks
- **REST API with AutoDocs**: Full OpenAPI 3.0/Swagger documentation auto-generated by FastAPI
- **Triple Interface Architecture**: Identical functionality via CLI, REST API, and Web UI without code duplication
- **Health Monitoring**: Real-time health checks for the app, Ollama, SQLite cache, and configured PostgreSQL/TimescaleDB with graceful fallbacks
- **Production Error Handling**: Comprehensive error responses with actionable messages and proper HTTP status codes
- **Enterprise Scalability**: Stateless design supports horizontal scaling via Docker and Kubernetes orchestration

## Installation

### From Source

```bash
git clone https://github.com/Greg-2600/oobir.git
cd oobir
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Dependencies

**Core Libraries:**

- FastAPI: REST API framework
- yfinance: Stock data fetching
- ollama: LLM integration
- requests: HTTP requests
- scikit-learn: ML price-direction models and walk-forward backtesting
- pandas / numpy: Data processing and numerical computing

**Frontend:**

- HTML5, CSS3, vanilla JavaScript (no external dependencies)

**Development:**

- pytest: Testing framework
- unittest.mock: Test mocking

See `requirements.txt` and `dev-requirements.txt` for full list.

## Web UI Usage

### Accessing the Web Dashboard

**With Docker (Recommended):**

```bash
docker compose up -d
# Open browser to http://localhost:2009
```

**Locally:**

```bash
# Terminal 1: Start API server (direct runs default to 127.0.0.1:8000)
python flow_api.py
# Runs on http://localhost:8000

# Terminal 2: Serve web UI
cd web && python -m http.server 2009
# Open http://localhost:2009/?api_base=http://localhost:8000 in browser
# The static server does not proxy /api/, so pass the API base explicitly.
```

**Remote Deployment:**

```bash
# After SSH to remote server
# Web UI: http://192.168.1.248:2009
# API Docs: http://192.168.1.248:2010/docs
```

### Using the Web Dashboard

1. **Search for a Stock**
   - Enter ticker symbol (e.g., AAPL, MSFT, TSLA)
   - Click search or press Enter
   - System auto-loads all financial data

2. **View Price History with Technical Indicators**
   - Featured candlestick chart displays at top
   - Green candles = price up, Red candles = price down
   - Blue line = SMA 20 (short-term trend)
   - Orange line = SMA 50 (long-term trend)
   - Purple shaded area = Bollinger Bands (volatility indicator)
   - Hover over candles to see exact OHLC values

3. **Review Financial Data**
   - Fundamentals: P/E ratio, market cap, earnings, ROE, etc.
   - Analyst Targets: Price targets and analyst recommendations
   - Balance Sheet: Assets, liabilities, equity
   - Income Statement: Revenue, earnings, margins
   - Calendar: Upcoming earnings dates and events

4. **Run AI Analysis (On-Demand)**
   - **AI Recommendation**: Click button to get buy/sell/hold recommendation with full reasoning
   - **Technical Analysis**: AI interpretation of technical indicators and price patterns
   - **News & Sentiment**: AI analysis of recent news and market sentiment
   - Results appear below each button after processing

5. **Open the Market Briefing for the day's overview**
   - Browse straight to `http://localhost:2009/dashboard.html`
   - One screen shows indices, futures, sentiment, top movers, ML signals, earnings, macro events and sector rotation
   - Each card fills in as its data arrives, then refreshes on its own every 60 minutes

### Web UI Files

```text
web/
├── index.html             # Main stock analysis page
├── stocks.html            # AI Picks
├── screener.html          # Fundamental screener
├── markets.html           # International market indexes
├── search.html            # Search landing page
├── dashboard.html         # Market Briefing — single-page daily market overview
├── crypto.html            # Crypto dashboard
├── metals.html            # Metals dashboard
├── commodities.html       # Commodities dashboard
├── predictions.html       # AI Predictions / ML Model Lab
├── predictions.js         # Model Lab frontend logic
├── backtest.html          # Strategy backtester with Monte Carlo
├── optimizer.html         # Portfolio optimizer with efficient frontier
├── correlation-matrix.html # N×N rolling correlation heatmap with dendrogram
├── volatility.html        # IV/IV Rank/IV Percentile dashboard + vol cone
├── news-timeline.html     # News sentiment timeline with price overlay
├── calendar.html          # Upcoming earnings and dividend dates
├── watchlist.html         # Personal watchlist tracker with JSON backup
├── portfolio.html         # Holdings tracker with P&L and JSON backup
├── dividends.html         # Dividend income tracker with yield-on-cost and JSON backup
├── holdings-transfer.js   # Shared export/import for portfolio, watchlist, and dividends
├── options.html           # Options chain analyzer
├── app.js                 # Frontend logic and data visualization
├── styles.css             # Responsive styling
├── tooltip.css            # Tooltip styling
└── config.js              # API base URL configuration
```

### Customizing the Web UI

**Change API Base URL:**
`web/config.js` resolves the API base for every page. By default it uses the
page origin, which works because Nginx proxies `/api/`. To override it without
editing files, open the page with an `api_base` query parameter:

```text
http://192.168.1.248:2009/?api_base=http://192.168.1.248:8180
```

The same value can be supplied through
`<meta name="oobir-api-base" content="http://...">` or by setting
`window.OOBIR_API_BASE` before `config.js` loads. Only absolute `http://` or
`https://` values are accepted, and the UI origin must be allowed by
`OOBIR_CORS_ORIGINS` for cross-origin calls.

Every page loads `web/nav.js`, which builds the shared navigation and a
footer. The footer requests `GET /api/version` on the page origin so Nginx
proxies it and adds the API key. It shows the product version and the
`OOBIR_GIT_SHA` commit, or `unknown` when that variable is not set. The
footer does not follow `api_base`, so the request stays on the web proxy.

**Styling:**
Edit `web/styles.css` to customize colors, fonts, layout, etc.

**Chart Colors:**
In `web/app.js`, modify the color constants in `renderPriceHistory()`:

- Green candles: `#22c55e`
- Red candles: `#ef4444`
- SMA 20: `#3b82f6`
- SMA 50: `#f59e0b`
- Bollinger Bands: `#a78bfa`

## CLI Usage

### Basic Data Retrieval

```bash
# Get fundamentals
python flow.py AAPL get_fundamentals

# Get price history
python flow.py MSFT get_price_history

# Get analyst targets
python flow.py TSLA get_analyst_price_targets

# List available functions
python flow.py --list
```

### AI Analysis (Opt-In)

AI analysis is disabled by default. Set `OOBIR_AI_ENABLED=true` (or `1`) to
enable it. Without that flag, AI routes return HTTP 503 and no model is called;
the rest of the API starts normally even when Ollama is not running.

**Local Ollama backend (default when AI is enabled):**

```bash
export OOBIR_AI_ENABLED=true
export OLLAMA_HOST=http://192.168.1.248:11436
python flow.py AAPL get_ai_fundamental_analysis
```

**Hosted OpenAI-compatible backend:**

```bash
export OOBIR_AI_ENABLED=true
export OOBIR_LLM_BACKEND=openai_compatible
export OOBIR_LLM_BASE_URL=https://your-provider.example/v1
export OOBIR_LLM_MODEL=your-model-name
export OOBIR_LLM_API_KEY=replace-with-your-provider-api-key
python flow.py AAPL get_ai_fundamental_analysis
```

`OPENAI_API_KEY` is accepted as a fallback for `OOBIR_LLM_API_KEY`. Never commit
or log keys. Gemini has no dedicated backend; point `openai_compatible` at a
Gemini OpenAI-compatible gateway if needed.

**Using --host flag:**

```bash
python flow.py --host http://192.168.1.248:11436 AAPL get_ai_fundamental_analysis
```

**Inside Docker container:**

```bash
docker compose exec app python flow.py --host http://oobir_ollama:11434 AAPL get_ai_fundamental_analysis
```

## REST API

All `/api/*` routes are API version 1. See the
[API versioning and deprecation policy](docs/API_VERSIONING.md) for compatibility
rules and the deprecation process before building a client against these routes.

### Starting the API Server

**Locally:**

```bash
python flow_api.py
# API: http://localhost:8000 (direct-run default)
# Docs: http://localhost:8000/docs
```

**With Docker:**

```bash
docker compose up -d
# API: http://localhost:2010
# Docs: http://localhost:2010/docs
```

### Authentication

All `/api/*` routes except `/api/health*` and the read-only cache reads
`GET /api/cache/stats` and `GET /api/cache-info`, plus `/metrics`, require an
`X-API-Key` request header. Cache writes (`POST /api/cache-flush`,
`DELETE /api/cache/{symbol}`, and `DELETE /api/cache/expired`) require the
key. The published API port does not apply the web proxy's method filter, so
those writes are reachable there. Accepted keys come from the
comma-separated `OOBIR_API_KEYS` variable; in development mode an unset or empty
value falls back to `dev-api-key-change-in-production`, while production mode
refuses to start without a key. Set `OOBIR_AUTH_ENABLED=false` only for a local
run that does not need authentication. See
[OPERATIONS.md](docs/OPERATIONS.md#environment-variables) for the full list.

### API Endpoints

**Health:**

- `GET /api/health` - Application health check with `status`, `service`, `ai_enabled`, `ai_backend` (`none` when off), and `ollama_status`. AI being off or Ollama being unreachable does not fail this endpoint.
- `GET /health` - Lightweight unversioned health check returning `status`, `service`, `ollama_configured`, and the same AI status fields. It is exempt from `X-API-Key` like the other health routes.
- `GET /health/ollama` - Ollama service health check
- `GET /health/deps` - Dependency health for the selected AI backend, yfinance, the SQLite cache, and PostgreSQL/TimescaleDB. When AI is off, Ollama is reported as `disabled` and is not required. The cache check opens SQLite and runs a trivial query; the database check runs only when PostgreSQL is configured, uses a short timeout, and reports `ok`, `degraded`, or `unconfigured` without exposing connection details. Degraded required dependencies return HTTP 503; an unconfigured database and disabled AI do not. A top-level `ml_model` field reports `ready` with its registry version, or `missing` when predictions still use the trend baseline; a missing artifact does not fail the check.

**Build identity:**

- `GET /api/version` - Running build. Returns `version` (the product version, the same value as the FastAPI `app.version` and the newest released heading in `CHANGELOG.md`) and `commit` (the optional `OOBIR_GIT_SHA` environment variable). A blank value, a missing variable, or any value that is not one token of 1–64 letters, digits, dots, underscores, or hyphens is returned as `unknown`. The route requires `X-API-Key`, like other non-health `/api/*` routes. Every page footer requests it on the page origin, which the web proxy already forwards and authenticates. Deployment files do not set `OOBIR_GIT_SHA`.

**Observability:**

- `GET /metrics` - In-process request counts, error counts by status class, latency summaries, the FastAPI native-telemetry guard state, and per-dependency health in Prometheus text format. Dependency gauges, updated by `GET /health/deps`, are `oobir_dependency_up` (1 up, 0 down), `oobir_dependency_last_check_latency_seconds`, and `oobir_dependency_last_success_timestamp_seconds`. Uses route templates for bounded labels and requires `X-API-Key` like other non-health endpoints. See [OPERATIONS.md](docs/OPERATIONS.md) for scrape configuration, dashboard panels, and starter alerts.

**Data Endpoints (16):**

- `GET /api/fundamentals/{symbol}` - Company fundamentals
- `GET /api/price-history/{symbol}` - Historical price data; optional `start` and `end` query parameters (`YYYY-MM-DD`) filter the returned rows. Supplied bounds must be valid calendar dates with `start` on or before `end`; malformed, impossible, or reversed dates return HTTP 422 before any market-data call.
- `GET /api/analyst-targets/{symbol}` - Analyst consensus
- `GET /api/calendar/{symbol}` - Earnings/events calendar
- `GET /api/income-stmt/{symbol}` - Quarterly income statement
- `GET /api/balance-sheet/{symbol}` - Balance sheet data
- `GET /api/option-chain/{symbol}` - Options data
- `GET /api/news/{symbol}` - Recent news articles
- `GET /api/screen-undervalued` - Stock screener
- `GET /api/screener/money-flow` - Top stocks ranked by net dollar volume; query parameters `period` (`day`, `week`, `month`, `3month`, `6month`, `year`; default `day`), `direction` (`in` or `out`; default `in`), and `limit` (`1-100`, default `25`). Invalid values return HTTP 422 before any market-data call.
- `GET /api/batch/fundamentals?symbols=AAPL,MSFT` - Bulk fundamentals for browser callers (comma-separated query, up to 500 symbols)
- `POST /api/batch/fundamentals` - Bulk fundamentals for multiple tickers (body: JSON array, e.g. `["AAPL","MSFT"]`; up to 500 symbols per request)
- `GET /api/batch/price-history?symbols=AAPL,MSFT` - Bulk price history for browser callers (comma-separated query, up to 500 symbols)
- `POST /api/batch/price-history` - Bulk price history for multiple tickers (body: JSON array, e.g. `["AAPL","MSFT"]`; up to 500 symbols per request)
- `GET /api/batch/calendar?symbols=AAPL,MSFT` - Bulk earnings calendars (comma-separated query); returns a dict keyed by symbol, and a provider failure for one symbol is isolated to that entry
- `GET /api/batch/predict?symbols=AAPL,MSFT&horizon=5` - Bulk ML directional predictions (comma-separated query, up to 500 symbols; optional `horizon` accepts `1..60` and returns HTTP 422 outside that range or when non-numeric); returns a dict keyed by symbol, with per-symbol `error` and `detail` fields when one prediction fails

**Ownership & Analyst Data Endpoints (4):**

- `GET /api/recommendations/{symbol}` - Analyst recommendations summary (strong buy/buy/hold/sell/strong sell by period)
- `GET /api/institutional-holders/{symbol}` - Top institutional shareholders with % held, shares, and value
- `GET /api/insider-transactions/{symbol}` - Recent insider buy/sell transactions
- `GET /api/analyst-upgrades/{symbol}` - Recent analyst upgrades, downgrades, and price target changes

**Related Stocks Endpoint:**

- `GET /api/related-stocks/{symbol}` — Similarity-ranked stocks for exploring from a ticker, based on price level, recent % move, volume profile and dividend profile. Query parameters: `limit` (number of matches, default `3`, accepted range `1-10`) and `exclude` (comma-separated tickers omitted from the result; entries are trimmed, matched case-insensitively, and the requested symbol is always excluded). Returns `symbol` plus `related`, a list of objects with `ticker`, `name`, `score`, `reason`, `price`, `change_pct`, `dividend_yield`, `has_dividend` and `link`. Market-data failures return 503; other failures return a generic 500 response. No LLM is called.

**AI Analysis Endpoints (9):**
> AI is opt-in. When `OOBIR_AI_ENABLED` is unset or false, these routes return HTTP 503 with an "AI analysis is disabled" detail and no model is called. When AI is enabled but the selected backend cannot be used, they return HTTP 503 with a safe configuration error instead of a 500 or a hang.
> Preferred fast path: the UI "AI Recommendation" uses fundamental analysis for quicker responses.

- `GET /api/ai/fundamental-analysis/{symbol}` - AI fundamental analysis (preferred for speed)
- `GET /api/ai/balance-sheet-analysis/{symbol}` - AI balance sheet analysis
- `GET /api/ai/income-stmt-analysis/{symbol}` - AI income statement analysis
- `GET /api/ai/technical-analysis/{symbol}` - AI technical analysis
- `GET /api/ai/action-recommendation/{symbol}` - Detailed recommendation (slower; synthesizes multiple analyses)
- `GET /api/ai/action-recommendation-sentence/{symbol}` - One-sentence recommendation
- `GET /api/ai/action-recommendation-word/{symbol}` - Single word recommendation
- `GET /api/ai/news-sentiment/{symbol}` - AI sentiment analysis of news
- `GET /api/ai/full-report/{symbol}` - Comprehensive AI report

**Trading Strategy Endpoint:**

- `GET /api/trading-strategy/{symbol}` - AI-driven trading strategy with entry/exit targets, stop loss, risk/reward ratio, and timeframe

**Decision Engine Endpoint:**

- `GET /api/decision-engine/{symbol}` — Deterministic, non-LLM decision payload built from price momentum, valuation, quality, income and risk signals. Returns `action`/`action_label`, `score`, `base_score`, `confidence`, `risk_gates`, `reason_codes`, `metrics`, `component_scores` and `portfolio_adjustments`. The optional `portfolio` query parameter is a comma-separated list of existing holdings; duplicate entries and the requested symbol itself are removed, and at most 12 tickers are used for the sector-overlap and correlation penalties. Market-data failures return 503; other failures return a generic 500 response.

**Machine Learning Prediction Endpoints** (scikit-learn, no LLM in the request path):

- `GET /api/predict/{symbol}?horizon=5` - ML directional forecast (direction + up/flat/down probabilities); optional `horizon` accepts `1..60` and returns HTTP 422 outside that range or when non-numeric; when no model artifact exists it falls back to a transparent trend baseline with `baseline` set to `true`
- `GET /api/predict/{symbol}/backtest?horizon=5` - Walk-forward backtest metrics for a single symbol; optional `horizon` accepts `1..60` and returns HTTP 422 outside that range or when non-numeric
- `GET /api/predict/{symbol}/features?top_n=5` - Top model feature contributions; optional `top_n` defaults to `5`, accepts `1..50`, and returns HTTP 422 outside that range before the model loads
- `GET /api/predict/{symbol}/explore` - Interactive model-lab experiment (see knobs below)
- `GET /api/ml/options` - Selectable models, feature groups, defaults, and bounds for the lab

**Holdings Endpoints:**

- `GET /api/holdings/{kind}` — Saved portfolio, watchlist, or dividend list. `kind` is `portfolio`, `watchlist`, or `dividends`. An unknown kind returns 404. A missing file returns `updated_at` null and `items` as an empty list. Requires `X-API-Key`.
- `PUT /api/holdings/{kind}` — Replace that list. The body is `{"items":[...]}` only, at most 500 items and 256 KiB. Portfolio and dividend items use `ticker`, `shares`, `costBasis`, and `addedAt`. Watchlist items also include `alerts` (at most 20). Symbols must already be uppercase tickers. Dates are UTC timestamps with milliseconds, such as `2026-12-11T21:00:00.000Z`. Invalid items return 422. The other two lists stay in place. The Compose web proxy forwards this `PUT` and adds `X-API-Key`. The Kubernetes proxy in this repository still returns 405, and the page then keeps the browser copy.

**Cache Management Endpoints:**

- `GET /api/cache/stats` — Aggregate cache statistics (total, valid, expired, by endpoint)
- `DELETE /api/cache/{symbol}` — Clear all cache entries for a symbol
- `DELETE /api/cache/expired` — Purge all expired cache entries

**Legacy Cache Endpoints:**

- `GET /api/cache-info` — Legacy cache statistics endpoint; returns the same payload as `GET /api/cache/stats`
- `POST /api/cache-flush` — Clear cache entries; optional `endpoint` (for example `price-history`) and `symbol` query parameters. Omitting both clears the entire cache. Returns `cleared` and `message`.

**Fundamentals Database Endpoints:**

- `GET /api/fundamentals-db` — Search/filter stored fundamentals (`sector`, `min_market_cap`, `max_pe`, `min_dividend_yield`, `min_roe`, `max_debt_to_equity`, `sort_by`, `sort_dir`); `limit` defaults to `100` and accepts `1-500`. Non-numeric or non-finite thresholds and out-of-range limits return HTTP 422.
- `GET /api/fundamentals-db/sectors` — Distinct sectors available in the database
- `GET /api/fundamentals-db/{symbol}` — Stored fundamentals for one symbol
- `GET /api/db/stats` — Data freshness and row counts for TimescaleDB: `price_history`, `fundamentals`, `technical_indicators`, plus the five `stalest_tickers`

**Export Endpoints:**

- `GET /api/export/fundamentals/{symbol}` — Download fundamentals as CSV (default) or JSON with `format=json`; an invalid `format` returns 400
- `GET /api/export/price-history/{symbol}` — Download price history as CSV (default) or JSON with `format=json`; an invalid `format` returns 400

**Single-page snapshot:**

- `GET /api/stock-snapshot/{symbol}` — One payload for the stock analysis page: returns `symbol` plus `fundamentals`, `price_history`, `news`, `analyst_targets`, `calendar`, `option_chain`, `related_stocks` and `decision_engine`. Query parameters: `related_limit` (number of related stocks, default `3`, accepted range `1-10`), `exclude` (comma-separated tickers omitted from related stocks) and `portfolio` (comma-separated holdings passed to the decision engine; after removing the requested symbol and duplicates, at most 12 tickers are used). Sections are fetched independently: when a provider other than market data fails, that section is `null` and its message is recorded under the matching key in `section_errors` while the response stays 200. Market-data failures return 503 (with `Retry-After` when available); an out-of-range `related_limit` returns 422.

Caching applies to both data endpoints and AI endpoints. AI routes first check that AI is enabled and the selected backend is usable; plain-string AI responses are cached safely.

### Endpoints Used by the Market Briefing

The dashboard (`web/dashboard.html`) is built entirely on the existing API — no bespoke endpoint is required:

| Endpoint | Used for |
| --- | --- |
| `GET /api/batch/price-history?symbols=SPY,QQQ,DIA,IWM,NVDA,...` | Index snapshot and top movers (one shared price-history request) |
| `GET /api/fundamentals-db?limit=500` | Company names in one bulk call |
| `GET /api/fundamentals/{symbol}` | Fallback name lookup for tickers outside the bulk list |
| `GET /api/batch/predict?symbols=NVDA,AAPL,...&horizon=5` | ML direction signals for all briefing tickers |
| `GET /api/batch/calendar?symbols=AAPL,MSFT,...` | Earnings this week |

> 📖 **Deep dive:** see [`docs/MARKET_BRIEFING.md`](docs/MARKET_BRIEFING.md) for the layout, company-name resolution, tooltip system, loading-state design and the test strategy behind the dashboard.

### Example API Calls

```bash
# Use one of the keys in OOBIR_API_KEYS. Outside Compose in development mode,
# an unset OOBIR_API_KEYS falls back to this key:
export API_KEY=dev-api-key-change-in-production

# Get fundamentals
curl -H "X-API-Key: $API_KEY" http://localhost:2010/api/fundamentals/AAPL
# Get AI fundamental analysis
curl -H "X-API-Key: $API_KEY" http://localhost:2010/api/ai/fundamental-analysis/AAPL

# Get news sentiment
curl -H "X-API-Key: $API_KEY" http://localhost:2010/api/ai/news-sentiment/CHTR

# Get ML directional prediction
curl -H "X-API-Key: $API_KEY" "http://localhost:2010/api/predict/AAPL?horizon=5"

# Read and replace the saved portfolio
curl -H "X-API-Key: $API_KEY" http://localhost:2010/api/holdings/portfolio
curl -X PUT -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"items":[{"ticker":"AAPL","shares":10,"costBasis":150,"addedAt":"2026-12-11T21:00:00.000Z"}]}' \
  http://localhost:2010/api/holdings/portfolio

# Interactive API documentation
open http://localhost:2010/docs
```

## Machine Learning Predictions

OOBIR ships a scikit-learn **price-direction model** plus an interactive **AI Predictions lab** (`web/predictions.html`) for experimenting with it. The model predicts the direction (UP / FLAT / DOWN) of the forward return over a configurable horizon using technical-indicator features. Crucially, **the ML endpoints run pure scikit-learn — no LLM/Ollama calls at request time**, keeping inference fast and deterministic.

> 📖 **Deep dive:** see [`docs/ML_PREDICTIONS.md`](docs/ML_PREDICTIONS.md) for the full architecture, feature list, model registry, backtesting methodology, API reference, and performance notes.

### How it works

| Stage | Module | What it does |
| ------- | -------- | -------------- |
| Features | `ml/features.py` | Builds 17 trailing technical features (returns, volatility, volume, SMA gaps, RSI, Bollinger %B, MACD). All windows end at row `t`, so there is **no look-ahead leakage**. |
| Labels | `ml/labels.py` | Labels each row by the sign of `Close[t+h] / Close[t] - 1`; returns inside a symmetric `margin` band become FLAT. |
| Models | `ml/model.py` | Selectable estimator families with versioned `.joblib` persistence and permutation-importance feature drivers. |
| Backtest | `ml/backtest.py` | Walk-forward (expanding-train) validation reporting accuracy, **balanced accuracy**, per-class precision/recall/F1, and a majority-class baseline. |
| Lab | `ml/explore.py` | Orchestrates a full experiment from UI knobs; clamps every parameter server-side. |

### Feature groups

The 17 features are organised into toggleable families so you can isolate signal:

| Group | Features | Count |
| ------- | ---------- | ------- |
| `returns` | `ret_1`, `ret_5`, `ret_10`, `log_ret_1` | 4 |
| `volatility` | `volatility_10`, `volatility_20`, `return_std_10` | 3 |
| `volume` | `volume_zscore_20` | 1 |
| `trend` | `SMA_20`, `SMA_50`, `close_sma20_gap`, `close_sma50_gap` | 4 |
| `rsi` | `RSI_14` | 1 |
| `bollinger` | `BB_percent_b` | 1 |
| `macd` | `MACD`, `MACD_Signal`, `MACD_hist` | 3 |

### Model families

| Key | Label | Notes |
| ----- | ------- | ------- |
| `hist_gbm` | Hist Gradient Boosting | Default workhorse; fast, handles missing values natively. |
| `random_forest` | Random Forest | Bagged trees; robust, slower to fit. |
| `extra_trees` | Extra Trees | Randomized splits; fast and high-variance. |
| `logistic` | Logistic Regression | Linear baseline with feature scaling. |

### Train the model (CLI)

```bash
# Build a dataset from the S&P universe + stored history, train, backtest, save
python -m ml train --universe sp500 --save

# Fetch missing tickers from yfinance instead of requiring stored history
python -m ml train --size 20 --live --save

# Or restrict to a smaller sample
python -m ml train --size 20

# Inspect a single ticker without an API call
python -m ml predict --ticker AAPL
python -m ml backtest --ticker AAPL

# List the model versions recorded in the persisted registry
python -m ml registry
python -m ml registry --json

# Retrain on weekdays (offline, from stored history) and refresh the registry
python scripts/ml_retrain_scheduler.py
python scripts/ml_retrain_scheduler.py --once  # single run for cron
```

Artifacts are written to `models/` (gitignored). `/api/predict/{symbol}` returns a transparent trend-baseline forecast with `baseline: true` when no artifact exists; `/api/predict/{symbol}/features` instead returns 503 until you run `python -m ml train` and restart the API. The interactive **explore** endpoint trains on demand and does not require a saved artifact. Every save also updates `models/registry.json` so each artifact can be traced back to the metadata it was trained with.

### Configurability

Key knobs can be set via environment variables (defaults in `ml/config.py`):

| Variable | Default | Purpose |
| ---------- | --------- | --------- |
| `OOOBIR_ML_HORIZON` | `5` | Forward-return horizon in trading days |
| `OOOBIR_ML_MARGIN` | `0.0` | Symmetric band around zero treated as "FLAT" |
| `OOOBIR_ML_WINDOW` | `250` | Trailing window used per feature vector |
| `OOOBIR_ML_MIN_HISTORY` | `120` | Minimum history rows for a usable prediction |
| `OOOBIR_ML_MODEL_DIR` | `models/` | Where model artifacts live |
| `OOOBIR_ML_BT_MIN_TRAIN` | `60` | Minimum walk-forward training rows |
| `OOOBIR_ML_BT_FOLDS` | `3` | Default walk-forward folds |
| `OOOBIR_ML_BT_MAX_TRAIN` | `200` | Cap on each fold's training window |
| `OOOBIR_ML_MAX_CONCURRENT` | `1` | Heavy train/backtest jobs allowed at once in-process |
| `OOOBIR_ML_ENABLE` | off | Master switch for surfacing ML output broadly |
| `ML_RETRAIN_HOUR` / `ML_RETRAIN_MINUTE` | `19:00` | Weekday retraining time used by `ml_retrain_scheduler.py` |
| `ML_RETRAIN_ON_STARTUP` | off | Retrain immediately when the scheduler starts |

### Interactive Model Lab

The **AI Predictions** page (`web/predictions.html`) exposes a *Model Lab* panel where you can tune the experiment live — no retraining script required. Every run calls `GET /api/predict/{symbol}/explore` with these knobs:

| Knob | Endpoint param | Range | Effect |
| ------ | ---------------- | ------- | -------- |
| Model family | `model_name` | `hist_gbm`, `random_forest`, `extra_trees`, `logistic` | Estimator used for both the live call and the backtest |
| Forecast horizon | `horizon` | 1–60 | Forward-return window for the label |
| Flat band | `margin` | 0–0.10 | Returns within ±band labelled FLAT (0 = pure up/down) |
| Feature groups | `feature_groups` | comma list (e.g. `returns,trend,rsi`) | Which indicator families feed the model |
| Backtest folds | `folds` | 2–10 | Walk-forward splits |
| Train window cap | `max_train` | 60–2000 | Caps each fold's training rows (speed vs. memory) |

The lab renders:

- **Direction forecast** with up/flat/down probability bars and a confidence badge
- **Projection chart** — candlesticks with a direction-tinted forecast band into the future
- **Label / class balance** for the exact training set of the run
- **Top feature drivers** (permutation importance) for the chosen model
- **Walk-forward backtest** metrics (accuracy, baseline, balanced accuracy, per-class F1)
- **ML vs. technical signals** — the model's call beside a heuristic RSI/MACD read

One-click presets (**Baseline**, **Trend**, **Long-horizon**) are included. Identical configurations are cached in-process, so re-running a preset is near-instant. All of it is pure scikit-learn — the server clamps every knob to a safe range.

### Performance notes

- ML price history is fetched with a **date-bounded** TimescaleDB query so chunk pruning keeps the planner fast (avoids multi-second planning on hypertables with thousands of chunks).
- Backtest folds cap the training window (`max_train`) to stay responsive on long series.
- Explore results are cached by `(symbol, model, horizon, margin, feature_groups, folds, max_train)`.
- Only one heavy train/backtest runs at a time by default (`OOOBIR_ML_MAX_CONCURRENT=1`). Concurrent requests fail fast with HTTP 429 instead of starting another memory-heavy fit. Set `OOBIR_HEAVY_JOB_LOCK` to also reject ML work while a daily sync is running.

> Predictions are advisory and not investment advice. Market regimes change — the ML signal is intended to complement (not replace) the LLM analysis and your own judgment. Short-horizon directional accuracy is typically close to the majority-class baseline; the backtest endpoint reports `balanced_accuracy` and `beats_baseline` so you can judge the model honestly rather than relying on headline accuracy.

## Docker Deployment

See the [Operations Guide](docs/OPERATIONS.md) for ports, environment variables, health checks, metrics dashboards and alerts, cache and data paths, and the `daily-sync` container.

### Deployment paths

AWS is the default production target. [DEPLOY.md](DEPLOY.md) covers the
Lightsail host, the GitHub OIDC deploy workflow, and the host layout, and
[docs/AWS_CUTOVER.md](docs/AWS_CUTOVER.md) is the ordered Azure-to-AWS runbook.
The host scripts live under `deploy/aws/`.

Azure production runs the Docker Compose stack in
[deploy/azure-compose/README.md](deploy/azure-compose/README.md) on the 2 GiB
`netweather` VM. That README records the memory budget and the first-time
cutover from k3s. Select it with `DEPLOY_TARGET=azure` or `target=azure` on the
deploy workflow.

`deploy/k8s/` is rollback material, not the current production path. The
manifests pin every pod to the amd64 `netweather` node, use `ClusterIP`
Services, omit Ollama, and expect the existing Traefik `letsencrypt` resolver
for `oobir.westcountytech.com`. [docs/AZURE_K3S.md](docs/AZURE_K3S.md)
describes them. DNS, image publishing, and `kubectl apply` remain separate
operator-approved steps; this repository does not apply them.

Images for both hosts are published to `ghcr.io/greg-2600/oobir` for
`linux/amd64` only. Publishing is handled by the
`.github/workflows/publish-image.yml` workflow and waits for operator approval of
that workflow; feature-branch pushes do not publish. Once approved, the workflow
can be started manually or by pushing a `v*` tag, and it tags the image with the
Git SHA and with the version tag when one is present.

The API's CORS origins can be overridden with `OOBIR_CORS_ORIGINS`, a
comma-separated list such as `https://ui.example.com,https://admin.example.com`
(whitespace is trimmed and empty entries ignored). When unset or empty, the
built-in local and LAN origins are used. Setting `*` allows any origin but
automatically disables credentialed CORS requests; use explicit origins for
authenticated browsers.

### Local Deployment

```bash
# Create .env and replace the placeholder credentials
cp .env.example .env

# Build and start (AI is off by default and Ollama is not started)
docker compose up -d --build

# Optional: enable AI with the local Ollama model server
docker compose --profile ollama up -d --build
# Set OOBIR_AI_ENABLED=true for the app (or configure a hosted backend).

# Check logs
docker compose logs -f app

# Stop services
docker compose down
```

Compose requires `POSTGRES_PASSWORD` and `OOBIR_API_KEYS` from the environment
and fails if either is unset. PostgreSQL is not published on host port 5432.
`OOBIR_ENV` defaults to `development`; use `production` (or `prod`) to enable
fail-closed credential checks. Compose no longer pins Yahoo Finance IPs through
`extra_hosts`; containers use DNS for those hostnames.

### Remote Deployment

Automated deployment script for remote servers:

```bash
./scripts/deploy_remote.sh <user@host> <remote_path>

# Example:
./scripts/deploy_remote.sh greg@192.168.1.248 ~/oobir
```

**Manual Steps:**

1. SSH to remote server
2. Clone repository
3. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` and `OOBIR_API_KEYS`
4. Run `docker compose up -d --build` (add `--profile ollama` to include Ollama)
5. Pull model: `docker compose --profile ollama exec oobir_ollama ollama pull huihui_ai/llama3.2-abliterate:3b`
6. Verify: `curl http://localhost:2010/health`

Notes:

- The deploy script forces rebuild (`up -d --build`) to ensure new code is included in the app image.
- If `docker compose` is unavailable, use `docker-compose` with the same flags.
- First-time model download can take time; the model is cached in the `ollama_data` volume.

**Undeploy Behavior:**

- The undeploy script preserves the Ollama model volume (`ollama_data`) so you don't re-download the model each time.
- SQLite cache file (`cache.db`) is preserved for future reference.
- To completely remove Ollama models, manually remove the `ollama_data` volume after undeploy.

### Undeploy

```bash
./scripts/undeploy_remote.sh
```

Removes containers, volumes, and cleans up resources while preserving the Ollama model.

## Available Functions

### Data Functions (9)

| Function | Description |
| ---------- | ------------- |
| `get_fundamentals(ticker)` | Quarterly fundamentals (P/E, market cap, EPS, etc.) |
| `get_price_history(ticker)` | 121 days of historical OHLCV data |
| `get_analyst_price_targets(ticker)` | Analyst consensus and price targets |
| `get_calendar(ticker)` | Earnings dates and corporate events |
| `get_quarterly_income_stmt(ticker)` | Quarterly income statement |
| `get_balance_sheet(ticker)` | Balance sheet data |
| `get_option_chain(ticker)` | Options chain data (calls/puts) |
| `get_news(ticker)` | Recent news articles with summaries |
| `get_screen_undervalued_large_caps()` | Stock screener for undervalued stocks |

### AI Analysis Functions (10)

Opt-in: set `OOBIR_AI_ENABLED=true`. The default local backend requires Ollama
with the `huihui_ai/llama3.2-abliterate:3b` model installed; select
`OOBIR_LLM_BACKEND=openai_compatible` to use a hosted OpenAI-compatible model
instead. With AI off, the API returns 503 for these routes and starts without
Ollama.

| Function | Description |
| ---------- | ------------- |
| `get_ai_fundamental_analysis(ticker)` | AI analysis of fundamental metrics |
| `get_ai_balance_sheet_analysis(ticker)` | AI insights on balance sheet health |
| `get_ai_quarterly_income_stm_analysis(ticker)` | AI analysis of income trends |
| `get_ai_technical_analysis(ticker)` | AI technical pattern recognition (uses precomputed SMA(20/50), RSI(14), MACD, Bollinger Bands, volume) |
| `get_ai_action_recommendation(ticker)` | Detailed buy/sell/hold recommendation |
| `get_ai_action_recommendation_sentence(ticker)` | One-sentence recommendation with reasoning |
| `get_ai_action_recommendation_single_word(ticker)` | Single word: BUY/SELL/HOLD |
| `get_ai_news_sentiment(ticker)` | AI sentiment analysis of top 3 recent news summaries |
| `get_ai_full_report(ticker)` | Comprehensive multi-section AI report |
| `get_trading_strategy(ticker)` | AI-driven trading strategy with entry/exit targets, stop loss, risk/reward ratio, and timeframe |

## Architecture & Design

### System Architecture

```text
┌───────────────────────────────────────────────────────────┐
│                 Presentation Layer                        │
├───────────────────────────────────────────────────────────┤
│   CLI Interface  │  REST API       │  Web UI              │
│   (flow.py)      │  (flow_api.py)  │  (HTML5/CSS3/JS)     │
│                  │  • 53 Endpoints │                      │
│                  │  • OpenAPI Docs │  • Real-time search  │
│                  │  • Health check │  • Charts & data     │
│                  │                 │  • ML model lab      │
├───────────────────────────────────────────────────────────┤
│          Business Logic Layer (flow.py - unified)         │
├───────────────────────────────────────────────────────────┤
│   Data Analysis           │   AI Analysis                  │
│   • Fundamentals          │   • LLM-powered insights       │
│   • Price history         │   • Technical pattern detect   │
│   • Balance sheets        │   • Sentiment analysis         │
│   • Income statements     │   • Recommendations            │
│   • Technical indicators  │   • Full report generation     │
├───────────────────────────────────────────────────────────┤
│   ML Prediction (ml/)                                      │
│   • Feature engineering   • Walk-forward backtesting       │
│   • Estimator families     • Explainability & model lab    │
├───────────────────────────────────────────────────────────┤
│      Intelligent Caching Layer (SQLite)                   │
├───────────────────────────────────────────────────────────┤
│   • API Response Cache (Market-aware expiration)          │
│   • Cache Statistics & Management APIs                    │
│   • 10x Performance improvement vs. uncached              │
├───────────────────────────────────────────────────────────┤
│        External Services & Data Sources                   │
├───────────────────────────────────────────────────────────┤
│   yfinance (Market Data)  │  Ollama LLM (Local AI)        │
│   • Stock fundamentals    │  • huihui_ai/llama3.2         │
│   • Historical prices     │  • Inference engine           │
│   • Options chains        │  • Context-aware analysis     │
│   • Analyst data          │  • Privacy-preserving         │
│   • News aggregation      │                               │
└───────────────────────────────────────────────────────────┘
```

### Frontend Architecture (Web UI)

```text
┌─────────────────────────────────────────┐
│          Web UI (HTML5/CSS3/JS)          │
├─────────────────────────────────────────┤
│  Search Component   │   Data Display     │
│  • Ticker input     │   • Price chart    │
│  • Search button    │   • Fundamentals   │
│  • Quick search     │   • AI analysis    │
├─────────────────────────────────────────┤
│         Frontend Logic (app.js)          │
├─────────────────────────────────────────┤
│  • Fetch data from REST API              │
│  • Render candlestick chart              │
│  • Calculate technical indicators        │
│  • Handle user interactions              │
│  • On-demand AI button loading           │
├─────────────────────────────────────────┤
│    REST API (FastAPI) - 53 Endpoints    │
└─────────────────────────────────────────┘
```

### Architectural Principles

1. **Single Codebase, Multiple Interfaces**: Business logic implemented once, exposed via CLI, REST API, and Web UI—eliminates duplication and ensures consistency
2. **Separation of Concerns**: Distinct layers for presentation, business logic, and external integrations
3. **Frontend-Backend Separation**: Web UI communicates exclusively via REST API, allowing independent scaling and deployment
4. **Dependency Injection & Mocking**: Designed for testability with cleanly mockable external services
5. **Stateless Design**: Supports horizontal scaling and cloud deployment patterns
6. **Error Propagation**: Meaningful error messages bubble up from business logic through API layers
7. **Health-First Design**: Service health monitored at multiple levels with graceful degradation
8. **Technical Indicator Computation**: Client-side rendering with server-side data ensures optimal performance

### Technology Stack

#### Core Infrastructure

- **Language**: Python 3.13+ (modern, type-hint compatible)
- **Web Framework**: FastAPI (async-ready, auto-documented REST APIs)
- **Financial Data**: yfinance (open-source, free stock market data)
- **LLM Integration**: Ollama with huihui_ai/llama3.2-abliterate:3b (local, privacy-preserving)
- **Containerization**: Docker & Docker Compose (reproducible deployments)

#### Testing & Quality

- **Test Framework**: pytest with API, integration, static-contract, offline Node script, and manual Selenium UI coverage
- **Mocking**: unittest.mock (external dependency isolation)
- **Code Quality**: Type hints, docstrings, PEP 8 compliance

#### Documentation

- **API Docs**: OpenAPI 3.0 specification (auto-generated by FastAPI)
- **Interactive Docs**: Swagger UI + ReDoc (built into FastAPI)
- **Code Documentation**: Comprehensive docstrings and README

## Testing Strategy

### Comprehensive Test Coverage

OOBIR employs a rigorous testing strategy across API, cache, and UI layers, with fast offline checks and a manual browser smoke workflow.

#### Test Architecture

- **Unit Tests**: Individual function testing with mocked external dependencies
- **Integration Tests**: End-to-end API endpoint testing with proper response validation
- **Web UI Integration**: Comprehensive testing of frontend-backend communication
- **Error Path Testing**: Verified error handling for invalid inputs and service failures
- **Dependency Mocking**: External services (Ollama, yfinance, SQLite cache) properly mocked to ensure test isolation and reliability
- **Database Cache Mocking**: All endpoints test both cache miss and cache write paths using `@patch('db.get_cached_data')` and `@patch('db.set_cached_data')`

#### Test Breakdown

| Category | Coverage |
| ---------- | ---------- |
| Data Endpoints | Data retrieval, formatting, and endpoint responses |
| AI Analysis Endpoints | AI analysis paths, prompts, and error handling |
| Technical Indicators | Indicator calculations and integration hooks |
| ML Prediction | Features, labels, models, backtest, explore orchestration, and prediction/options/explore endpoints |
| Web UI Integration | Frontend-backend contracts, payload shape, and behavior |
| Manual Selenium UI | End-to-end browser flows and key user journeys, run locally or by manual workflow dispatch |

#### Test Execution

```bash
# Run all tests with verbose output
pytest tests/ -v

# Run with coverage report
pytest tests/ --cov=. --cov-report=html

# Run specific test file
pytest tests/test_ai_analysis_endpoints.py -v

# Run tests in Docker
docker compose exec app pytest tests/ -v
```

#### Test Quality Metrics

- ✅ **53 API endpoints covered**: data, AI analysis, trading strategy, ML prediction, batch export, screener, and health checks
- ✅ **100% endpoint coverage**: All REST endpoints fully tested
- ✅ **Web UI integration validated**: Frontend-backend communication verified
- ✅ **Success and error paths verified**: Both happy paths and error cases tested
- ✅ **Proper mocking of external dependencies**: Ollama, yfinance, SQLite cache properly mocked
- ✅ **Database caching behavior verified**: Cache hits/misses tested in all endpoints
- ✅ **Cache behavior verified**: Tests validate `set_cached_data()` is called exactly once per successful request
- ✅ **Manual browser smoke tests**: The `workflow_dispatch`-only `ui-selenium.yml` workflow runs two targeted Selenium user flows on headless Chrome when an operator triggers it; it is not a CI gate
- ✅ **Code coverage**: 98.11% overall across 1,819 passing tests (1,829 collected, 10 skipped) — flow_api.py (100%), flow.py (100%), db_timescale.py (100%), scripts/daily_sync.py (100%), ml/config.py (100%), ml/explore.py (100%), ml/labels.py (100%), ml/backtest.py (100%)

#### Test Files

**tests/test_data_endpoints.py** (18 tests)

- Fundamentals retrieval and validation
- Price history data accuracy
- Analyst targets and consensus data
- Calendar events and earnings dates
- Balance sheet and income statement data
- Options chain data
- News retrieval functionality
- Stock screening logic
- **All tests mock database caching**: `@patch('db.get_cached_data', return_value=None)` and `@patch('db.set_cached_data')`
- **Cache write verification**: Each test asserts `mock_set_cache.assert_called_once()`

**tests/test_ai_analysis_endpoints.py** (57 tests)

- Fundamental analysis accuracy
- Balance sheet analysis
- Technical analysis
- Income statement analysis
- Action recommendations (detailed, sentence, single-word)
- Full report generation
- News Sentiment Analysis (multi-test coverage for this novel feature)
- Error handling and fallback behavior
- **All AI tests mock database caching**: Cache mocks simulate cache misses and verify AI response caching

**tests/test_ml.py** (116 tests)

- ml/config: default bounds, validation, clamp logic
- ml/train: dataset building, model training, backtest orchestration
- ml/dataset: feature matrix assembly, label computation, no-look-ahead guarantee
- ml/explore: ExploreParams validation, experiment orchestration
- ml/labels: 3-class labeling with margin band
- ml/features: technical feature computation (returns, volatility, SMA gaps, RSI, Bollinger %B, MACD)

**tests/test_db_timescale.py** (15 tests)

- TimescaleDB hypertable creation, price history upserts, technical indicator inserts
- Date-bounded fetches with chunk pruning
- Batch operations and stats queries

**tests/test_stock_snapshot.py** (13 tests)

- Stock snapshot endpoint with mocked TimescaleDB data
- Screener endpoint (money-flow, undervalued)
- Batch fundamentals endpoint
- Error handling for invalid tickers

**tests/test_batch_export.py** (6 tests)

- Batch fundamentals endpoint
- Batch price history endpoint
- Export fundamentals endpoint
- Export price history endpoint

**tests/test_security.py** (7 tests)

- API key authentication on protected endpoints
- Missing/invalid key rejection

**tests/test_cache_layer.py** (16 tests)

- SQLite cache set/get/clear operations
- Market-aware expiration logic with US market hours
- Complex data serialization

**tests/test_technical_indicators.py** (2 tests)

- SMA, RSI, MACD, Bollinger Bands calculations

**tests/test_web_ui_integration.py** (21 tests)

- Frontend-backend contract validation
- Error path testing for invalid inputs
- Cache behavior verification

**tests/test_ui_static_files.py** (32 tests)

- Static file existence and content validation
- ML Model Lab UI element contracts (predictions.html)

### Run All Tests

```bash
# From virtual environment
source venv/bin/activate
pytest tests/ -v

# Using Docker
docker compose exec app pytest tests/ -v
```

### Test Structure

- `tests/test_data_endpoints.py` - 18 tests for data endpoints
- `tests/test_ai_analysis_endpoints.py` - 57 tests for AI analysis endpoints
- `tests/test_cache_layer.py` - 16 tests for SQLite cache operations
- `tests/test_ml.py` - 116 tests for ML features, config, training, exploration, and labels
- `tests/test_db_timescale.py` - 15 tests for TimescaleDB functions
- `tests/test_stock_snapshot.py` - 13 tests for snapshot and screener endpoints
- `tests/test_batch_export.py` - 6 tests for batch export endpoints
- `tests/test_security.py` - 7 tests for API key authentication
- `tests/test_technical_indicators.py` - 2 tests for technical indicator calculations
- `tests/test_web_ui_integration.py` - 21 tests for frontend-backend contract validation
- `tests/test_ui_static_files.py` - 32 tests for static file contract validation (including ML Model Lab)

### Test Coverage

- ✅ **Comprehensive multi-layer test suite** (API, cache, ML, integration, offline Node web-script tests, and manual Selenium UI)
- ✅ All 53 API endpoints covered, including ownership/analyst data, ML prediction, batch export, screener, and model-lab routes
- ✅ Web UI integration validated
- ✅ Success and error paths verified
- ✅ Proper mocking of external dependencies (Ollama, yfinance, SQLite cache)
- ✅ Database caching behavior verified in all endpoint tests
- ✅ Cache mocks return `None` to simulate cache misses and test full data flow
- ✅ Tests verify `set_cached_data()` is called exactly once per successful request

### Manual Browser Smoke Workflow

- GitHub Actions workflow: `.github/workflows/ui-selenium.yml`
- Manual trigger only (`workflow_dispatch`); it does not run on push or pull requests and is not a CI gate
- Boots API + web services, then runs two targeted Selenium smoke flows:
  - since-last-view revisit badge flow
  - revisit marker toggle hide/show flow

## Contributing

OOBIR is actively developed and welcomes contributions. Our development process emphasizes quality and testing:

### Development Workflow

1. **Create Feature Branch**: `git checkout -b feature/your-feature`
2. **Implement with Tests**: Ensure new features include corresponding tests
3. **Verify Test Coverage**: Run full test suite: `pytest tests/ -v`
4. **Follow Code Standards**: PEP 8, type hints, docstrings
5. **Commit Clearly**: `git commit -m "Add feature description with context"`
6. **Push & Create PR**: `git push origin feature/your-feature` then create PR on GitHub
7. **CI/CD Review**: Verify all tests pass in PR checks

### Code Standards

- **Style Guide**: PEP 8 compliance
- **Type Hints**: All functions should include type annotations
- **Documentation**: Comprehensive docstrings following Google style
- **Testing**: Every feature must include tests; aim for >95% coverage
- **Error Handling**: Meaningful error messages and proper HTTP status codes

### Testing Requirements

```bash
# Before submitting PR, ensure:
pytest tests/ -v --tb=short     # All tests pass
pytest tests/ --cov=. --cov-report=term-missing  # Check coverage
```

### Pull Request Process

1. Update README.md with any new features or API changes
2. Include test results in PR description
3. Provide clear description of changes and motivation
4. Link any related issues
5. Maintain consistent formatting and code style

## Deployment

AWS is the default target, and Azure production runs the Compose stack under
`deploy/azure-compose/`. See [DEPLOY.md](DEPLOY.md) for the full AWS and Azure
paths before using the remote script below.

### Quick Deploy

```bash
./scripts/deploy_remote.sh <user@host> <path>
```

### Deployment Includes

- Docker container build
- Model download (huihui_ai/llama3.2-abliterate:3b)
- Health checks
- Service verification

### Production Considerations

- Use environment variables for configuration
- Set up monitoring and logging
- Configure backup strategy for model cache
- Use HTTPS for remote deployments
- Set resource limits in Docker Compose

## Testing

### Test Coverage

The project includes comprehensive test coverage across multiple layers:

- **Cache Layer Tests** (`tests/test_cache_layer.py`): 20+ tests for SQLite cache operations, market-aware expiration logic, statistics, and data serialization
- **API Endpoint Tests** (`tests/test_data_endpoints.py`): Tests for data API endpoints with mocked external services
- **AI Analysis Tests** (`tests/test_ai_analysis_endpoints.py`): Tests for AI analysis endpoints with Ollama LLM integration
- **Technical Indicator Tests** (`tests/test_technical_indicators.py`): Tests for technical indicator calculations
- **ML Tests** (`tests/test_ml.py`): Tests for the model factory, feature pipeline, walk-forward backtesting and scoring
- **Flow Helper Tests** (`tests/test_flow_helpers.py`): Tests for the `flow.py` data-fetch helpers, including the ownership and analyst endpoints
- **Dashboard UI Tests** (`tests/test_dashboard_ui.py`): Static contract tests for the Market Briefing page — section ids, loading states, company-name wiring, tooltip system, the API routes it calls, and discoverability (nav link on every page, landing-page promo, search quick link)
- **Static UI Contract Tests** (`tests/test_ui_static_files.py`): HTML/JS structure contracts for every page
- **Static Asset Reference Tests** (`tests/test_web_static_assets.py`): Offline check that every local `src` and `href` in `web/*.html` resolves to a file under `web/` or a registered GET route
- **Navigation Link Tests** (`tests/test_web_nav_links.py`): Offline check that every link in `web/nav.js` resolves to an existing top-level `web/*.html` page, that every top-level `web/*.html` page is reachable from `NAV_LINKS` or `ALIASES`, and that aliases point to real pages and nav links
- **API Route Documentation Tests** (`tests/test_api_docs_routes.py`): Offline check that every route bullet in the README API Endpoints section matches a method and path in the route snapshot
- **Markdown Link Tests** (`tests/test_markdown_local_links.py`): Offline check that every relative Markdown link, image, and reference definition in every tracked Markdown file resolves to an existing repository file
- **Market Briefing Route Documentation Tests** (`tests/test_market_briefing_docs_routes.py`): Offline check that every route in the README "Endpoints Used by the Market Briefing" table and every `/api/...` endpoint path in `docs/MARKET_BRIEFING.md` matches a GET route in the route snapshot
- **ML Predictions Route Documentation Tests** (`tests/test_ml_predictions_docs_routes.py`): Offline check that every `Method`/`Path` row in the `docs/ML_PREDICTIONS.md` API reference table matches a GET route in the route snapshot
- **README Test Path Tests** (`tests/test_readme_test_paths.py`): Offline check that every `tests/...py` path named in `README.md` resolves to an existing repository file
- **Web Deferred Loader Tests** (`tests/test_web_app_deferred_loaders.py`): Offline Node execution of the `web/app.js` deferred section loader and new-load-session helpers, covering registration, one-shot triggering, rejection reporting, observer targeting and cleanup, the no-observer fallback, reset, and previous-session aborts
- **Web Section Nav Tests** (`tests/test_web_app_section_nav.py`): Offline Node execution of the `web/app.js` results section navigation, covering chip clicks that trigger deferred loaders, the scroll offset, active-chip state, missing and empty targets, and intersection updates
- **Web Visited Ticker Tests** (`tests/test_web_app_visited_context.py`): Offline Node execution of the `web/app.js` visited and recent ticker helpers and `buildPortfolioContext`, covering local and session storage fallbacks, normalization, deduplication, display limits, and active-ticker exclusion
- **Web Error and PDF Export Tests** (`tests/test_web_app_error_pdf.py`): Offline Node execution of the `web/app.js` error banner and PDF export helpers, covering `showError` and `hideError` state, missing-library and missing-container notices, single- and multi-page rendering, empty AI-card removal, filename sanitization, cleanup, and the failure alert
- **Web News Loader Tests** (`tests/test_web_app_news_loaders.py`): Offline Node execution of the `web/app.js` news-sentiment loaders, covering button wiring, ticker encoding, loading state, escaped success output, retry handling, background sentiment application and chart refresh, silent failure paths, missing-element guards, and malformed JSON
- **Web Page Transition Tests** (`tests/test_web_app_transitions.py`): Offline Node execution of the `web/app.js` landing and results page transitions and `handleTickerClick`, covering view class changes, ticker input clearing and focus, loader calls, error banner clearing, and the empty-ticker guard
- **Web Compare Loader Tests** (`tests/test_web_app_compare_loaders.py`): Offline Node execution of the `web/app.js` compare data, price-series, and sparkline loaders, covering cache hits, URL encoding, HTTP and network failures, malformed JSON, loading states, and disconnected nodes
- **Web State Storage Tests** (`tests/test_web_app_state_storage.py`): Offline Node execution of the `web/app.js` revisit-marker and compare-state storage helpers, covering defaults, local and session fallbacks, malformed stored JSON, the twelve-set cap, storage failures, and storage round trips
- **Web Search and Stock Loader Tests** (`tests/test_web_app_search_stock_loaders.py`): Offline Node execution of the `web/app.js` search and stock-load helpers, covering search input validation, landing-page ticker extraction and caps, results-page rendering, deferred section loaders, snapshot fallbacks, HTTP failures, and aborted loads
- **Web Decision Summary Fallback Tests** (`tests/test_web_app_decision_summary_fallback.py`): Offline Node execution of the standalone `web/app.js` decision-summary fallback, covering the missing-container guard, RSI, MACD, moving-average, and P/E thresholds, bullish, bearish, and neutral action labels, the note cap, and malformed indicator and fundamentals payloads
- **Web Compare Set Control Tests** (`tests/test_web_app_compare_controls.py`): Offline Node execution of the `web/app.js` compare-set controls and ticker mutation helpers, covering normalization, storage caps, active-ticker exclusion, duplicate move-to-front, escaped saved-set markup, and load/delete click handling
- **Web Trend Prediction Tests** (`tests/test_web_app_trend_prediction.py`): Offline Node execution of the `web/app.js` trend prediction renderer, covering missing-container and empty-input guards, bullish, bearish, neutral, and no-signal states, indicator threshold boundaries, and partial indicator payloads
- **Web Request Helper Tests** (`tests/test_web_app_requests.py`): Offline Node execution of the `web/app.js` generic request helpers, covering `fetchData` success, HTTP, malformed-JSON, network, and abort handling, `hideCardIfEmpty` with and without an enclosing card, `fetchStockSnapshot` URL and error paths, and landing-page request deduplication
- **Web app shell tests** (`tests/test_web_app_shell.py`): Offline Node execution of the shared `web/app.js` theme initialization, persistence, toggle, and active-navigation highlighting, including stored-theme, system-preference, missing-toggle, loading, and root-path fallbacks
- **PostgreSQL/TimescaleDB Integration Tests** (`tests/test_postgres_integration.py`): Starts a throwaway local server when the PostgreSQL binaries are installed, applies the real `db/init` schema, and exercises `db_timescale.py` plus the daily sync helpers. Skips automatically when no server is available.
- **Mobile nav script tests** (`tests/test_nav_mobile.py`): Offline Node execution of `web/nav.js` in the default pytest suite. Covers the shared nav links, active page state, narrow-screen menu toggle, Escape focus return, resize back to desktop, and version footer without a browser. Skips only when Node is not installed.
- **Manual Selenium UI tests** (`tests/ui/test_ui.py`): Selenium-based browser automation tests for frontend interactions. These run locally or through the manual `ui-selenium.yml` workflow, not as a CI gate.
- **Manual mobile nav UI tests** (`tests/ui/test_nav_mobile.py`): Selenium coverage for the shared mobile nav at a 375 by 812 window. Serves `web/` on localhost, stubs `/api/`, skips when no browser is installed, and stays out of `pytest --ignore=tests/ui`. This is separate from the offline Node test in `tests/test_nav_mobile.py`.
- **Documentation Test Path Tests** (`tests/test_doc_test_paths.py`): Offline check that every `tests/...py` path named in `ROADMAP.md`, `CHANGELOG.md`, `AGENTS.md`, `docs/*.md`, `DEPLOY.md`, and `tests/ui/README.md` resolves to an existing repository file

### Running Tests

Run all tests:

```bash
pytest tests/ -v
```

Run specific test file:

```bash
pytest tests/test_cache_layer.py -v
pytest tests/test_data_endpoints.py -v
pytest tests/test_ai_analysis_endpoints.py -v
pytest tests/test_dashboard_ui.py -v
```

Run tests with coverage report:

```bash
pytest tests/ --cov=. --cov-report=html
```

Run UI tests:

```bash
# Requires Selenium and Chrome/Firefox WebDriver
./scripts/test_ui.sh
```

Run the offline mobile nav script test (part of the default suite; no browser needed):

```bash
# Executes web/nav.js in Node. Skips only when Node is not installed.
python -m pytest tests/test_nav_mobile.py -v
```

Run the manual shared mobile nav browser test:

```bash
# Serves web/ on localhost and stubs /api/. No API process or live market data.
# Skips when Chrome or Chromium is not on PATH. Headless is the default.
# Set HEADLESS=0 to watch the window. The default suite does not run this
# file, because it uses pytest --ignore=tests/ui.
python -m pytest tests/ui/test_nav_mobile.py -v
```

The mobile nav test starts its own static server, so it does not read
`BASE_URL` and does not need Compose. `./scripts/test_ui.sh` also collects it,
because that script runs `tests/ui/`, but the script's `BASE_URL` is only used
by the older tests that talk to a running app.

Run PostgreSQL/TimescaleDB integration tests:

```bash
# Uses the PostgreSQL server binaries on PATH, or set OOBIR_TEST_PG_BINDIR
pytest tests/test_postgres_integration.py -v
```

The integration tests start a temporary server on a Unix socket, apply the
`db/init` schema, and never touch a configured production database. They skip
automatically when the server binaries are unavailable, so the default offline
test run still works without PostgreSQL.

### Testing the Cache Layer

The cache system includes dedicated tests for market-aware expiration:

```bash
# Run only cache tests
pytest tests/test_cache_layer.py::TestMarketAwareCaching -v

# This validates:
# - Cache expires at market open (9:30 AM ET)
# - Cache persists across market hours
# - 24-hour absolute TTL is respected
# - Non-market-aware endpoints expire after 24 hours
```

### Cache Layer Test Classes

1. **TestCacheOperations**: Basic CRUD operations (set, get, clear)
2. **TestMarketAwareCaching**: Market-aware expiration logic with datetime mocking
3. **TestCacheStats**: Cache statistics and metrics reporting
4. **TestDataSerialization**: Complex nested data structure handling

## Troubleshooting

### Ollama Connection Issues

```bash
# Start the optional Ollama profile first if it is not running
docker compose --profile ollama up -d

# Check if Ollama is running (mapped to host port 11436 in compose)
curl http://localhost:11436/api/tags

# Verify model is downloaded
docker compose --profile ollama exec oobir_ollama ollama list

# Pull model if missing
docker compose --profile ollama exec oobir_ollama ollama pull huihui_ai/llama3.2-abliterate:3b
```

### API Port Already in Use

```bash
# Change port in docker-compose.yml or use different port
docker compose up -d -p 8001:2009
```

### Tests Failing

```bash
# Verify dependencies installed
pip install -r requirements.txt -r dev-requirements.txt

# Run tests with verbose output
pytest tests/ -vv --tb=short

# Run specific test file
pytest tests/test_data_endpoints.py -v
```

## License

See LICENSE file for details.

Cite this software using [CITATION.cff](CITATION.cff). DOI: [10.5281/zenodo.23966300](https://doi.org/10.5281/zenodo.23966300).

## Support & Contributing

For issues, questions, or contributions:

- **Issues & Bugs**: Please open an issue on GitHub with detailed reproduction steps
- **Feature Requests**: Describe the feature and expected behavior
- **Pull Requests**: Welcome! Please ensure tests pass and code follows project style
- **Changelog**: See [CHANGELOG.md](CHANGELOG.md) for notable changes in each release

---

**Last Updated**: December 2026
**Version**: 1.0.0
**Status**: ✅ Production Ready  
**Features**: AI Analysis • Market-Aware Caching • Technical Indicators • REST API • Cloud-Native
