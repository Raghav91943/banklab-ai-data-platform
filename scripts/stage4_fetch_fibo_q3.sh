#!/usr/bin/env bash
# Optional Stage 4 step: fetch ONLY pinned, user-reviewed FIBO RDF/XML modules.
# No commands in this script contact Fluree, PostgreSQL, or any BankLab ledger.
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="reference/stage4_fluree/fibo_q3_sources"
BASE="https://raw.githubusercontent.com/edmcouncil/fibo/master_2026Q3"
for relative in \
  FND/Accounting/CurrencyAmount.rdf \
  FND/Relations/Relations.rdf \
  FND/DatesAndTimes/FinancialDates.rdf \
  FBC/DebtAndEquities/Debt.rdf; do
  mkdir -p "${DEST}/$(dirname "$relative")"
  printf 'Fetching pinned FIBO module: %s\n' "$relative"
  curl --fail --location --retry 2 --connect-timeout 12 --max-time 75 \
    "${BASE}/${relative}" -o "${DEST}/${relative}"
done
printf '\nPinned FIBO files downloaded to %s\n' "$DEST"
shasum -a 256 \
  "${DEST}/FND/Accounting/CurrencyAmount.rdf" \
  "${DEST}/FND/Relations/Relations.rdf" \
  "${DEST}/FND/DatesAndTimes/FinancialDates.rdf" \
  "${DEST}/FBC/DebtAndEquities/Debt.rdf"
