# Selenium UI Tests for OOBIR

Comprehensive browser automation tests for the OOBIR web UI using Selenium with pytest.

## Features

- **Multi-browser support**: Chrome and Firefox (easily extensible to Safari)
- **Pytest integration**: Test discovery, fixtures, parametrization
- **WebDriver management**: Automatic driver download via webdriver-manager
- **Comprehensive test coverage**:
  - Page load and element visibility
  - Stock search functionality
  - Results display and data tables
  - AI recommendations
  - Tab switching and navigation
  - Exploration and related-stock discovery flows
  - Since-last-view badges and revisit marker toggles
  - Error handling

## Test Categories

### HomePageLoad
- Page loads with correct title
- Landing page and key elements visible
- Search button clickable
- Tagline present

### StockSearch
- Search with valid ticker (AAPL, MSFT, etc.)
- Input accepts text
- Case-insensitive search
- Empty search prevention

### ResultsPageDisplay
- Company info displays
- Stock header shows
- Back button works
- Tab navigation visible

### RecommendationsSection
- Recommendations load
- Action displays (BUY/SELL/HOLD)
- Recommendation cards visible

### DataTables
- Fundamentals table loads
- Price history displays
- Table rows populate

### UIInteractions
- Logo click returns home
- Enter key submits search
- Tab switching works

### ErrorHandling
- Invalid ticker handling
- Special character sanitization

### EnhancedNavigationUX
- Section chip scrolling and active state
- Since-last-view revisit badge rendering
- Badge tooltip explanation text
- Revisit marker toggle hide/show behavior

## Installation

```bash
pip install selenium pytest webdriver-manager
```

## Running Tests

### Run all UI tests:
```bash
pytest tests/ui/ -v
```

### Run full UI exercise suite (all pages + exploration flow):
```bash
pytest tests/ui/ -v -k "UnifiedTopHeader or RelatedStocksExplorer or HomePageLoad or StockSearch or ResultsPageDisplay"
```

### Run specific test class:
```bash
pytest tests/ui/test_ui.py::TestStockSearch -v
```

### Run specific test:
```bash
pytest tests/ui/test_ui.py::TestStockSearch::test_search_with_valid_ticker -v
```

### Run with headless mode (CI/CD style):
```bash
HEADLESS=1 UI_BROWSERS=chrome pytest tests/ui/ -v
```

### Shared mobile nav

`tests/ui/test_nav_mobile.py` loads `search.html` and `dividends.html` from `web/` at 375 by 812. It checks that the menu toggle is visible while the link list is collapsed, that a click sets `aria-expanded`, that Escape closes the menu and returns focus to the toggle, that Tab reaches a nav link while the menu is open, and that widening the window restores the desktop link list. The test serves those files itself and returns `{}` for every `/api/` request, so it does not use `BASE_URL`, the API, or live market data. It skips with the other UI tests when no browser binary is available, and it is not one of the two smoke tests in `.github/workflows/ui-selenium.yml`.

```bash
python -m pytest tests/ui/test_nav_mobile.py -v
```

### Holdings backup

`tests/ui/test_holdings_transfer_browser.py` loads `portfolio.html`,
`watchlist.html`, and `dividends.html` from `web/`. It seeds a saved item,
clicks the Export button, captures the JSON blob the page downloads, and checks
the version, kind, and items. It then imports a different backup through the
real file input, chooses Merge, and checks the resulting `localStorage` value.
The module serves those files itself and returns `{}` for every `/api/`
request, so it does not use `BASE_URL`, the API, or live market data. It skips
with the other UI tests when no browser binary is available.

```bash
python -m pytest tests/ui/test_holdings_transfer_browser.py -v
```

### Run with custom base URL:
```bash
BASE_URL=http://192.168.1.175:8082 pytest tests/ui/ -v
```

### Run with custom timeout:
```bash
WAIT_TIMEOUT=15 pytest tests/ui/ -v
```

## Configuration

Environment variables:
- `BASE_URL`: Application URL (default: http://localhost:8081)
- `WAIT_TIMEOUT`: Selenium wait timeout in seconds (default: 20)
- `SELENIUM_REMOTE_URL`: Optional remote WebDriver endpoint (for Selenium Grid/Selenoid), e.g. `http://localhost:4444/wd/hub`
- `UI_BROWSERS`: Comma-separated browser list (default: `chrome`)
- `HEADLESS`: `1` for headless (default), `0` for headed

### Example using Selenium Grid
```bash
SELENIUM_REMOTE_URL=http://localhost:4444/wd/hub \
BASE_URL=http://localhost:8081 \
UI_BROWSERS=chrome,firefox \
pytest tests/ui/ -v
```

## Browser Parameterization

Tests automatically run against both Chrome and Firefox. To run only one browser:

```bash
pytest tests/ui/ -k "chrome" -v  # Chrome only
pytest tests/ui/ -k "firefox" -v  # Firefox only
```

## Manual Browser Smoke Workflow

This repository includes a manual GitHub Actions workflow:

- `.github/workflows/ui-selenium.yml`
- Triggered only by `workflow_dispatch`, not by pushes or pull requests
- Builds/starts API + web services, then runs two targeted smoke tests for critical UI journeys

`tests/ui/test_nav_mobile.py` is not part of that workflow. Run it locally with the command in [Shared mobile nav](#shared-mobile-nav). The offline Node mobile nav test in `tests/test_nav_mobile.py` is separate from these manual Selenium tests and runs in the default pytest suite without a browser.

Smoke tests run by manual workflow dispatch:

```bash
python -m pytest \
  tests/ui/test_ui.py::TestEnhancedNavigationUX::test_since_last_view_badge_updates_after_revisit \
  tests/ui/test_ui.py::TestEnhancedNavigationUX::test_revisit_marker_toggle_hides_and_shows_related_markers \
  -q --maxfail=1 --tb=short
```

If you need a custom pipeline, use this minimal example:

```yaml
- name: Run Selenium UI Tests
  env:
    BASE_URL: http://127.0.0.1:8081
    UI_BROWSERS: chrome
    HEADLESS: "1"
    WAIT_TIMEOUT: "30"
  run: |
    pip install selenium pytest webdriver-manager
    pytest tests/ui/test_ui.py::TestEnhancedNavigationUX::test_since_last_view_badge_updates_after_revisit -q --tb=short
```

## Requirements

- Python 3.9+
- Chrome/Firefox browsers installed
- Selenium 4.x
- pytest
- webdriver-manager
